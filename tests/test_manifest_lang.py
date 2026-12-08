import sys

import pytest

EN = "threads · oneliner · Villarreal CF vs Sabah\n01-picks.png · https://t.me/c/1/2"
ES = "[ES] threads · oneliner · Villarreal CF vs Sabah\n01-picks.png · https://t.me/c/1/3"
PT = "[PT-PT] threads · oneliner · Villarreal CF vs Sabah\n01-picks.png · https://t.me/c/1/4"
BR = "[PT-BR] threads · oneliner · Villarreal CF vs Sabah\n01-picks.png · https://t.me/c/1/5"


def _load(monkeypatch, langs):
    for k, v in {"TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "h",
                 "PUBLIC_BASE_URL": "https://example.com", "THREADS_ENABLED": "false",
                 "MANIFEST_LANGS": langs}.items():
        monkeypatch.setenv(k, v)
    for m in ("config", "selector"):
        sys.modules.pop(m, None)
    import selector
    return selector


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    for m in ("config", "selector"):
        sys.modules.pop(m, None)


def test_lang_detection(monkeypatch):
    s = _load(monkeypatch, "")
    assert s.manifest_lang(EN) == "en"
    assert s.manifest_lang(ES) == "es"
    assert s.is_manifest(ES)


def test_empty_allows_all(monkeypatch):
    s = _load(monkeypatch, "")
    assert s.lang_allowed(EN) and s.lang_allowed(ES) and s.lang_allowed(PT)


def test_en_only(monkeypatch):
    s = _load(monkeypatch, "en")
    assert s.lang_allowed(EN)
    assert not s.lang_allowed(ES)
    assert not s.lang_allowed(PT)


def test_es_only(monkeypatch):
    s = _load(monkeypatch, "es")
    assert s.lang_allowed(ES) and not s.lang_allowed(EN)


def test_region_labels(monkeypatch):
    s = _load(monkeypatch, "pt-br")
    assert s.is_manifest(PT) and s.is_manifest(BR)
    assert s.manifest_lang(BR) == "pt-br" and s.manifest_lang(PT) == "pt-pt"
    assert s.lang_allowed(BR) and not s.lang_allowed(PT) and not s.lang_allowed(EN)
    assert s.parse_manifest(BR)["title"] == "Villarreal CF vs Sabah"
