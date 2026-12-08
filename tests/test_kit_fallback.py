import json
import sys

import pytest


@pytest.fixture
def worker(monkeypatch, tmp_path):
    env = {
        "TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "h",
        "PUBLIC_BASE_URL": "https://example.com", "DATA_DIR": str(tmp_path),
        "THREADS_ENABLED": "false", "INSTAGRAM_ENABLED": "false",
        "X_ENABLED": "false", "YOUTUBE_ENABLED": "false",
        "KIT_PLATFORM_FALLBACK": '{"threads": ["x", "instagram"]}',
        "DEDUP_ENABLED": "false",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for m in ("config", "worker", "db"):
        sys.modules.pop(m, None)
    import worker as w
    yield w
    for m in ("config", "worker", "db"):
        sys.modules.pop(m, None)


def _run(w, monkeypatch, platforms):
    sent = []
    results = {}
    monkeypatch.setattr(w, "PUBLISHERS", [("threads", None)])
    monkeypatch.setattr(w, "FINALIZERS", {"threads": lambda t, m, c: sent.append((t, m)) or ["id1"]})
    monkeypatch.setattr(w, "_allowed_platforms", lambda b: {"threads"})
    monkeypatch.setattr(w.db, "get_results", lambda bid: dict(results))
    monkeypatch.setattr(w.db, "save_result", lambda bid, n, ids: results.__setitem__(n, ids))
    monkeypatch.setattr(w.db, "mark_posted", lambda *a, **k: None)
    monkeypatch.setattr(w.db, "mark_skipped", lambda *a, **k: None)
    burst = {"id": "abcdef123", "chat_id": -1, "kit": json.dumps({"platforms": platforms})}
    w._process_zip_burst(burst)
    return sent


def test_threads_takes_x_variant(worker, monkeypatch):
    sent = _run(worker, monkeypatch, {
        "x": {"text": "texto X", "media": [{"kind": "image", "key": "k"}]},
        "instagram": {"text": "texto IG", "media": []},
    })
    assert sent == [("texto X", [{"kind": "image", "key": "k"}])]


def test_own_variant_wins(worker, monkeypatch):
    sent = _run(worker, monkeypatch, {
        "threads": {"text": "própria", "media": []},
        "x": {"text": "texto X", "media": []},
    })
    assert sent[0][0] == "própria"


def test_no_variant_no_post(worker, monkeypatch):
    assert _run(worker, monkeypatch, {"youtube": {"text": "v", "media": []}}) == []
