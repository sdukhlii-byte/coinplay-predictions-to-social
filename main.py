"""
Telegram-группа → Threads: автопостинг.

Источник читается юзер-сессией Telethon (бот не видит сообщения других ботов).
Варианты одного материала схлопываются в один пост.
Медиа раздаётся наружу, потому что Threads скачивает его по URL сам.
"""

import logging
import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response

import db
import instagram_api
import post_filter
import recap
import stats
import telegram_source
import threads_api
import worker
import x_api
import youtube_api
from config import (
    ADMIN_TOKEN,
    DATA_DIR,
    INSTAGRAM_ENABLED,
    MEDIA_DIR,
    POST_FILTER_PHRASE,
    SELECT_STRATEGY,
    STATS_ENABLED,
    THREADS_ENABLED,
    TIKTOK_ENABLED,
    POSTIZ_TIKTOK_ACCOUNTS,
    THREADS_BACKEND,
    POSTIZ_THREADS_ACCOUNTS,
    X_ENABLED,
    X_SELECT_STRATEGY,
    YOUTUBE_ENABLED,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()

    # Проверяем, что каталог для медиа доступен на запись. Без Volume
    # картинки скачать будет некуда, а посты уйдут без них.
    try:
        os.makedirs(MEDIA_DIR, exist_ok=True)
        probe = os.path.join(MEDIA_DIR, ".write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        log.info("Каталог медиа доступен: %s", MEDIA_DIR)
    except Exception as e:
        log.error(
            "КАТАЛОГ МЕДИА НЕДОСТУПЕН (%s): %s. "
            "Проверь, что Volume примонтирован в %s — иначе посты уйдут без картинок.",
            MEDIA_DIR, e, DATA_DIR,
        )

    if THREADS_ENABLED and THREADS_BACKEND == "postiz":
        for chat, integ in POSTIZ_THREADS_ACCOUNTS.items():
            try:
                me = threads_api.postiz_whoami(integ)
                log.info("Threads через Postiz (источник %s): @%s (id %s)",
                         chat, me.get("username"), integ)
            except Exception as e:
                log.error("Threads через Postiz (источник %s): %s", chat, e)
    elif THREADS_ENABLED:
        try:
            me = threads_api.whoami()
            log.info("Threads-аккаунт: %s (id %s)", me.get("username"), me.get("id"))
        except Exception as e:
            log.error("Не удалось проверить токен Threads: %s", e)
    else:
        log.info("Threads отключён (THREADS_ENABLED=false)")

    if TIKTOK_ENABLED:
        import tiktok_api
        for chat, integ in POSTIZ_TIKTOK_ACCOUNTS.items():
            try:
                me = tiktok_api.whoami(integ)
                log.info("TikTok через Postiz (источник %s): @%s (id %s)",
                         chat, me.get("username"), integ)
            except Exception as e:
                log.error("TikTok через Postiz (источник %s): %s", chat, e)

    if INSTAGRAM_ENABLED:
        try:
            me = instagram_api.whoami()
            log.info("Instagram-аккаунт: @%s (id %s)",
                     me.get("username"), me.get("id"))
        except Exception as e:
            log.error("Не удалось проверить токен Instagram: %s", e)
    else:
        log.info("Instagram отключён (INSTAGRAM_ENABLED=false)")

    if X_ENABLED:
        for label, acc in x_api.all_accounts():
            try:
                me = x_api.whoami(acc)
                log.info("X-аккаунт (%s): @%s (id %s)",
                         label, me.get("username"), me.get("id"))
            except Exception as e:
                log.error("Не удалось проверить ключи X (%s): %s", label, e)
    else:
        log.info("X отключён (X_ENABLED=false)")

    if YOUTUBE_ENABLED:
        try:
            youtube_api.check()
            log.info("YouTube: токен канала получен")
        except Exception as e:
            log.error("Не удалось получить токен YouTube: %s", e)
    else:
        log.info("YouTube отключён (YOUTUBE_ENABLED=false)")

    if post_filter.ENABLED:
        log.info("Фильтр: публикуются только посты с %r", POST_FILTER_PHRASE)
    else:
        log.info("Фильтр выключен: публикуются все посты")
    log.info("Стратегия выбора: Threads=%s, X=%s", SELECT_STRATEGY, X_SELECT_STRATEGY)

    if recap.config.RECAP_ENABLED:
        log.info("Recap: итоги из CoinPlay API в %s, вертикали %s, в %02d:00 (%s)",
                 ", ".join(recap._platforms()) or "— (нет включённых площадок)",
                 ",".join(recap.config.RECAP_DISCIPLINES),
                 recap.config.RECAP_HOUR, recap.config.RECAP_TZ)
    else:
        log.info("Recap выключен (RECAP_ENABLED=false)")

    if STATS_ENABLED:
        log.info("Статистика: еженедельный отчёт включён")
    else:
        log.info("Статистика: выключена (нет TELEGRAM_BOT_TOKEN/STATS_CHAT_ID "
                 "или STATS_ENABLED=false) — доступна только вручную через /admin/stats")

    await telegram_source.start()
    worker.start()
    yield
    worker.stop()
    await telegram_source.stop()


app = FastAPI(title="TG → Threads autopost", lifespan=lifespan)


@app.get("/media/{key}")
def media(key: str):
    """Публичная ссылка на файл — по ней Threads забирает медиа."""
    entry = db.get_media(key)
    if not entry:
        raise HTTPException(status_code=404, detail="Не найдено")
    return FileResponse(entry["path"], media_type=entry["mime"])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status")
def status(limit: int = 20, status: str = ""):
    """Очередь и последние пачки. ?status=failed — только упавшие (с причиной
    error), ?limit=100 — больше записей. У каждой пачки есть chat_id источника
    и format (kit / manifest / legacy)."""
    limit = max(1, min(limit, 200))
    body = {"queue": db.stats(), "recent": db.recent_bursts(limit, status.strip())}
    # явный UTF-8: без charset Safari показывал кириллицу кракозябрами
    return Response(json.dumps(body, ensure_ascii=False),
                    media_type="application/json; charset=utf-8")


@app.get("/dialogs")
async def dialogs():
    """Список доступных чатов с их id — чтобы найти SOURCE_CHAT_ID."""
    try:
        return {"dialogs": await telegram_source.list_dialogs()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/admin/requeue/{burst_id}")
def admin_requeue(burst_id: str, token: str = ""):
    """
    Ставит уже обработанную пачку обратно в очередь — воркер подхватит её в
    ближайший тик (WORKER_INTERVAL_SECONDS) и опубликует на те площадки,
    которых ещё нет в её 'results' (площадки, уже отмеченные успешными,
    повторно не публикуются — см. worker._process_burst).

    Нужен, например, чтобы прогнать старый пост в Instagram после того, как
    его включили уже после публикации в Threads/X.
    """
    if not ADMIN_TOKEN:
        raise HTTPException(
            status_code=403,
            detail="ADMIN_TOKEN не задан — /admin отключён. "
                   "Задайте ADMIN_TOKEN в переменных окружения, чтобы включить.",
        )
    if token != ADMIN_TOKEN:
        raise HTTPException(status_code=403, detail="Неверный token")

    burst = db.get_burst(burst_id)
    if not burst:
        raise HTTPException(status_code=404, detail="Пачка не найдена")

    db.requeue_burst(burst_id)
    log.info("Пачка %s поставлена в очередь вручную через /admin/requeue",
             burst_id[:8])
    return {
        "requeued": burst_id,
        "title": (burst.get("manifest") or "").splitlines()[0][:80],
        "already_posted_to": [k for k, v in json.loads(burst.get("results") or "{}").items() if v],
    }


@app.get("/admin/stats")
def admin_stats(token: str = "", days: int = 7, send: bool = True):
    """
    Статистика опубликованных постов (просмотры/лайки) по площадкам за
    последние `days` дней. По умолчанию (send=true) отчёт заодно уходит в
    STATS_CHAT_ID в Telegram — тем же способом, что и еженедельная
    автоматическая рассылка (см. worker._tick). send=false — только
    посмотреть JSON, ничего никуда не слать.

    Пример: /admin/stats?token=...&days=14&send=false
    """
    if not ADMIN_TOKEN:
        raise HTTPException(
            status_code=403,
            detail="ADMIN_TOKEN не задан — /admin отключён. "
                   "Задайте ADMIN_TOKEN в переменных окружения, чтобы включить.",
        )
    if token != ADMIN_TOKEN:
        raise HTTPException(status_code=403, detail="Неверный token")

    data = stats.collect(days)
    if send:
        data["sent_to_telegram"] = stats.send_to_telegram(data)
    return data


@app.get("/admin/recap")
def admin_recap(token: str = "", kind: str = "daily"):
    """
    Показывает, какой пост «итоги» ушёл бы сейчас (kind=daily|weekly), и ничего
    не публикует. Нужен, чтобы проверить связку с CoinPlay API и тексты до
    включения RECAP_ENABLED.
    """
    if not ADMIN_TOKEN:
        raise HTTPException(status_code=403, detail="ADMIN_TOKEN не задан — /admin отключён.")
    if token != ADMIN_TOKEN:
        raise HTTPException(status_code=403, detail="Неверный token")
    if kind not in ("daily", "weekly"):
        raise HTTPException(status_code=400, detail="kind: daily или weekly")
    try:
        composed = recap.compose(kind)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"CoinPlay API: {e}")
    body = {"kind": kind, "text": composed["text"], "text_x": composed["text_x"],
            "chars": len(composed["text"]), "chars_x": len(composed["text_x"]),
            "platforms": recap._platforms(), "enabled": recap.config.RECAP_ENABLED}
    return Response(json.dumps(body, ensure_ascii=False),
                    media_type="application/json; charset=utf-8")
