"""
TikTok: фото-карусели через Postiz.

Картинки из Telegram приходят в PNG, а TikTok принимает в фото-постах только
JPEG/WebP, поэтому перед загрузкой в Postiz каждая картинка пересохраняется в JPEG.
Postiz публикует сам, асинхронно; храним id поста в Postiz.
"""

import logging
import os
import re
import time

import requests

import db
from config import TIKTOK_AUTO_MUSIC, TIKTOK_PRIVACY

log = logging.getLogger("tiktok")

MAX_IMAGES = 35          # лимит TikTok на фото-пост
MAX_SHORT_SIDE = 1080    # TikTok: не больше 1080 px по короткой стороне
TITLE_LIMIT = 90         # заголовок фото-поста
CAPTION_LIMIT = 2200     # подпись; у TikTok больше, но длинные подписи не читают

_identifier_cache = {}


class TikTokError(RuntimeError):
    pass


def _to_jpeg(path: str) -> str:
    """Картинка -> JPEG рядом с исходником, короткая сторона не больше 1080 px."""
    from PIL import Image
    out = os.path.splitext(path)[0] + ".tiktok1080.jpg"
    if os.path.exists(out):
        return out
    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (0, 0, 0))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        short = min(im.size)
        if short > MAX_SHORT_SIDE:
            k = MAX_SHORT_SIDE / short
            im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
        im.save(out, "JPEG", quality=92)
    return out


def make_title(text: str) -> str:
    """Первая содержательная строка без эмодзи по краям, до 90 символов."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            break
    else:
        return ""
    if len(line) <= TITLE_LIMIT:
        return line
    cut = line[:TITLE_LIMIT - 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,.;:-") + "…"


def make_caption(text: str) -> str:
    text = (text or "").strip()
    if len(text) <= CAPTION_LIMIT:
        return text
    return text[:CAPTION_LIMIT - 1].rstrip() + "…"


def _identifier(integration_id: str) -> str:
    """tiktok или tiktok-business — от него зависит __type в настройках поста."""
    if integration_id in _identifier_cache:
        return _identifier_cache[integration_id]
    import x_api
    r = requests.get(f"{x_api.POSTIZ_BASE_URL}/integrations",
                     headers=x_api._postiz_headers(), timeout=30)
    if r.status_code >= 400:
        raise TikTokError(str(x_api._postiz_error("GET integrations", r)))
    data = r.json() or []
    items = data if isinstance(data, list) else (data.get("integrations") or [])
    for it in items:
        ident = it.get("identifier") or it.get("providerIdentifier") or ""
        if ident.startswith("tiktok"):
            _identifier_cache[str(it.get("id"))] = ident
    if integration_id not in _identifier_cache:
        raise TikTokError(f"Postiz: TikTok-канала {integration_id} нет среди подключённых")
    return _identifier_cache[integration_id]


def settings_for(identifier: str, title: str) -> dict:
    return {
        "__type": identifier,
        "title": title,
        "privacy_level": TIKTOK_PRIVACY,
        "duet": False,
        "stitch": False,
        "comment": True,
        "autoAddMusic": "yes" if TIKTOK_AUTO_MUSIC else "no",
        "brand_content_toggle": False,
        "brand_organic_toggle": False,
        "content_posting_method": "DIRECT_POST",
    }


def publish(text: str, media_entries: list, integration_id: str) -> list:
    import x_api  # общие помощники Postiz

    images = []
    for entry in media_entries[:MAX_IMAGES]:
        if entry.get("kind") != "image":
            continue
        record = db.get_media(entry["key"])
        if not record:
            log.warning("Медиа %s не найдено в базе", entry["key"])
            continue
        images.append(x_api._postiz_upload(_to_jpeg(record["path"])))
    if not images:
        raise TikTokError("Нет картинок для карусели")

    ident = _identifier(integration_id)
    payload = {
        "type": "now",
        "date": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "shortLink": False,
        "tags": [],
        "posts": [{
            "integration": {"id": integration_id},
            "value": [{"content": make_caption(text), "image": images}],
            "settings": settings_for(ident, make_title(text)),
        }],
    }
    r = requests.post(f"{x_api.POSTIZ_BASE_URL}/posts", headers=x_api._postiz_headers(),
                      json=payload, timeout=120)
    if r.status_code >= 400:
        raise TikTokError(str(x_api._postiz_error("POST posts (tiktok)", r)))
    data = r.json() if r.text else {}
    first = data[0] if isinstance(data, list) and data else data
    post_id = (first or {}).get("postId") or (first or {}).get("id") or (first or {}).get("group")
    if not post_id:
        raise TikTokError(f"Postiz: непонятный ответ: {r.text[:300]}")
    log.info("TikTok через Postiz: карусель %s (%d фото) поставлена на публикацию (канал %s)",
             post_id, len(images), integration_id)
    return [str(post_id)]


def whoami(integration_id: str) -> dict:
    import x_api
    return x_api._postiz_whoami({"postiz_integration_id": integration_id})
