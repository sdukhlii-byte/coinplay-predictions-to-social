import json
import sys

import pytest


def _reload(monkeypatch, **env):
    for k in ("X_ENABLED", "X_BACKEND", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN",
              "X_ACCESS_SECRET", "X_ACCOUNTS", "ZERNIO_API_KEY", "ZERNIO_ACCOUNT_ID",
              "ZERNIO_ACCOUNTS"):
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
    def __init__(self, status, data=None, text=""):
        self.status_code = status
        self._data = data
        self.text = text or json.dumps(data or {})

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


def test_routing_per_source_and_default(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio",
                     ZERNIO_API_KEY="zk", ZERNIO_ACCOUNT_ID="main",
                     ZERNIO_ACCOUNTS=json.dumps({"-100111": "dota"}))
    assert x.account_for(-100111) == {"zernio_account_id": "dota"}
    assert x.account_for(-100999) == {"zernio_account_id": "main"}
    assert x.is_zernio(x.account_for(-100111))
    assert not x.supports_metrics(x.account_for(-100111))
    assert len(x.all_accounts()) == 2


def test_zernio_without_key_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="ZERNIO_API_KEY"):
        _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio", ZERNIO_ACCOUNT_ID="a")


def test_zernio_without_accounts_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="аккаунтов"):
        _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio", ZERNIO_API_KEY="k")


def test_old_x_keys_not_required_in_zernio_mode(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio",
                     ZERNIO_API_KEY="k", ZERNIO_ACCOUNTS=json.dumps({"-1": "a"}),
                     X_API_KEY="leftover")  # старый неполный ключ не мешает
    assert x.account_for(-1)["zernio_account_id"] == "a"


def test_publish_presign_put_post(monkeypatch, tmp_path):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio",
                     ZERNIO_API_KEY="zk", ZERNIO_ACCOUNTS=json.dumps({"-1": "acc1"}))
    img = tmp_path / "pic.jpg"
    img.write_bytes(b"\xff\xd8data")
    monkeypatch.setattr(x.db, "get_media", lambda key: {"path": str(img)})

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        calls.append(("POST", url, headers, json))
        if url.endswith("/media/presign"):
            return _Resp(200, {"uploadUrl": "https://s3/up", "publicUrl": "https://cdn/pic.jpg"})
        return _Resp(201, {"post": {"_id": "p1", "status": "published", "platforms": [
            {"platform": "twitter", "platformPostId": "1234", "status": "published"}]}})

    def fake_put(url, data=None, headers=None, timeout=None):
        calls.append(("PUT", url, headers, None))
        return _Resp(200, None, "")

    monkeypatch.setattr(x.requests, "post", fake_post)
    monkeypatch.setattr(x.requests, "put", fake_put)

    ids = x.publish("Hello", [{"kind": "image", "key": "k"}], x.account_for(-1))
    assert ids == ["1234"]
    assert calls[0][1].endswith("/media/presign")
    assert calls[1][0] == "PUT" and "Authorization" not in calls[1][2]
    body = calls[2][3]
    assert calls[2][2]["Authorization"] == "Bearer zk"
    assert body["platforms"] == [{"platform": "twitter", "accountId": "acc1"}]
    assert body["mediaItems"] == [{"url": "https://cdn/pic.jpg", "type": "image"}]
    assert body["publishNow"] is True


def test_publish_out_of_balance_message(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio",
                     ZERNIO_API_KEY="zk", ZERNIO_ACCOUNT_ID="a")
    monkeypatch.setattr(x.requests, "post", lambda *a, **k: _Resp(
        402, {"code": "insufficient_balance", "funding_url": "https://zernio.com/fund"}))
    with pytest.raises(x.XError, match="баланс.*https://zernio.com/fund"):
        x.publish("Hi", [], x.account_for(None))


def test_publish_long_text_is_fit_not_threaded(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_BACKEND="zernio",
                     ZERNIO_API_KEY="zk", ZERNIO_ACCOUNT_ID="a")
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        sent.update(json)
        return _Resp(201, {"post": {"_id": "p", "platforms": [
            {"platform": "twitter", "platformPostId": "9"}]}})

    monkeypatch.setattr(x.requests, "post", fake_post)
    x.publish("a" * 600, [], x.account_for(None))
    assert len(sent["content"]) <= cfg.X_TEXT_LIMIT


def test_direct_mode_unchanged(monkeypatch):
    cfg, x = _reload(monkeypatch, X_ENABLED="true", X_API_KEY="dk", X_API_SECRET="ds",
                     X_ACCESS_TOKEN="dt", X_ACCESS_SECRET="da")
    assert cfg.X_BACKEND == "direct"
    assert not x.is_zernio(x.account_for(None))
    assert x.account_for(None)["api_key"] == "dk"
