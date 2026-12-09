import sys
import types

import pytest

MODS = ("config", "db", "selector", "telegram_source", "post_filter", "tiktok_api", "x_api")


def _load(monkeypatch, tmp_path, **env):
    base = {"TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "h",
            "PUBLIC_BASE_URL": "https://example.com", "DATA_DIR": str(tmp_path),
            "THREADS_ENABLED": "false", "MANIFEST_LANGS": "en"}
    base.update(env)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    for m in MODS:
        sys.modules.pop(m, None)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    for m in MODS:
        sys.modules.pop(m, None)


def test_bursts_are_kept_per_topic(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import db
    db.init()
    en = db.start_burst(-100, "threads · EN manifest", 30, topic=10)
    de = db.start_burst(-100, "[DE-DE] threads · DE manifest", 30, topic=20)
    # Немецкий текст приходит после английского манифеста, но в свою тему.
    got_de = db.add_candidate(-100, {"message_id": 1, "text": "deutsch", "media": []}, 600, 30, topic=20)
    got_en = db.add_candidate(-100, {"message_id": 2, "text": "english", "media": []}, 600, 30, topic=10)
    assert got_de == de and got_en == en
    # Новый манифест в теме EN закрывает только пачку EN.
    db.close_open_bursts(-100, 10)
    rows = {r["id"]: r["status"] for r in db._conn.execute("SELECT id, status FROM bursts")}
    assert rows[en] == "pending" and rows[de] == "open"


def test_topic_of(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import telegram_source as ts
    msg = types.SimpleNamespace(reply_to=types.SimpleNamespace(forum_topic=True, reply_to_top_id=None, reply_to_msg_id=641))
    assert ts.topic_of(msg) == 641
    msg = types.SimpleNamespace(reply_to=types.SimpleNamespace(forum_topic=True, reply_to_top_id=641, reply_to_msg_id=900))
    assert ts.topic_of(msg) == 641
    assert ts.topic_of(types.SimpleNamespace(reply_to=None)) == 0
    assert ts.topic_of(types.SimpleNamespace(reply_to=types.SimpleNamespace(forum_topic=False, reply_to_msg_id=5))) == 0


def test_kit_lang(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path)
    import telegram_source as ts
    assert ts.kit_lang("abyssal-vs-rooster-1796810400.zip", "social kit: Abyssal vs Rooster") == "en"
    assert ts.kit_lang("abyssal-vs-rooster-1796810400-de-DE.zip", "") == "de-de"
    assert ts.kit_lang("x-1796-es.zip", "") == "es"
    assert ts.kit_lang("whatever.zip", "[PT-BR] social kit: A vs B") == "pt-br"


def test_tiktok_resizes_to_1080(monkeypatch, tmp_path):
    _load(monkeypatch, tmp_path, TIKTOK_ENABLED="false")
    from PIL import Image
    import tiktok_api
    src = tmp_path / "big.png"
    Image.new("RGB", (2000, 2374), (10, 20, 30)).save(src)
    out = tiktok_api._to_jpeg(str(src))
    with Image.open(out) as im:
        assert min(im.size) == 1080 and im.format == "JPEG"


def test_source_topics_and_threads_key(monkeypatch, tmp_path):
    import json
    _load(monkeypatch, tmp_path, MANIFEST_LANGS="",
          SOURCE_TOPICS='{"-1004346691060": [640]}',
          THREADS_ENABLED="true", THREADS_BACKEND="postiz", POSTIZ_API_KEY="k",
          POSTIZ_THREADS_ACCOUNTS=json.dumps({"-1004346691060:640": "layla"}),
          INSTAGRAM_ENABLED="false", X_ENABLED="false", YOUTUBE_ENABLED="false")
    sys.modules.pop("worker", None)
    import config
    assert config.SOURCE_TOPICS == {"-1004346691060": {640}}
    assert config.POSTIZ_THREADS_ACCOUNTS == {"-1004346691060:640": "layla"}
    import worker
    assert worker._source_key({"chat_id": -1004346691060, "topic": 640}) == "-1004346691060:640"
    assert worker._source_key({"chat_id": -1004346691060, "topic": 641}) == -1004346691060
    assert worker._source_key({"chat_id": -1003952479071, "topic": 0}) == -1003952479071
    sys.modules.pop("worker", None)
