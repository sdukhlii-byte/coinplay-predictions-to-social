import json
import sys

import pytest


def _reload(monkeypatch, **env):
    for k in ("X_ENABLED", "X_BACKEND", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN",
              "X_ACCESS_SECRET", "X_ACCOUNTS", "ZERNIO_API_KEY", "ZERNIO_ACCOUNT_ID",
              "ZERNIO_ACCOUNTS", "POSTIZ_API_KEY", "POSTIZ_INTEGRATION_ID",
              "POSTIZ_ACCOUNTS", "POSTIZ_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for m in ("config", "x_api"):
        sys.modules.pop(m, None)
    import config
    import x_api
    return config, x_api


@pytest.fixture(autouse=True)
def _base_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_API_ID", "1")
    monkeypatch.setenv("TELEGRAM_API_HASH", "h")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.com")
    yield
    for m in ("config", "x_api"):
        sys.modules.pop(m, None)


class _Resp:
    def __init__(self, status, data=None, text=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else json.dumps(data if data is not None else {})

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


def test_routing_per_source_and_default(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz",
                     POSTIZ_API_KEY="pk", POSTIZ_INTEGRATION_ID="main",
                     POSTIZ_ACCOUNTS=json.dumps({"-100111": "dota"}))
    assert x.account_for(-100111) == {"postiz_integration_id": "dota"}
    assert x.account_for(-100999) == {"postiz_integration_id": "main"}
    assert x.is_postiz(x.account_for(-100111))
    assert not x.is_zernio(x.account_for(-100111))
    assert not x.supports_metrics(x.account_for(-100111))
    assert x.get_metrics(["1"], x.account_for(-100111)) == {}
    assert len(x.all_accounts()) == 2


def test_postiz_without_key_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="POSTIZ_API_KEY"):
        _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz", POSTIZ_INTEGRATION_ID="a")


def test_postiz_without_accounts_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="аккаунтов"):
        _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz", POSTIZ_API_KEY="k")


def test_bad_backend_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="postiz"):
        _reload(monkeypatch, X_ENABLED="true", X_BACKEND="buffer")


def test_publish_upload_then_post(monkeypatch, tmp_path):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz",
                     POSTIZ_API_KEY="pk", POSTIZ_ACCOUNTS=json.dumps({"-1": "integ1"}))
    img = tmp_path / "pic.jpg"
    img.write_bytes(b"\xff\xd8data")
    monkeypatch.setattr(x.db, "get_media", lambda key: {"path": str(img)})

    calls = []

    def fake_post(url, headers=None, json=None, files=None, timeout=None, **kw):
        calls.append((url, headers, json, files))
        if url.endswith("/upload"):
            return _Resp(200, {"id": "m1", "path": "https://uploads.postiz.com/m1.jpg"})
        return _Resp(201, [{"postId": "p42", "integration": "integ1"}])

    monkeypatch.setattr(x.requests, "post", fake_post)

    ids = x.publish("Hello", [{"kind": "image", "key": "k"}], x.account_for(-1))
    assert ids == ["p42"]
    assert calls[0][0] == "https://api.postiz.com/public/v1/upload"
    assert "file" in calls[0][3]
    assert calls[0][1]["Authorization"] == "pk"          # без «Bearer»
    body = calls[1][2]
    assert calls[1][0] == "https://api.postiz.com/public/v1/posts"
    assert body["type"] == "now"
    post = body["posts"][0]
    assert post["integration"] == {"id": "integ1"}
    assert post["settings"]["__type"] == "x"
    assert post["value"] == [{"content": "Hello",
                              "image": [{"id": "m1", "path": "https://uploads.postiz.com/m1.jpg"}]}]


def test_publish_rate_limit_is_clear_error(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz",
                     POSTIZ_API_KEY="pk", POSTIZ_INTEGRATION_ID="i")
    monkeypatch.setattr(x.requests, "post", lambda *a, **k: _Resp(429, {"message": "limit"}))
    with pytest.raises(x.XError, match="429"):
        x.publish("Hi", [], x.account_for(None))


def test_whoami_finds_channel(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz",
                     POSTIZ_API_KEY="pk", POSTIZ_INTEGRATION_ID="i2")
    monkeypatch.setattr(x.requests, "get", lambda *a, **k: _Resp(200, [
        {"id": "i1", "name": "Other", "profile": "other"},
        {"id": "i2", "name": "Coinplay VALORANT AI", "profile": "mario10all", "disabled": False}]))
    assert x.whoami(x.account_for(None)) == {"username": "mario10all", "id": "i2"}


def test_whoami_missing_channel(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="postiz",
                     POSTIZ_API_KEY="pk", POSTIZ_INTEGRATION_ID="nope")
    monkeypatch.setattr(x.requests, "get", lambda *a, **k: _Resp(200, {"integrations": []}))
    with pytest.raises(x.XError, match="нет среди подключённых"):
        x.whoami(x.account_for(None))
