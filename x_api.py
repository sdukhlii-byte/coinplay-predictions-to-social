"""Клиент X (Twitter).

Три режима (X_BACKEND):
  direct — напрямую в X API v2 своими ключами developer-аккаунта;
  zernio — через Zernio (см. блок внизу файла): ключей X нет, у каждого
           твиттера свой accountId в Zernio, оплата с баланса Zernio;
  postiz — через Postiz Public API (самый низ файла): твиттер подключён как
           канал Postiz, у каждого свой integration id, ключ один на всех.

Режим direct. Авторизация — OAuth 1.0a user context: постим от имени своего аккаунта,
пользовательский OAuth-флоу не нужен.

Тарификация (2026, pay-per-use): ~$0.015 за пост, но ~$0.20 если в тексте
есть URL. Поэтому прямые ссылки в постах лучше не использовать.
"""

import logging
import mimetypes
import os
import re
import time

import requests

from textlen import x_len
from requests_oauthlib import OAuth1

import db
from config import (
    X_ACCOUNTS,
    X_DEFAULT_ACCOUNT,
    X_TEXT_LIMIT,
    POSTIZ_API_KEY,
    POSTIZ_BASE_URL,
    ZERNIO_API_KEY,
    ZERNIO_BASE_URL,
)

log = logging.getLogger("x")

TWEETS_URL = "https://api.x.com/2/tweets"
MEDIA_UPLOAD_URL = "https://upload.x.com/1.1/media/upload.json"
ME_URL = "https://api.x.com/2/users/me"

# Больше 4 вложений X не принимает.
MAX_MEDIA = 4

# Видео (и GIF) X принимает только через чанкованную загрузку — простой
# POST, который годится для картинок, для видео отдаёт 400
# "media type unrecognized." Это и было причиной ошибок в логах.
_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".gif"}
_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB — с запасом под лимит X в 5 МиБ/чанк


class XError(RuntimeError):
    pass


def account_for(chat_id) -> dict:
    """Ключи X для источника: свой из X_ACCOUNTS, иначе основной, иначе None."""
    if chat_id is not None:
        acc = X_ACCOUNTS.get(str(chat_id))
        if acc:
            return acc
    return X_DEFAULT_ACCOUNT


def all_accounts() -> list:
    """[(метка, ключи)] — для проверки при старте и для отчёта."""
    out = []
    if X_DEFAULT_ACCOUNT:
        out.append(("основной", X_DEFAULT_ACCOUNT))
    out.extend((f"источник {cid}", acc) for cid, acc in X_ACCOUNTS.items())
    return out


def is_zernio(account: dict = None) -> bool:
    """Аккаунт подключён через Zernio (а не своими ключами X)."""
    acc = account or X_DEFAULT_ACCOUNT
    return bool(acc and acc.get("zernio_account_id"))


def is_postiz(account: dict = None) -> bool:
    """Аккаунт подключён как канал Postiz."""
    acc = account or X_DEFAULT_ACCOUNT
    return bool(acc and acc.get("postiz_integration_id"))


def supports_metrics(account: dict = None) -> bool:
    """Метрики твитов читаем только напрямую из X; через Zernio и Postiz не собираем."""
    return not (is_zernio(account) or is_postiz(account))


def _auth(account: dict = None) -> OAuth1:
    acc = account or X_DEFAULT_ACCOUNT
    if not acc:
        raise XError("Нет ключей X для этого аккаунта")
    return OAuth1(acc["api_key"], acc["api_secret"],
                  acc["access_token"], acc["access_secret"])


def whoami(account: dict = None) -> dict:
    if is_postiz(account):
        return _postiz_whoami(account or X_DEFAULT_ACCOUNT)
    if is_zernio(account):
        return _zernio_whoami(account or X_DEFAULT_ACCOUNT)
    r = requests.get(ME_URL, auth=_auth(account), timeout=30)
    if r.status_code >= 400:
        raise XError(f"GET users/me -> {r.status_code}: {r.text[:300]}")
    return r.json().get("data", {})


def get_metrics(tweet_ids: list, account: dict = None) -> dict:
    """
    Просмотры и лайки для списка твитов. X отдаёт метрики батчами
    до 100 id за один запрос — дороже по деньгам не становится
    (это не отдельный tweet, а просто GET).

    Возвращает {tweet_id: {"views": N, "likes": N}}.
    """
    if not supports_metrics(account):
        return {}
    out = {}
    for i in range(0, len(tweet_ids), 100):
        batch = tweet_ids[i:i + 100]
        r = requests.get(
            TWEETS_URL,
            auth=_auth(account),
            params={"ids": ",".join(batch), "tweet.fields": "public_metrics"},
            timeout=30,
        )
        if r.status_code >= 400:
            raise XError(f"GET tweets (metrics) -> {r.status_code}: {r.text[:300]}")
        for item in r.json().get("data", []):
            pm = item.get("public_metrics") or {}
            out[item["id"]] = {
                "views": pm.get("impression_count", 0),
                "likes": pm.get("like_count", 0),
            }
    return out


def _hard_cut(text: str, limit: int) -> str:
    """Обрезает текст так, чтобы x_len не превысил limit."""
    out = text[:limit]
    while out and x_len(out) > limit:
        out = out[:-1]
    return out.rstrip()


def fit(text: str, limit: int = X_TEXT_LIMIT) -> str:
    """
    Ужимает текст под лимит одного твита.

    Пост состоит из смысловых блоков, разделённых пустой строкой, а последний
    блок — это призыв к действию ("Link in bio"). При разрезании в тред он
    уезжал во второй твит, который почти никто не открывает, поэтому здесь
    последний блок сохраняется всегда, а вырезается середина.
    Длина считается по правилам X (textlen.x_len): эмодзи — 2, ссылка — 23.
    """
    text = (text or "").strip()
    if x_len(text) <= limit:
        return text

    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) < 2:
        return _hard_cut(text, limit)

    head, tail = blocks[:-1], blocks[-1]

    # Хвост (призыв) сам по себе не влезает — режем жёстко.
    if x_len(tail) >= limit:
        return _hard_cut(text, limit)

    kept = []
    for block in head:
        trial = kept + [block]
        if x_len("\n\n".join(trial + [tail])) > limit:
            break
        kept = trial

    result = "\n\n".join(kept + [tail])
    dropped = len(head) - len(kept)
    if dropped:
        log.info("Текст ужат под лимит %d: убрано %d блок(ов) из середины",
                 limit, dropped)
    return result


def split_text(text: str, limit: int = X_TEXT_LIMIT) -> list:
    """Режет текст по границам абзацев/предложений под лимит X."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    hard_limit = limit - 8  # запас под суффикс " (1/3)"
    parts, remaining = [], text

    def find_split(window: str) -> int:
        floor = len(window) // 2
        for sep in ("\n\n", ". ", "! ", "? ", ".\n", "!\n", "?\n", "\n", " "):
            pos = window.rfind(sep)
            if pos >= floor:
                return pos + len(sep) - 1
        return -1

    while len(remaining) > hard_limit:
        window = remaining[:hard_limit]
        split_at = find_split(window)
        if split_at <= 0:
            split_at = hard_limit
        parts.append(remaining[: split_at + 1].strip())
        remaining = remaining[split_at + 1:].strip()

    if remaining:
        parts.append(remaining)

    total = len(parts)
    return [f"{p} ({i + 1}/{total})" for i, p in enumerate(parts)] if total > 1 else parts


def _upload_media(path: str, account: dict = None) -> str:
    """Загружает файл и возвращает media_id. X забирает файл напрямую, не по URL."""
    if not os.path.exists(path):
        raise XError(f"Файл не найден: {path}")

    if os.path.splitext(path)[1].lower() in _VIDEO_EXTS:
        return _upload_video(path, account)

    with open(path, "rb") as f:
        r = requests.post(
            MEDIA_UPLOAD_URL,
            auth=_auth(account),
            files={"media": f},
            timeout=120,
        )
    if r.status_code >= 400:
        raise XError(f"Загрузка медиа -> {r.status_code}: {r.text[:300]}")

    media_id = r.json().get("media_id_string")
    if not media_id:
        raise XError(f"Ответ без media_id: {r.text[:200]}")
    return media_id


def _upload_video(path: str, account: dict = None) -> str:
    """
    Загрузка видео по протоколу INIT -> APPEND* -> FINALIZE -> опрос STATUS.

    Одним POST'ом (как для картинок) X отвечает 400 "media type
    unrecognized." — именно эта ошибка и стояла в логах Railway. Видео
    обязано идти чанками с явным media_category=tweet_video.
    """
    total_bytes = os.path.getsize(path)
    mime_type = mimetypes.guess_type(path)[0] or "video/mp4"
    category = "tweet_gif" if path.lower().endswith(".gif") else "tweet_video"

    r = requests.post(
        MEDIA_UPLOAD_URL,
        auth=_auth(account),
        data={
            "command": "INIT",
            "total_bytes": total_bytes,
            "media_type": mime_type,
            "media_category": category,
        },
        timeout=60,
    )
    if r.status_code >= 400:
        raise XError(f"INIT видео -> {r.status_code}: {r.text[:300]}")
    media_id = r.json().get("media_id_string")
    if not media_id:
        raise XError(f"INIT видео: ответ без media_id: {r.text[:200]}")

    with open(path, "rb") as f:
        segment_index = 0
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            r = requests.post(
                MEDIA_UPLOAD_URL,
                auth=_auth(account),
                data={
                    "command": "APPEND",
                    "media_id": media_id,
                    "segment_index": segment_index,
                },
                files={"media": chunk},
                timeout=120,
            )
            if r.status_code >= 400:
                raise XError(
                    f"APPEND видео (сегмент {segment_index}) -> "
                    f"{r.status_code}: {r.text[:300]}"
                )
            segment_index += 1

    r = requests.post(
        MEDIA_UPLOAD_URL,
        auth=_auth(account),
        data={"command": "FINALIZE", "media_id": media_id},
        timeout=60,
    )
    if r.status_code >= 400:
        raise XError(f"FINALIZE видео -> {r.status_code}: {r.text[:300]}")

    info = r.json()
    processing = info.get("processing_info")
    while processing and processing.get("state") in ("pending", "in_progress"):
        time.sleep(processing.get("check_after_secs", 3))
        r = requests.get(
            MEDIA_UPLOAD_URL,
            auth=_auth(account),
            params={"command": "STATUS", "media_id": media_id},
            timeout=30,
        )
        if r.status_code >= 400:
            raise XError(f"STATUS видео -> {r.status_code}: {r.text[:300]}")
        info = r.json()
        processing = info.get("processing_info")

    if processing and processing.get("state") == "failed":
        raise XError(f"Обработка видео на стороне X не удалась: {processing.get('error')}")

    return media_id


def _create_tweet(text: str, media_ids: list = None, reply_to: str = None,
                  account: dict = None) -> str:
    payload = {}
    if text:
        payload["text"] = text
    if media_ids:
        payload["media"] = {"media_ids": media_ids}
    if reply_to:
        payload["reply"] = {"in_reply_to_tweet_id": reply_to}

    r = requests.post(TWEETS_URL, auth=_auth(account), json=payload, timeout=60)
    if r.status_code >= 400:
        raise XError(f"POST tweets -> {r.status_code}: {r.text[:400]}")

    return r.json()["data"]["id"]


def publish(text: str, media_entries: list, account: dict = None) -> list:
    """
    Публикует пост в X. Длинный текст уходит тредом,
    медиа прикрепляется к первому посту.

    media_entries: [{"kind": ..., "key": ...}] — путь берётся из БД,
    файл загружается напрямую.
    """
    if is_postiz(account):
        return _postiz_publish(text, media_entries, account or X_DEFAULT_ACCOUNT)
    if is_zernio(account):
        return _zernio_publish(text, media_entries, account or X_DEFAULT_ACCOUNT)

    chunks = split_text(text)
    if not chunks and not media_entries:
        raise XError("Нечего публиковать")
    if not chunks:
        chunks = [""]

    media_ids = []
    for entry in media_entries[:MAX_MEDIA]:
        record = db.get_media(entry["key"])
        if not record:
            log.warning("Медиа %s не найдено в базе", entry["key"])
            continue
        media_ids.append(_upload_media(record["path"], account))

    published, reply_to = [], None

    for i, chunk in enumerate(chunks):
        ids = media_ids if i == 0 else None
        tweet_id = _create_tweet(chunk, ids, reply_to, account)
        published.append(tweet_id)
        reply_to = tweet_id
        if i < len(chunks) - 1:
            time.sleep(2)

    return published


# --- Zernio -------------------------------------------------------------
# Вместо своих ключей X: твиттеры подключены в кабинете Zernio, у каждого
# свой accountId. Оплата постов идёт с баланса Zernio по тарифам X.
# Картинка: presign -> PUT файла в их хранилище -> publicUrl в mediaItems.

def _zernio_headers() -> dict:
    if not ZERNIO_API_KEY:
        raise XError("Не задан ZERNIO_API_KEY")
    return {"Authorization": f"Bearer {ZERNIO_API_KEY}"}


def _zernio_error(where: str, r) -> XError:
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code == 402:
        url = body.get("funding_url") or body.get("dashboard_url") or ""
        return XError(f"Zernio {where}: закончился баланс или нет карты "
                      f"(402 {body.get('code') or body.get('reason') or ''}). "
                      f"Пополнить: {url}".strip())
    if r.status_code == 401:
        return XError(f"Zernio {where}: 401 — неверный ZERNIO_API_KEY или X отозвал "
                      f"доступ; переподключите аккаунт в кабинете Zernio")
    return XError(f"Zernio {where} -> {r.status_code}: {r.text[:400]}")


def _zernio_media_type(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gif":
        return "gif"
    if ext in _VIDEO_EXTS:
        return "video"
    return "image"


def _zernio_upload(path: str) -> dict:
    """Загружает файл в хранилище Zernio, возвращает элемент для mediaItems."""
    if not os.path.exists(path):
        raise XError(f"Файл не найден: {path}")
    content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    r = requests.post(
        f"{ZERNIO_BASE_URL}/media/presign",
        headers=_zernio_headers(),
        json={"filename": os.path.basename(path), "contentType": content_type,
              "size": os.path.getsize(path)},
        timeout=60,
    )
    if r.status_code >= 400:
        raise _zernio_error("presign", r)
    info = r.json()
    if not info.get("uploadUrl") or not info.get("publicUrl"):
        raise XError(f"Zernio presign: в ответе нет uploadUrl/publicUrl: {r.text[:200]}")

    # В хранилище — без ключа Zernio, только Content-Type как при presign.
    with open(path, "rb") as f:
        up = requests.put(info["uploadUrl"], data=f,
                          headers={"Content-Type": content_type}, timeout=300)
    if up.status_code >= 400:
        raise XError(f"Zernio upload -> {up.status_code}: {up.text[:300]}")
    return {"url": info["publicUrl"], "type": _zernio_media_type(path)}


def _zernio_publish(text: str, media_entries: list, account: dict) -> list:
    # Тредов через Zernio не делаем: всегда один твит, текст ужимаем под лимит.
    text = fit(text or "")
    if not text and not media_entries:
        raise XError("Нечего публиковать")

    media_items = []
    for entry in media_entries[:MAX_MEDIA]:
        record = db.get_media(entry["key"])
        if not record:
            log.warning("Медиа %s не найдено в базе", entry["key"])
            continue
        media_items.append(_zernio_upload(record["path"]))

    payload = {
        "content": text,
        "platforms": [{"platform": "twitter",
                       "accountId": account["zernio_account_id"]}],
        "publishNow": True,
    }
    if media_items:
        payload["mediaItems"] = media_items

    r = requests.post(f"{ZERNIO_BASE_URL}/posts", headers=_zernio_headers(),
                      json=payload, timeout=120)
    if r.status_code >= 400:
        raise _zernio_error("POST posts", r)

    post = (r.json() or {}).get("post") or {}
    platforms = post.get("platforms") or []
    tw = next((p for p in platforms if p.get("platform") == "twitter"), {})
    if str(tw.get("status", "")).lower() in ("failed", "error"):
        raise XError(f"Zernio: X отклонил пост: {tw.get('error') or tw}")

    post_id = tw.get("platformPostId")
    if post_id:
        log.info("X через Zernio: опубликовано %s", tw.get("platformPostUrl") or post_id)
        return [str(post_id)]
    # Пост принят, но id твита ещё не пришёл — сохраняем id поста в Zernio.
    log.warning("Zernio принял пост (status=%s), но без platformPostId; сохраняю id %s",
                post.get("status"), post.get("_id"))
    if not post.get("_id"):
        raise XError(f"Zernio: непонятный ответ: {r.text[:300]}")
    return [str(post["_id"])]


def _zernio_whoami(account: dict) -> dict:
    acc_id = account["zernio_account_id"]
    r = requests.get(f"{ZERNIO_BASE_URL}/accounts/{acc_id}",
                     headers=_zernio_headers(), timeout=30)
    if r.status_code >= 400:
        raise _zernio_error(f"GET accounts/{acc_id}", r)
    data = r.json() or {}
    data = data.get("account") or data
    name = (data.get("username") or data.get("handle")
            or data.get("displayName") or data.get("name") or acc_id)
    return {"username": str(name).lstrip("@"), "id": acc_id}


# --- Postiz ---------------------------------------------------------------
# Твиттеры подключены в Postiz как каналы (integration), у каждого свой id —
# его видно в Postiz → «Preferences» канала или в GET /integrations.
# Ключ Public API — в заголовке Authorization как есть, без «Bearer».
# Картинка: multipart POST /upload (поле file) -> {id, path} -> в value.image.
# Лимит облака — ~100 созданий постов в час на весь аккаунт, общий с другими
# скриптами (контент-фабрикой), так что на 429 просто падаем и ждём ретрая.

def _postiz_headers() -> dict:
    if not POSTIZ_API_KEY:
        raise XError("Не задан POSTIZ_API_KEY")
    return {"Authorization": POSTIZ_API_KEY}


def _postiz_error(where: str, r) -> XError:
    if r.status_code == 401:
        return XError(f"Postiz {where}: 401 — неверный POSTIZ_API_KEY")
    if r.status_code == 429:
        return XError(f"Postiz {where}: 429 — упёрлись в лимит Public API "
                      f"(общий на аккаунт), пост уйдёт при следующей попытке")
    return XError(f"Postiz {where} -> {r.status_code}: {r.text[:400]}")


def _postiz_upload(path: str) -> dict:
    """Загружает файл в Postiz, возвращает {id, path} для value.image."""
    if not os.path.exists(path):
        raise XError(f"Файл не найден: {path}")
    content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    with open(path, "rb") as f:
        r = requests.post(
            f"{POSTIZ_BASE_URL}/upload",
            headers=_postiz_headers(),
            files={"file": (os.path.basename(path), f, content_type)},
            timeout=300,
        )
    if r.status_code >= 400:
        raise _postiz_error("upload", r)
    info = r.json() or {}
    if not info.get("id") or not info.get("path"):
        raise XError(f"Postiz upload: в ответе нет id/path: {r.text[:200]}")
    return {"id": str(info["id"]), "path": info["path"]}


def _postiz_publish(text: str, media_entries: list, account: dict) -> list:
    # Как и через Zernio: всегда один твит, текст ужат под лимит.
    text = fit(text or "")
    if not text and not media_entries:
        raise XError("Нечего публиковать")

    images = []
    for entry in media_entries[:MAX_MEDIA]:
        record = db.get_media(entry["key"])
        if not record:
            log.warning("Медиа %s не найдено в базе", entry["key"])
            continue
        images.append(_postiz_upload(record["path"]))

    integ = account["postiz_integration_id"]
    payload = {
        "type": "now",
        "date": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "shortLink": False,
        "tags": [],
        "posts": [{
            "integration": {"id": integ},
            "value": [{"content": text, "image": images}],
            "settings": {"__type": "x", "who_can_reply_post": "everyone"},
        }],
    }
    r = requests.post(f"{POSTIZ_BASE_URL}/posts", headers=_postiz_headers(),
                      json=payload, timeout=120)
    if r.status_code >= 400:
        raise _postiz_error("POST posts", r)

    data = r.json() if r.text else {}
    first = data[0] if isinstance(data, list) and data else data
    post_id = (first or {}).get("postId") or (first or {}).get("id") or (first or {}).get("group")
    if not post_id:
        raise XError(f"Postiz: непонятный ответ: {r.text[:300]}")
    # Postiz публикует в X сам, асинхронно; храним id поста в Postiz.
    log.info("X через Postiz: пост %s поставлен на публикацию (канал %s)", post_id, integ)
    return [str(post_id)]


def _postiz_whoami(account: dict) -> dict:
    integ = account["postiz_integration_id"]
    r = requests.get(f"{POSTIZ_BASE_URL}/integrations", headers=_postiz_headers(), timeout=30)
    if r.status_code >= 400:
        raise _postiz_error("GET integrations", r)
    data = r.json() or []
    items = data if isinstance(data, list) else (data.get("integrations") or [])
    it = next((i for i in items if str(i.get("id")) == integ), None)
    if not it:
        raise XError(f"Postiz: канала {integ} нет среди подключённых")
    if it.get("disabled"):
        raise XError(f"Postiz: канал {integ} отключён")
    name = it.get("profile") or it.get("username") or it.get("name") or integ
    return {"username": str(name).lstrip("@"), "id": integ}
