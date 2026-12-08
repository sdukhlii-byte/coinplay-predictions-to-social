"""Клиент Threads Graph API."""

import logging
import re
import time

import requests

import db
from config import (
    THREADS_ACCESS_TOKEN,
    THREADS_GRAPH,
    THREADS_TEXT_LIMIT,
    THREADS_USER_ID,
)

log = logging.getLogger("threads")

# Threads обрабатывает контейнер асинхронно (особенно видео) — ждём готовности.
CONTAINER_POLL_ATTEMPTS = 30
CONTAINER_POLL_INTERVAL = 4


class ThreadsError(RuntimeError):
    pass


def current_token() -> str:
    """Токен из БД (если был обновлён), иначе из переменной окружения."""
    return db.get_state("threads_access_token", THREADS_ACCESS_TOKEN)


def _post(path: str, payload: dict) -> dict:
    payload = {**payload, "access_token": current_token()}
    r = requests.post(f"{THREADS_GRAPH}/{path}", data=payload, timeout=60)
    if r.status_code >= 400:
        raise ThreadsError(f"POST {path} -> {r.status_code}: {r.text[:500]}")
    return r.json()


def _get(path: str, params: dict) -> dict:
    params = {**params, "access_token": current_token()}
    r = requests.get(f"{THREADS_GRAPH}/{path}", params=params, timeout=60)
    if r.status_code >= 400:
        raise ThreadsError(f"GET {path} -> {r.status_code}: {r.text[:500]}")
    return r.json()


def split_text(text: str, limit: int = THREADS_TEXT_LIMIT) -> list:
    """
    Делит текст по границам абзацев/предложений. Смысл не переписывается,
    длинный пост становится связанным тредом.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    hard_limit = limit - 8  # запас под суффикс " (1/2)"
    parts, remaining = [], text

    # Приоритет границ: сначала абзац, потом конец предложения, потом перенос,
    # и только в крайнем случае пробел. Брать max() по всем нельзя — пробел
    # почти всегда окажется ближе к концу окна и перебьёт границу предложения.
    def _find_split(window: str) -> int:
        # Режем не раньше половины окна, иначе части выходят слишком рваными.
        floor = len(window) // 2
        for sep in ("\n\n", ". ", "! ", "? ", ".\n", "!\n", "?\n", "\n", " "):
            pos = window.rfind(sep)
            if pos >= floor:
                return pos + len(sep) - 1
        return -1

    while len(remaining) > hard_limit:
        window = remaining[:hard_limit]
        split_at = _find_split(window)
        if split_at <= 0:
            split_at = hard_limit
        parts.append(remaining[: split_at + 1].strip())
        remaining = remaining[split_at + 1:].strip()

    if remaining:
        parts.append(remaining)

    total = len(parts)
    return [f"{p} ({i + 1}/{total})" for i, p in enumerate(parts)] if total > 1 else parts


def _wait_container_ready(container_id: str):
    """Ждёт, пока Threads дообработает контейнер (видео может занять минуту)."""
    for _ in range(CONTAINER_POLL_ATTEMPTS):
        data = _get(container_id, {"fields": "status,error_message"})
        status = data.get("status")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise ThreadsError(f"Контейнер {container_id}: {status} {data.get('error_message', '')}")
        time.sleep(CONTAINER_POLL_INTERVAL)
    raise ThreadsError(f"Контейнер {container_id} не готов после ожидания")


def _create_item_container(media: dict) -> str:
    """Элемент карусели."""
    payload = {"is_carousel_item": "true"}
    if media["kind"] == "video":
        payload["media_type"] = "VIDEO"
        payload["video_url"] = media["url"]
    else:
        payload["media_type"] = "IMAGE"
        payload["image_url"] = media["url"]
    return _post(f"{THREADS_USER_ID}/threads", payload)["id"]


def clean_topic_tag(raw: str) -> str:
    """
    Тема поста (topic_tag): 1–50 символов, без точек и амперсандов (правила Threads API).
    '#' в начале убираем — в Threads тема показывается без решётки.
    """
    tag = re.sub(r"[.&]", "", (raw or "").lstrip("#"))
    return re.sub(r"\s+", " ", tag).strip()[:50].strip()


def _create_container(text: str, media: list, reply_to_id: str = None,
                      topic_tag: str = None) -> str:
    payload = {}
    if text:
        payload["text"] = text
    if topic_tag:
        payload["topic_tag"] = topic_tag
    if reply_to_id:
        payload["reply_to_id"] = reply_to_id

    if not media:
        payload["media_type"] = "TEXT"
    elif len(media) == 1:
        item = media[0]
        if item["kind"] == "video":
            payload["media_type"] = "VIDEO"
            payload["video_url"] = item["url"]
        else:
            payload["media_type"] = "IMAGE"
            payload["image_url"] = item["url"]
    else:
        children = [_create_item_container(m) for m in media[:20]]
        for child in children:
            _wait_container_ready(child)
        payload["media_type"] = "CAROUSEL"
        payload["children"] = ",".join(children)

    container_id = _post(f"{THREADS_USER_ID}/threads", payload)["id"]
    if media:
        _wait_container_ready(container_id)
    return container_id


def publish(text: str, media: list, topic_tag: str = None) -> list:
    """
    Публикует пост. Длинный текст уходит связанным тредом,
    медиа прикрепляется к первому посту треда.

    topic_tag — единственная тема поста (в Threads она одна на пост). Ставится
    на первый пост треда; хештеги в тексте для этого не нужны.

    media: [{"kind": "image"|"video", "url": "https://..."}]
    Возвращает список id опубликованных постов.
    """
    chunks = split_text(text)
    if not chunks and not media:
        raise ThreadsError("Нечего публиковать: ни текста, ни медиа")
    if not chunks:
        chunks = [""]

    published, reply_to = [], None

    for i, chunk in enumerate(chunks):
        chunk_media = media if i == 0 else []
        container_id = _create_container(chunk, chunk_media, reply_to,
                                         topic_tag if i == 0 else None)

        # Небольшая пауза между созданием и публикацией — требование API.
        time.sleep(2)
        post_id = _post(f"{THREADS_USER_ID}/threads_publish",
                        {"creation_id": container_id})["id"]

        published.append(post_id)
        reply_to = post_id
        if i < len(chunks) - 1:
            time.sleep(2)

    return published


def whoami() -> dict:
    return _get("me", {"fields": "id,username"})


def get_insights(media_id: str) -> dict:
    """
    Просмотры, лайки и прямая ссылка на один пост. Threads insights отдаёт
    метрики "total_value" (лайфтайм-метрика), а не таймсерию — но на всякий
    случай подстраховываемся под оба возможных формата ответа.
    """
    data = _get(f"{media_id}/insights", {"metric": "views,likes"})
    out = {"views": 0, "likes": 0, "url": None}
    for item in data.get("data", []):
        name = item.get("name")
        if name not in ("views", "likes"):
            continue
        total = item.get("total_value") or {}
        if "value" in total:
            out[name] = total["value"]
        elif item.get("values"):
            out[name] = item["values"][0].get("value", 0)

    try:
        media = _get(media_id, {"fields": "permalink"})
        out["url"] = media.get("permalink")
    except ThreadsError as e:
        log.warning("Threads media(%s): permalink недоступен: %s", media_id, e)

    return out


def refresh_token_if_needed(min_days_left: int = 10) -> bool:
    """
    Продлевает long-lived токен, если до истечения осталось мало времени.
    Работает только с токеном, которому больше 24 часов.
    """
    try:
        info = _get("debug_token", {"input_token": current_token()})
        expires_at = info.get("data", {}).get("expires_at", 0)
    except ThreadsError as e:
        log.warning("Не удалось проверить срок токена: %s", e)
        return False

    if not expires_at:
        return False

    days_left = (expires_at - time.time()) / 86400
    if days_left > min_days_left:
        return False

    log.info("Токену осталось %.1f дн., продлеваю", days_left)
    r = requests.get(
        "https://graph.threads.net/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": current_token()},
        timeout=60,
    )
    if r.status_code >= 400:
        log.error("Не удалось продлить токен: %s", r.text[:500])
        return False

    new_token = r.json().get("access_token")
    if new_token:
        db.set_state("threads_access_token", new_token)
        log.info("Токен продлён")
        return True
    return False


# --- Через Postiz (THREADS_BACKEND=postiz) ---
# Свой Threads-аккаунт на источник. Postiz публикует сам, асинхронно; храним id
# поста в Postiz. Метрик и тем (topic_tag) в этом режиме нет.

MAX_POSTIZ_MEDIA = 10


def postiz_publish(text: str, media_entries: list, integration_id: str) -> list:
    """Один пост в Threads через Postiz. media_entries — записи с ключами медиа из БД."""
    import x_api  # общие помощники Postiz (ключ, загрузка, ошибки)

    text = x_api.fit(text or "", THREADS_TEXT_LIMIT)
    images = []
    for entry in (media_entries or [])[:MAX_POSTIZ_MEDIA]:
        record = db.get_media(entry["key"])
        if not record:
            log.warning("Медиа %s не найдено в базе", entry["key"])
            continue
        images.append(x_api._postiz_upload(record["path"]))
    if not text and not images:
        raise ThreadsError("Нечего публиковать: ни текста, ни медиа")

    payload = {
        "type": "now",
        "date": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "shortLink": False,
        "tags": [],
        "posts": [{
            "integration": {"id": integration_id},
            "value": [{"content": text, "image": images}],
            "settings": {"__type": "threads"},
        }],
    }
    r = requests.post(f"{x_api.POSTIZ_BASE_URL}/posts", headers=x_api._postiz_headers(),
                      json=payload, timeout=120)
    if r.status_code >= 400:
        raise ThreadsError(str(x_api._postiz_error("POST posts (threads)", r)))
    data = r.json() if r.text else {}
    first = data[0] if isinstance(data, list) and data else data
    post_id = (first or {}).get("postId") or (first or {}).get("id") or (first or {}).get("group")
    if not post_id:
        raise ThreadsError(f"Postiz: непонятный ответ: {r.text[:300]}")
    log.info("Threads через Postiz: пост %s поставлен на публикацию (канал %s)",
             post_id, integration_id)
    return [str(post_id)]


def postiz_whoami(integration_id: str) -> dict:
    import x_api
    return x_api._postiz_whoami({"postiz_integration_id": integration_id})
