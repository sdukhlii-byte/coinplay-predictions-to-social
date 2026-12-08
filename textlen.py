"""
Длина текста так, как её считает X (twitter-text v3, «weighted length»).

Обычный len() врёт: X считает эмодзи и большинство символов вне латиницы /
кириллицы / основных знаков за 2, а любую ссылку — за 23, даже голый домен
вроде coinplay.com. Postiz проверяет длину так же и отказывает постом
«post is too long», если считать по len().

Считаем с небольшим запасом: лучше выкинуть лишний блок, чем получить отказ.
"""
import re

X_URL_WEIGHT = 23

# Ссылки и голые домены, которые X сам превращает в ссылку.
_URL_RE = re.compile(
    r"(?:https?://\S+)"
    r"|(?:\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|cc|gg|app|me|bet|co|ai|tv|xyz)\b(?:/\S*)?)",
    re.IGNORECASE,
)

# Невидимые части эмодзи-последовательностей — X их отдельно не считает.
_ZERO = {0xFE0E, 0xFE0F, 0x200D, 0x20E3}


def _char_weight(cp: int) -> int:
    if cp in _ZERO or 0x1F3FB <= cp <= 0x1F3FF:  # модификаторы цвета кожи
        return 0
    if (cp <= 0x10FF or 0x2000 <= cp <= 0x200D or 0x2010 <= cp <= 0x201F
            or 0x2032 <= cp <= 0x2037):
        return 1
    return 2


def x_len(text: str) -> int:
    """Длина текста по правилам X: эмодзи и CJK — 2, ссылка — 23."""
    if not text:
        return 0
    total = 0
    pos = 0
    for m in _URL_RE.finditer(text):
        total += sum(_char_weight(ord(ch)) for ch in text[pos:m.start()])
        total += X_URL_WEIGHT
        pos = m.end()
    total += sum(_char_weight(ord(ch)) for ch in text[pos:])
    return total
