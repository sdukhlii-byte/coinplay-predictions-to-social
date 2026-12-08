import json
import sys

import pytest

MODS = ("config", "db", "x_api", "threads_api", "tiktok_api", "worker", "translate")


def _load(monkeypatch, tmp_path, **env):
    base = {
        "TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "h",
        "PUBLIC_BASE_URL": "https://example.com", "DATA_DIR": str(tmp_path),
        "INSTAGRAM_ENABLED": "false", "X_ENABLED": "false", "YOUTUBE_ENABLED": "false",
        "THREADS_ENABLED": "false", "TIKTOK_ENABLED": "true", "POSTIZ_API_KEY": "k",
        "POSTIZ_TIKTOK_ACCOUNTS": json.dumps({"-100111": "tt1"}),
        "TIKTOK_HASHTAGS": "#football #aipicks",
    }
    base.update(env)
    monkeypatch.delenv("TRANSLATE_TO", raising=False)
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


class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data
        self.text = json.dumps(data)

    def json(self):
        return self._data


def test_requires_accounts(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError):
        _load(monkeypatch, tmp_path, POSTIZ_TIKTOK_ACCOUNTS="")


def test_routing_accepts_tiktok(monkeypatch, tmp_path):
    c = _load(monkeypatch, tmp_path, ROUTING='{"default": {"legacy": ["x", "tiktok"]}}')
    assert c.ROUTING["default"]["legacy"] == ["x", "tiktok"]


def test_title_and_caption(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import tiktok_api
    assert tiktok_api.make_title("\n🤖 Short title\nmore") == "🤖 Short title"
    long = "word " * 40
    t = tiktok_api.make_title(long)
    assert len(t) <= 90 and t.endswith("…")


def test_png_converted_and_carousel_posted(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    from PIL import Image
    import tiktok_api
    import worker
    import x_api

    png = tmp_path / "01-picks.png"
    Image.new("RGBA", (64, 64), (255, 0, 0, 128)).save(png)
    monkeypatch.setattr(worker.db, "get_media", lambda key: {"path": str(png)})
    uploaded = []
    monkeypatch.setattr(x_api, "_postiz_upload",
                        lambda p: uploaded.append(p) or {"id": "u1", "path": "https://cdn/x.jpg"})
    tiktok_api._identifier_cache["tt1"] = "tiktok-business"
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent["p"] = json
        return _Resp(200, [{"postId": "t1"}])

    monkeypatch.setattr(tiktok_api.requests, "post", fake_post)
    media = [{"kind": "image", "key": "a"}, {"kind": "video", "key": "v"}]
    ids = worker._finalize_tiktok("Villarreal vs Sabah\n10 of 10 AI models pick Villarreal", media, -100111)
    assert ids == ["t1"]
    assert uploaded and uploaded[0].endswith(".jpg")
    post = sent["p"]["posts"][0]
    assert post["integration"]["id"] == "tt1"
    assert post["settings"]["__type"] == "tiktok-business"
    assert post["settings"]["content_posting_method"] == "DIRECT_POST"
    assert post["settings"]["title"] == "Villarreal vs Sabah"
    assert "#football" in post["value"][0]["content"]
    assert len(post["value"][0]["image"]) == 1


def test_skips_without_images_or_account(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import worker
    assert worker._finalize_tiktok("text", [], -100111) is None
    assert worker._finalize_tiktok("text", [{"kind": "image", "key": "a"}], -100999) is None
