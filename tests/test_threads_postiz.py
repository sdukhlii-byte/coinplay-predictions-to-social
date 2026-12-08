import json
import sys

import pytest

MODS = ("config", "db", "x_api", "threads_api", "worker", "translate")


def _load(monkeypatch, tmp_path, **env):
    base = {
        "TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "h",
        "PUBLIC_BASE_URL": "https://example.com", "DATA_DIR": str(tmp_path),
        "INSTAGRAM_ENABLED": "false", "X_ENABLED": "false", "YOUTUBE_ENABLED": "false",
        "THREADS_ENABLED": "true", "THREADS_BACKEND": "postiz",
        "POSTIZ_API_KEY": "k", "THREADS_REQUIRE_IMAGE": "false",
        "POSTIZ_THREADS_ACCOUNTS": json.dumps({"-100111": "integA"}),
    }
    base.update(env)
    for k in ("THREADS_ACCESS_TOKEN", "THREADS_USER_ID", "TRANSLATE_TO"):
        monkeypatch.delenv(k, raising=False)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    for m in MODS:
        sys.modules.pop(m, None)
    import config
    return config


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    for m in MODS:
        sys.modules.pop(m, None)


def test_config_postiz_needs_no_token(monkeypatch, tmp_path):
    c = _load(monkeypatch, tmp_path)
    assert c.THREADS_BACKEND == "postiz"
    assert not c.THREADS_DIRECT
    assert c.POSTIZ_THREADS_ACCOUNTS == {"-100111": "integA"}


def test_config_postiz_requires_accounts(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError):
        _load(monkeypatch, tmp_path, POSTIZ_THREADS_ACCOUNTS="")


def test_direct_still_requires_token(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError):
        _load(monkeypatch, tmp_path, THREADS_BACKEND="direct")


class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data
        self.text = json.dumps(data)

    def json(self):
        return self._data


def test_finalize_routes_to_account(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import worker
    import threads_api
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent["url"], sent["payload"] = url, json
        return _Resp(200, [{"postId": "p1", "integration": "integA"}])

    monkeypatch.setattr(threads_api.requests, "post", fake_post)
    ids = worker._finalize_threads("Hello world #football #coinplay", [], -100111)
    assert ids == ["p1"]
    post = sent["payload"]["posts"][0]
    assert post["integration"]["id"] == "integA"
    assert post["settings"] == {"__type": "threads"}
    assert "#" not in post["value"][0]["content"]


def test_finalize_skips_unknown_source(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import worker
    assert worker._finalize_threads("Hello", [], -100999) is None


def test_long_text_is_fitted(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import threads_api
    sent = {}
    monkeypatch.setattr(threads_api.requests, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        sent.setdefault("p", json) and _Resp(200, [{"postId": "p2"}]))
    threads_api.postiz_publish("word " * 300, [], "integA")
    assert len(sent["p"]["posts"][0]["value"][0]["content"]) <= 500
