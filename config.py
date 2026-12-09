"""Конфигурация из переменных окружения."""

import json
import os


def _req(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"Не задана обязательная переменная окружения: {name}")
    return v


def _opt(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# --- Telegram (юзер-сессия, не бот) ---
# Бот не видит сообщения других ботов, поэтому читаем группу обычным аккаунтом.
# api_id / api_hash берутся на https://my.telegram.org -> API development tools
TELEGRAM_API_ID = int(_req("TELEGRAM_API_ID"))
TELEGRAM_API_HASH = _req("TELEGRAM_API_HASH")
# Строка сессии, получается один раз локально через gen_session.py
TELEGRAM_STRING_SESSION = _req("TELEGRAM_STRING_SESSION")
# ID групп-источников, например -1001234567890
# Можно указать несколько через запятую: "-1001234567890,-1009876543210" —
# слушатель подпишется на все сразу, паблишеру источник не важен (он видит
# только манифест и медиа, не то, из какого чата они пришли).
SOURCE_CHAT_IDS = [int(x.strip()) for x in _req("SOURCE_CHAT_ID").split(",") if x.strip()]
# Старое имя оставлено ради обратной совместимости кода, который может его
# импортировать напрямую (например, ручные /admin-скрипты) — всегда первый
# из списка, только для этого случая.
SOURCE_CHAT_ID = SOURCE_CHAT_IDS[0]

# Темы форума, которые слушать: {"chat_id": [номер темы, ...]}. Сообщения из
# других тем этого чата игнорируются целиком (медиа даже не скачиваются).
# Чат без записи слушается весь. Пример: SOURCE_TOPICS={"-1004346691060": [640]}
def _parse_topics(raw: str) -> dict:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return {str(k): {int(t) for t in v} for k, v in data.items()}
    except (ValueError, TypeError, AttributeError) as e:
        raise RuntimeError(f"SOURCE_TOPICS: ожидается JSON вида {{\"-100…\": [640]}} ({e})")


SOURCE_TOPICS = _parse_topics(_opt("SOURCE_TOPICS", ""))

# --- Threads ---
THREADS_ENABLED = _opt("THREADS_ENABLED", "true").lower() == "true"
# direct — напрямую через Threads API одним аккаунтом (THREADS_ACCESS_TOKEN);
# postiz — через Postiz, свой Threads-аккаунт на каждый источник
# (POSTIZ_THREADS_ACCOUNTS, см. ниже рядом с настройками Postiz).
THREADS_BACKEND = _opt("THREADS_BACKEND", "direct").strip().lower()
if THREADS_BACKEND not in ("direct", "postiz"):
    raise RuntimeError("THREADS_BACKEND: допустимо direct или postiz")
# Прямой API: токен, метрики, обновление токена, итоги дня.
THREADS_DIRECT = THREADS_ENABLED and THREADS_BACKEND == "direct"
THREADS_ACCESS_TOKEN = _opt("THREADS_ACCESS_TOKEN")
THREADS_USER_ID = _opt("THREADS_USER_ID")

if THREADS_DIRECT and not (THREADS_ACCESS_TOKEN and THREADS_USER_ID):
    raise RuntimeError(
        "THREADS_ENABLED=true, но не заданы THREADS_ACCESS_TOKEN / THREADS_USER_ID"
    )

# --- Instagram ---
# Публикация возможна только с Business/Creator аккаунта, связанного с
# Facebook-страницей. Токен и user_id берутся из Meta App с правом
# instagram_content_publish (см. README).
INSTAGRAM_ENABLED = _opt("INSTAGRAM_ENABLED", "false").lower() == "true"
INSTAGRAM_ACCESS_TOKEN = _opt("INSTAGRAM_ACCESS_TOKEN")
INSTAGRAM_USER_ID = _opt("INSTAGRAM_USER_ID")
INSTAGRAM_HASHTAGS = _opt("INSTAGRAM_HASHTAGS", "")
# Какой вариант текста уходит в IG. Лимит подписи большой (2200), поэтому
# по умолчанию берётся длинный вариант, как у Threads.
INSTAGRAM_SELECT_STRATEGY = _opt("INSTAGRAM_SELECT_STRATEGY", "longest").lower()
# true — в Instagram уходят только картинки (пост/карусель); видео из пачки
# отбрасываются, и если картинок нет, площадка пропускается. Нужно для
# аккаунтов, где рилсы не публикуют (например, испанский IG).
INSTAGRAM_IMAGES_ONLY = _opt("INSTAGRAM_IMAGES_ONLY", "false").lower() == "true"

if INSTAGRAM_ENABLED and not (INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID):
    raise RuntimeError(
        "INSTAGRAM_ENABLED=true, но не заданы "
        "INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID"
    )

# --- X (Twitter) ---
# OAuth 1.0a user context: ключи приложения + токены доступа своего аккаунта.
# Берутся в X Developer Portal -> Keys and tokens.
X_ENABLED = _opt("X_ENABLED", "false").lower() == "true"
X_API_KEY = _opt("X_API_KEY")
X_API_SECRET = _opt("X_API_SECRET")
X_ACCESS_TOKEN = _opt("X_ACCESS_TOKEN")
X_ACCESS_SECRET = _opt("X_ACCESS_SECRET")
X_TEXT_LIMIT = int(_opt("X_TEXT_LIMIT", "280"))
# Что делать, если текст не влезает в лимит X:
#   fit    — ужать в один твит, сохранив призыв в конце (по умолчанию)
#   thread — разрезать на связанные твиты (1/2), (2/2)
#   skip   — не публиковать в X
X_LONG_TEXT_MODE = _opt("X_LONG_TEXT_MODE", "fit").lower()

# Несколько X-аккаунтов: каждому источнику (chat_id группы, откуда пришёл кит)
# можно назначить свой аккаунт. JSON вида
#   {"-1003952139185": {"api_key": "...", "api_secret": "...",
#                       "access_token": "...", "access_secret": "..."},
#    "-1003996941088": {...}}
# Источник, которого нет в X_ACCOUNTS, идёт в основной аккаунт (X_API_KEY и
# остальные X_* выше). Если основной не задан — такой источник в X не пишет.
_X_FIELDS = ("api_key", "api_secret", "access_token", "access_secret")


def _parse_x_accounts(raw: str) -> dict:
    if not raw:
        return {}
    import json
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise RuntimeError(f"X_ACCOUNTS: невалидный JSON ({e})") from None
    if not isinstance(data, dict):
        raise RuntimeError("X_ACCOUNTS должен быть JSON-объектом {chat_id: ключи}")
    out = {}
    for chat_id, acc in data.items():
        if not isinstance(acc, dict) or not all(acc.get(f) for f in _X_FIELDS):
            raise RuntimeError(
                f"X_ACCOUNTS[{chat_id}]: нужны все поля {', '.join(_X_FIELDS)}"
            )
        out[str(chat_id)] = {f: str(acc[f]).strip() for f in _X_FIELDS}
    return out


# Через что постим в X:
#   direct — напрямую в X API своими ключами developer-аккаунта (как раньше)
#   zernio — через Zernio: developer-аккаунт X не нужен, твиттеры подключаются
#            в кабинете Zernio, оплата с одного баланса Zernio
#   postiz — через Postiz (облако или свой сервер): твиттеры подключены как
#            каналы Postiz, постим через его Public API одним ключом
X_BACKEND = _opt("X_BACKEND", "direct").lower()
if X_BACKEND not in ("direct", "zernio", "postiz"):
    raise RuntimeError("X_BACKEND должен быть direct, zernio или postiz")

# --- Zernio (только при X_BACKEND=zernio) ---
# ZERNIO_API_KEY    — ключ из кабинета Zernio (один на все аккаунты)
# ZERNIO_ACCOUNT_ID — accountId основного X-аккаунта в Zernio
# ZERNIO_ACCOUNTS   — свой X-аккаунт на источник: {"chat_id": "accountId", ...}
ZERNIO_API_KEY = _opt("ZERNIO_API_KEY")
ZERNIO_ACCOUNT_ID = _opt("ZERNIO_ACCOUNT_ID")
ZERNIO_BASE_URL = _opt("ZERNIO_BASE_URL", "https://zernio.com/api/v1").rstrip("/")


def _parse_zernio_accounts(raw: str) -> dict:
    if not raw:
        return {}
    import json
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise RuntimeError(f"ZERNIO_ACCOUNTS: невалидный JSON ({e})") from None
    if not isinstance(data, dict):
        raise RuntimeError("ZERNIO_ACCOUNTS должен быть JSON-объектом {chat_id: accountId}")
    out = {}
    for chat_id, acc_id in data.items():
        if not isinstance(acc_id, str) or not acc_id.strip():
            raise RuntimeError(f"ZERNIO_ACCOUNTS[{chat_id}]: нужен accountId строкой")
        out[str(chat_id)] = {"zernio_account_id": acc_id.strip()}
    return out


# --- Postiz (только при X_BACKEND=postiz) ---
# POSTIZ_API_KEY        — ключ Public API (Postiz → Settings → Developers), один на все каналы
# POSTIZ_INTEGRATION_ID — id канала Postiz основного X-аккаунта
# POSTIZ_ACCOUNTS       — свой канал на источник: {"chat_id": "integrationId", ...}
# POSTIZ_BASE_URL       — адрес Public API; для своего сервера свой
POSTIZ_API_KEY = _opt("POSTIZ_API_KEY")
POSTIZ_INTEGRATION_ID = _opt("POSTIZ_INTEGRATION_ID")
POSTIZ_BASE_URL = _opt("POSTIZ_BASE_URL", "https://api.postiz.com/public/v1").rstrip("/")


def _parse_postiz_accounts(raw: str) -> dict:
    if not raw:
        return {}
    import json
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise RuntimeError(f"POSTIZ_ACCOUNTS: невалидный JSON ({e})") from None
    if not isinstance(data, dict):
        raise RuntimeError("POSTIZ_ACCOUNTS должен быть JSON-объектом {chat_id: integrationId}")
    out = {}
    for chat_id, integ in data.items():
        if not isinstance(integ, str) or not integ.strip():
            raise RuntimeError(f"POSTIZ_ACCOUNTS[{chat_id}]: нужен id канала Postiz строкой")
        out[str(chat_id)] = {"postiz_integration_id": integ.strip()}
    return out


# Threads через Postiz: {"chat_id": "integrationId Threads-канала в Postiz", ...}.
# Для темы форума ключ — "chat_id:номер_темы" (например "-1004346691060:640").
# Источник, которого нет в списке, в Threads не публикуется.
POSTIZ_THREADS_ACCOUNTS = {
    k: v["postiz_integration_id"]
    for k, v in _parse_postiz_accounts(_opt("POSTIZ_THREADS_ACCOUNTS")).items()
}
if THREADS_ENABLED and THREADS_BACKEND == "postiz":
    if not POSTIZ_API_KEY:
        raise RuntimeError("THREADS_BACKEND=postiz, но не задан POSTIZ_API_KEY")
    if not POSTIZ_THREADS_ACCOUNTS:
        raise RuntimeError("THREADS_BACKEND=postiz, но пуст POSTIZ_THREADS_ACCOUNTS")


# --- TikTok (фото-карусели через Postiz) ---
# Публикуются только посты с картинками; картинки уходят каруселью.
# POSTIZ_TIKTOK_ACCOUNTS: {"chat_id": "integrationId TikTok-канала в Postiz", ...}
# Источник, которого нет в списке, в TikTok не публикуется.
TIKTOK_ENABLED = _opt("TIKTOK_ENABLED", "false").lower() == "true"
POSTIZ_TIKTOK_ACCOUNTS = {
    k: v["postiz_integration_id"]
    for k, v in _parse_postiz_accounts(_opt("POSTIZ_TIKTOK_ACCOUNTS")).items()
}
TIKTOK_PRIVACY = _opt("TIKTOK_PRIVACY", "PUBLIC_TO_EVERYONE").strip().upper()
TIKTOK_AUTO_MUSIC = _opt("TIKTOK_AUTO_MUSIC", "true").lower() == "true"
TIKTOK_HASHTAGS = _opt("TIKTOK_HASHTAGS", "")
TIKTOK_MIN_IMAGES = int(_opt("TIKTOK_MIN_IMAGES", "1"))
if TIKTOK_ENABLED:
    if not POSTIZ_API_KEY:
        raise RuntimeError("TIKTOK_ENABLED=true, но не задан POSTIZ_API_KEY")
    if not POSTIZ_TIKTOK_ACCOUNTS:
        raise RuntimeError("TIKTOK_ENABLED=true, но пуст POSTIZ_TIKTOK_ACCOUNTS")


if X_BACKEND == "postiz":
    X_ACCOUNTS = _parse_postiz_accounts(_opt("POSTIZ_ACCOUNTS"))
    X_DEFAULT_ACCOUNT = (
        {"postiz_integration_id": POSTIZ_INTEGRATION_ID} if POSTIZ_INTEGRATION_ID else None
    )
    if X_ENABLED and not POSTIZ_API_KEY:
        raise RuntimeError("X_BACKEND=postiz, но не задан POSTIZ_API_KEY")
    if X_ENABLED and not (X_DEFAULT_ACCOUNT or X_ACCOUNTS):
        raise RuntimeError(
            "X_BACKEND=postiz, но нет аккаунтов: задайте POSTIZ_INTEGRATION_ID "
            "и/или POSTIZ_ACCOUNTS"
        )
elif X_BACKEND == "zernio":
    X_ACCOUNTS = _parse_zernio_accounts(_opt("ZERNIO_ACCOUNTS"))
    X_DEFAULT_ACCOUNT = (
        {"zernio_account_id": ZERNIO_ACCOUNT_ID} if ZERNIO_ACCOUNT_ID else None
    )
    if X_ENABLED and not ZERNIO_API_KEY:
        raise RuntimeError("X_BACKEND=zernio, но не задан ZERNIO_API_KEY")
    if X_ENABLED and not (X_DEFAULT_ACCOUNT or X_ACCOUNTS):
        raise RuntimeError(
            "X_BACKEND=zernio, но нет аккаунтов: задайте ZERNIO_ACCOUNT_ID "
            "и/или ZERNIO_ACCOUNTS"
        )
else:
    X_ACCOUNTS = _parse_x_accounts(_opt("X_ACCOUNTS"))
    X_DEFAULT_ACCOUNT = (
        {"api_key": X_API_KEY, "api_secret": X_API_SECRET,
         "access_token": X_ACCESS_TOKEN, "access_secret": X_ACCESS_SECRET}
        if all([X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET]) else None
    )

    if X_ENABLED and not (X_DEFAULT_ACCOUNT or X_ACCOUNTS):
        raise RuntimeError(
            "X_ENABLED=true, но нет ключей: задайте X_API_KEY, X_API_SECRET, "
            "X_ACCESS_TOKEN, X_ACCESS_SECRET и/или X_ACCOUNTS"
        )
    if X_ENABLED and not X_DEFAULT_ACCOUNT and any([X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET]):
        raise RuntimeError(
            "Основной X-аккаунт задан не полностью: нужны все четыре "
            "X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET"
        )

# --- Сервис ---
# Публичный адрес на Railway без слэша в конце - по нему Threads качает медиа.
PUBLIC_BASE_URL = _req("PUBLIC_BASE_URL").rstrip("/")

# Секрет для ручных /admin-эндпоинтов (например, повторной публикации
# старого поста на новую площадку). Пусто = эндпоинты отключены.
ADMIN_TOKEN = _opt("ADMIN_TOKEN", "")

# Каталог Railway Volume. Тут лежат и база, и скачанные медиафайлы.
DATA_DIR = _opt("DATA_DIR", "/data")
DB_PATH = _opt("DB_PATH", os.path.join(DATA_DIR, "app.db"))
MEDIA_DIR = _opt("MEDIA_DIR", os.path.join(DATA_DIR, "media"))

# --- Фильтр постов ---
# Публиковать только посты с этой фразой. Пусто = все.
# Несколько вариантов через | (сработает любой).
# --- YouTube (Shorts) ---
# OAuth refresh-токен канала: получить один раз скриптом youtube_auth.py.
# Клиент (Desktop app) создаётся в Google Cloud -> Google Auth Platform -> Clients.
# Пока проект не прошёл аудит YouTube API, видео, загруженные через API, YouTube
# делает приватными — это ограничение Google.
YOUTUBE_ENABLED = _opt("YOUTUBE_ENABLED", "false").lower() == "true"
YOUTUBE_CLIENT_ID = _opt("YOUTUBE_CLIENT_ID")
YOUTUBE_CLIENT_SECRET = _opt("YOUTUBE_CLIENT_SECRET")
YOUTUBE_REFRESH_TOKEN = _opt("YOUTUBE_REFRESH_TOKEN")
YOUTUBE_PRIVACY = _opt("YOUTUBE_PRIVACY", "public").lower()
# Необязательный API-ключ (Google Cloud -> Credentials -> API key) для статистики
# публичных видео, если у refresh-токена нет права youtube.readonly.
YOUTUBE_API_KEY = _opt("YOUTUBE_API_KEY")
YOUTUBE_CATEGORY_ID = _opt("YOUTUBE_CATEGORY_ID", "17")  # 17 = Sports
if YOUTUBE_ENABLED and not all([YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN]):
    raise RuntimeError(
        "YOUTUBE_ENABLED=true, но заданы не все ключи: "
        "YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN"
    )
if YOUTUBE_PRIVACY not in ("public", "unlisted", "private"):
    raise RuntimeError("YOUTUBE_PRIVACY: допустимо public, unlisted или private")

POST_FILTER_PHRASE = _opt("POST_FILTER_PHRASE", "")
# Фильтр zip-китов по имени файла и подписи (POST_FILTER_PHRASE на них не
# действует). Фразы через "|", регистр не важен. Кит обрабатывается, только
# если любая фраза есть в имени zip или в подписи к нему. Пример для
# испанской версии: KIT_FILE_PHRASE=-es.zip|[ES]. Пусто = берутся все киты.
KIT_FILE_PHRASE = _opt("KIT_FILE_PHRASE", "")
# Обратный фильтр: кит пропускается, если любая из фраз есть в имени zip или
# в подписи. Нужен переводному сервису (TRANSLATE_TO): approvals-группы
# присылают и английские, и испанские киты, а переводить надо только
# английские. Пример: KIT_EXCLUDE_PHRASE=-es.zip|[ES]
KIT_EXCLUDE_PHRASE = _opt("KIT_EXCLUDE_PHRASE", "")
# Вырезать фразу-маркер из текста перед публикацией.
STRIP_FILTER_PHRASE = _opt("STRIP_FILTER_PHRASE", "false").lower() == "true"

# Никогда не публиковать пост, если в тексте есть любая из этих фраз —
# в отличие от POST_FILTER_PHRASE (обязан совпасть), эта исключает.
# По умолчанию отсекает служебные заглушки самого бота-предиктора
# ("... needs a human because: panel split 5-5 of 10 ..."), которые
# утекают в кит как обычный текст площадки, когда панель моделей
# разошлась и бот сам просит ручную проверку вместо публикации.
# "rehearsal"/"lynaix" — тестовые прогоны предиктора (REHEARSAL LYNAIX-524):
# такие посты не должны попадать в соцсети.
POST_EXCLUDE_PHRASE = _opt("POST_EXCLUDE_PHRASE", "needs a human|rehearsal|lynaix")

# --- Маршрутизация: какой формат источника на какие площадки публикуется ---
# Три формата: kit (zip-набор), manifest (манифест + фото), legacy (текст без
# манифеста). Один матч приходит всеми тремя, поэтому у каждого формата своя
# роль, а не "всё на все площадки".
#
# По умолчанию: kit -> Instagram и X; manifest -> все площадки; legacy -> никуда.
# Переопределяется JSON-ом ROUTING: ключ "default" — для всех чатов, остальные
# ключи — chat_id источника (перекрывают default для этого чата). Формат,
# которого в записи нет, берётся из следующего уровня.
#
# Пример:
#   ROUTING={
#     "-1003996941088": {"manifest": ["threads"]},
#     "-1003952139185": {"manifest": ["threads"]}
#   }
_PLATFORM_NAMES = {"threads", "instagram", "x", "youtube", "tiktok"}
_FORMATS = ("kit", "manifest", "legacy")
ROUTING_DEFAULT = {
    "kit": ["instagram", "x", "youtube"],
    "manifest": ["threads", "instagram", "x"],
    "legacy": [],
}


def _parse_routing(raw: str) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        out = {}
        for chat, formats in data.items():
            key = "default" if chat == "default" else str(int(chat))
            out[key] = {}
            for fmt, platforms in formats.items():
                fmt = str(fmt).lower()
                if fmt not in _FORMATS:
                    raise ValueError(f"неизвестный формат {fmt!r} (допустимо: {', '.join(_FORMATS)})")
                names = [str(p).lower() for p in platforms]
                bad = [p for p in names if p not in _PLATFORM_NAMES]
                if bad:
                    raise ValueError(f"неизвестная площадка {bad} (допустимо: threads, instagram, x, youtube, tiktok)")
                out[key][fmt] = names
        return out
    except Exception as e:
        raise RuntimeError(f"ROUTING: не удалось разобрать JSON — {e}")


ROUTING = _parse_routing(_opt("ROUTING", ""))

# --- Защита от дублей ---
# Один матч приходит несколькими путями (zip-кит, манифест + фото, старый
# текст без манифеста). Перед публикацией пост "занимает" ключ
# (матч + тип поста + площадка); второй такой же пост пропускается.
DEDUP_ENABLED = _opt("DEDUP_ENABLED", "true").lower() == "true"
# Сколько часов занятый ключ считается актуальным. Дольше — это уже другой
# матч тех же команд.
DEDUP_WINDOW_HOURS = float(_opt("DEDUP_WINDOW_HOURS", "18"))
# Запасной приоритет источников (zip-кит > манифест > старый текст), если
# маршрутизация ROUTING не развела форматы по площадкам: менее приоритетные
# ждут, пока лучший вариант займёт ключ матча:
#  - старый текст без манифеста — перед публикацией куда угодно;
#  - манифест — перед публикацией в Instagram и X (в Threads идёт сразу).
# По умолчанию 0 (не ждать). Старый текст опережает кит минут на 13 — если
# понадобится, 1500.
DEDUP_LEGACY_GRACE_SECONDS = int(_opt("DEDUP_LEGACY_GRACE_SECONDS", "0"))
DEDUP_MANIFEST_GRACE_SECONDS = int(_opt("DEDUP_MANIFEST_GRACE_SECONDS", "0"))

# --- Схлопывание дублей ---
# Один матч приходит несколькими вариантами подряд (instagram, x, длинный).
# Сообщения, пришедшие в пределах этого окна, считаются одной пачкой.
BURST_WINDOW_SECONDS = int(_opt("BURST_WINDOW_SECONDS", "180"))
# Сколько ждать после последнего сообщения пачки, прежде чем публиковать.
BURST_WAIT_SECONDS = int(_opt("BURST_WAIT_SECONDS", "45"))
# Сколько ждать текст, если манифест и картинки уже пришли.
# Пачка с манифестом не закрывается как пустая, пока не истечёт это время:
# текст от источника иногда приходит на минуту позже картинок.
TEXT_WAIT_SECONDS = int(_opt("TEXT_WAIT_SECONDS", "600"))

# Какой вариант из пачки публиковать: longest | shortest | first | last
# Для Threads (лимит 500) обычно подходит длинный вариант.
SELECT_STRATEGY = _opt("SELECT_STRATEGY", "longest").lower()

# Отдельная стратегия для X: лимит 280 символов, поэтому по умолчанию
# берётся самый короткий вариант, чтобы не резать пост в тред.
X_SELECT_STRATEGY = _opt("X_SELECT_STRATEGY", "shortest").lower()

# Публиковать только манифесты этих типов, через запятую.
# Тип берётся из шапки: "threads · scoreboard · Матч" -> scoreboard.
# Пусто = публиковать все типы.
MANIFEST_TYPES = _opt("MANIFEST_TYPES", "")
# Языки манифестов, которые публикует сервис. Источник шлёт по матчу несколько
# манифестов: без метки (английский) и с меткой «[ES] threads · …». Без фильтра
# публиковался тот, что пришёл первым, — так в английский Threads уходил испанский.
# Через запятую; манифест без метки считается языком MANIFEST_DEFAULT_LANG.
# Пусто = все языки. Примеры: MANIFEST_LANGS=en (английский сервис), MANIFEST_LANGS=pt-br.
MANIFEST_LANGS = {x.strip().lower() for x in _opt("MANIFEST_LANGS", "").split(",") if x.strip()}
MANIFEST_DEFAULT_LANG = _opt("MANIFEST_DEFAULT_LANG", "en").strip().lower()

# --- Прочее ---
WORKER_INTERVAL_SECONDS = int(_opt("WORKER_INTERVAL_SECONDS", "10"))
MAX_ATTEMPTS = int(_opt("MAX_ATTEMPTS", "5"))
ALLOW_EMPTY_TEXT = _opt("ALLOW_EMPTY_TEXT", "true").lower() == "true"

# Видео-кит от AI Match Lab / cs-match-lab (поле "videos" в kit.json).
# Временный рубильник: пока false — видео из зип-китов не подхватываются
# вообще, как будто их там нет (картинки из того же кита публикуются как
# обычно). Включить обратно — поставить true.
VIDEO_KIT_ENABLED = _opt("VIDEO_KIT_ENABLED", "true").lower() == "true"

# Генератор видео (ai-match-lab, режим --serve). Если задан, каждый zip-кит бота
# (в архиве есть blank/blank.json) дополнительно пересылается ему POST'ом на
# {VIDEO_GENERATOR_URL}/kit — он делает видео и кладёт готовый кит в группу,
# которую мы читаем. Пусто — пересылка выключена. Токен тот же, что KIT_API_TOKEN
# у генератора. Внутри одного Railway-проекта удобнее приватный адрес вида
# http://ai-match-lab.railway.internal:8080 (без публичного домена).
VIDEO_GENERATOR_URL = _opt("VIDEO_GENERATOR_URL").rstrip("/")
VIDEO_GENERATOR_TOKEN = _opt("VIDEO_GENERATOR_TOKEN")

if VIDEO_GENERATOR_URL and not VIDEO_GENERATOR_TOKEN:
    raise RuntimeError("VIDEO_GENERATOR_URL задан, а VIDEO_GENERATOR_TOKEN — нет")

# X: публиковать пост, только если в нём есть хотя бы одна картинка.
# Постов "голым текстом" в X быть не должно.
X_REQUIRE_IMAGE = _opt("X_REQUIRE_IMAGE", "true").lower() == "true"

# То же самое правило для Threads.
THREADS_REQUIRE_IMAGE = _opt("THREADS_REQUIRE_IMAGE", "true").lower() == "true"
# Убирать хештеги, пришедшие из источника.
STRIP_HASHTAGS = _opt("STRIP_HASHTAGS", "false").lower() == "true"

# Свои хештеги, дописываются в конец поста — общий набор "по умолчанию",
# используется, если для конкретного источника (см. SOURCE_HASHTAGS ниже)
# нет отдельных тегов, а также как теги для площадок из этого источника,
# которые в SOURCE_HASHTAGS не переопределены.
# Формат любой: "#cs2 #esports" или "cs2, esports".
# Теги, уже есть в тексте, повторно не добавляются.
THREADS_HASHTAGS = _opt("THREADS_HASHTAGS", "")
X_HASHTAGS = _opt("X_HASHTAGS", "")

# Хештеги по вертикали (футбол/UFC/esports/...), а не один общий набор на
# все посты — иначе предикт по футболу уходит с "#cs2 #esports" и наоборот.
# Вертикаль определяется тем, из какого именно Telegram-чата (SOURCE_CHAT_ID)
# пришёл пост — это надёжнее, чем парсить тип из текста манифеста.
#
# Формат — JSON, ключ: chat_id источника (то же число, что в SOURCE_CHAT_ID),
# значение: теги по площадкам. Площадка, не указанная для источника, берёт
# теги из общей переменной (THREADS_HASHTAGS/X_HASHTAGS/INSTAGRAM_HASHTAGS).
#
# Пример:
#   SOURCE_HASHTAGS={
#     "-1004346691060": {"x": "#cs2 #esports #coinplay", "threads": "#cs2 #esports"},
#     "-1004233066920": {"x": "#football #soccer #coinplay", "threads": "#football"},
#     "-1004314031415": {"x": "#ufc #mma #coinplay", "threads": "#ufc"}
#   }
_SOURCE_HASHTAGS_RAW = _opt("SOURCE_HASHTAGS", "")
if _SOURCE_HASHTAGS_RAW:
    try:
        SOURCE_HASHTAGS = {
            str(int(chat_id)): {str(k).lower(): v for k, v in tags.items()}
            for chat_id, tags in json.loads(_SOURCE_HASHTAGS_RAW).items()
        }
    except Exception as e:
        raise RuntimeError(f"SOURCE_HASHTAGS: не удалось разобрать JSON — {e}")
else:
    SOURCE_HASHTAGS = {}

# --- Константы Threads API ---
THREADS_TEXT_LIMIT = 500
THREADS_GRAPH = "https://graph.threads.net/v1.0"

# --- Константы Instagram API ---
INSTAGRAM_CAPTION_LIMIT = 2200
# Токен получен через Facebook Login (FB-страница + Graph API Explorer,
# токен вида "EAA...") -> используем домен graph.facebook.com.
# (Есть отдельный флоу "Instagram API с прямым Instagram Login" с токенами
# вида "IGAA...", который ходит через graph.instagram.com — это НЕ наш
# случай, не перепутать при повторной настройке в будущем.)
IG_GRAPH = "https://graph.facebook.com/v21.0"

# Для автопродления токена (fb_exchange_token) нужны данные приложения —
# те же, что в Meta App: developers.facebook.com/apps/<APP_ID>/settings/basic/
META_APP_ID = _opt("META_APP_ID")
META_APP_SECRET = _opt("META_APP_SECRET")

# --- Статистика постов (просмотры/лайки по площадкам) ---
# Бот, которым отчёт шлётся в Telegram-чат (не юзер-сессия Telethon —
# обычный Bot API токен от @BotFather, добавленный в целевой чат).
TELEGRAM_BOT_TOKEN = _opt("TELEGRAM_BOT_TOKEN")
# Чат/группа, куда слать еженедельный и ручной отчёт. Отрицательное число
# для группы — например -1004364911823. Узнать: добавить бота в чат,
# написать туда что угодно, дёрнуть
# https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/getUpdates и посмотреть chat.id.
STATS_CHAT_ID = _opt("STATS_CHAT_ID")
# Автоматический еженедельный отчёт включён, только если заданы и токен, и чат.
STATS_ENABLED = (
    _opt("STATS_ENABLED", "true").lower() == "true"
    and bool(TELEGRAM_BOT_TOKEN and STATS_CHAT_ID)
)
STATS_INTERVAL_DAYS = int(_opt("STATS_INTERVAL_DAYS", "7"))
# Подпись отчёта этого сервиса (например "UFC", "Dota 2"): когда у каждой
# вертикали свой сервис и свой X-аккаунт, по ней видно, чей это отчёт.
STATS_LABEL = _opt("STATS_LABEL")
# Не повторять попытку отправки раньше чем через это время после последней
# (успешной или нет) — защита от долбёжки Instagram/Threads/X API по кругу,
# если Telegram недоступен (неверный STATS_CHAT_ID, бот не в чате и т.п.).
STATS_RETRY_COOLDOWN_SECONDS = int(_opt("STATS_RETRY_COOLDOWN_SECONDS", str(3600)))

# --- Итоги прогнозов из CoinPlay API (recap.py) ---
# Раз в сутки сервис берёт из API проверенные прогнозы (grades) и публикует
# в Threads/X текстовый пост «итоги вчера», по понедельникам — недельную
# сводку точности. Работает на любом сервисе, где включены Threads и/или X.
RECAP_ENABLED = _opt("RECAP_ENABLED", "false").lower() == "true"
COINPLAY_API_URL = _opt("COINPLAY_API_URL", "https://209.38.103.35/api/v1").rstrip("/")
COINPLAY_API_KEY = _opt("COINPLAY_API_KEY")
# API по голому IP со своим сертификатом: вместо отключения проверки TLS
# закрепляем отпечаток сертификата (sha256, hex, двоеточия можно оставить).
# Получить: openssl s_client -connect 209.38.103.35:443 </dev/null 2>/dev/null \
#           | openssl x509 -noout -fingerprint -sha256
COINPLAY_API_CERT_SHA256 = _opt("COINPLAY_API_CERT_SHA256").replace(":", "").lower()
# Какие вертикали включать: soccer, ufc, tennis, dota2, cs2, lol, valorant.
# У сервиса одной вертикали (например X-аккаунт по футболу) — одно значение.
RECAP_DISCIPLINES = [x.strip().lower() for x in
                     _opt("RECAP_DISCIPLINES", "soccer,ufc,tennis,dota2,cs2,valorant").split(",")
                     if x.strip()]
# На какие площадки публиковать итоги. По умолчанию только Threads: в X
# вертикальные аккаунты (теннис, UFC, Dota 2...) итоги других вертикалей
# получать не должны. Чтобы включить X — явно "threads,x".
RECAP_PLATFORMS = [x.strip().lower() for x in
                   _opt("RECAP_PLATFORMS", "threads").split(",") if x.strip()]
RECAP_LANG = _opt("RECAP_LANG", "es").lower()          # es | en
RECAP_TZ = _opt("RECAP_TZ", "Europe/Madrid")
RECAP_HOUR = int(_opt("RECAP_HOUR", "9"))              # час публикации по RECAP_TZ
RECAP_WEEKLY_DAY = int(_opt("RECAP_WEEKLY_DAY", "0"))  # 0 = понедельник, -1 = выкл.
# Проценты показываем, только если проверенных прогнозов не меньше порога —
# на 6 матчах «67%» вводит в заблуждение.
RECAP_MIN_SAMPLE = int(_opt("RECAP_MIN_SAMPLE", "20"))         # накопленная точность
RECAP_WEEKLY_MIN_SAMPLE = int(_opt("RECAP_WEEKLY_MIN_SAMPLE", "10"))
RECAP_FOOTER = _opt("RECAP_FOOTER")                    # необязательная строка в конце
RECAP_THREADS_TAG = _opt("RECAP_THREADS_TAG", "CoinplayAI")
RECAP_X_HASHTAGS = _opt("RECAP_X_HASHTAGS")            # например "#CoinplayAI"
RECAP_DRY_RUN = _opt("RECAP_DRY_RUN", "false").lower() == "true"  # только в лог
RECAP_RETRY_COOLDOWN_SECONDS = int(_opt("RECAP_RETRY_COOLDOWN_SECONDS", "3600"))

if RECAP_ENABLED and not COINPLAY_API_KEY:
    raise RuntimeError("RECAP_ENABLED=true, но не задан COINPLAY_API_KEY")

# --- Перевод текста перед публикацией (например, Бразилия) ---
# TRANSLATE_TO: pt-BR (или pt) / es / en. Пусто = перевод выключен.
# Переводится только текст; картинки публикуются как пришли (текст на самих
# картинках не переводится).
TRANSLATE_TO = _opt("TRANSLATE_TO", "")
TRANSLATE_MODEL = _opt("TRANSLATE_MODEL", "claude-haiku-5-5")
ANTHROPIC_API_KEY = _opt("ANTHROPIC_API_KEY")
if TRANSLATE_TO and not ANTHROPIC_API_KEY:
    raise RuntimeError("TRANSLATE_TO задан, а ANTHROPIC_API_KEY — нет")
