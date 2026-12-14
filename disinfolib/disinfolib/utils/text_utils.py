"""
Утиліти для роботи з текстом.
"""

import re
import unicodedata
from typing import List, Optional


# HTML теги
_RE_HTML = re.compile(r"<[^>]+>")
# URL
_RE_URL = re.compile(r"https?://\S+|www\.\S+")
# Множинні пробіли / переноси
_RE_WHITESPACE = re.compile(r"[ \t]+")
_RE_NEWLINES = re.compile(r"\n{3,}")
# Спецсимволи Telegram
_RE_TG_EMOJI = re.compile(r"[\U00010000-\U0010FFFF]", flags=re.UNICODE)


def clean_text(
    text: str,
    remove_urls: bool = True,
    remove_html: bool = True,
    normalize_whitespace: bool = True,
    strip_emoji: bool = False,
) -> str:
    """
    Очищає текст для подальшого аналізу.

    Args:
        text: Вхідний рядок.
        remove_urls: Замінити URL на ' URL '.
        remove_html: Видалити HTML теги.
        normalize_whitespace: Звести множинні пробіли до одного.
        strip_emoji: Видалити emoji (unicode > U+FFFF).

    Returns:
        Очищений рядок.
    """
    if not text:
        return ""

    if remove_html:
        text = _RE_HTML.sub(" ", text)

    if remove_urls:
        text = _RE_URL.sub(" URL ", text)

    if strip_emoji:
        text = _RE_TG_EMOJI.sub("", text)

    if normalize_whitespace:
        text = _RE_WHITESPACE.sub(" ", text)
        text = _RE_NEWLINES.sub("\n\n", text)
        text = text.strip()

    return text


def truncate(text: str, max_chars: int = 2000, suffix: str = "...") -> str:
    """Обрізає текст до max_chars символів."""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - len(suffix)] + suffix


def tokenize(text: str) -> List[str]:
    """
    Простий токенізатор: знаходить слова без зовнішніх залежностей.

    Розбиває по пробілах і пунктуації, переводить у нижній регістр.
    """
    return re.findall(r"\b\w+\b", text.lower())


def count_exclamations(text: str) -> int:
    """Кількість знаків оклику."""
    return text.count("!")


def uppercase_ratio(text: str) -> float:
    """Частка великих літер у тексті (без пробілів та знаків)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if c.isupper()) / len(letters)


def normalize_unicode(text: str) -> str:
    """Нормалізує Unicode до NFC (для порівняння кириличних символів)."""
    return unicodedata.normalize("NFC", text)


def extract_sentences(text: str) -> List[str]:
    """Розбиває текст на речення по .!?"""
    parts = re.split(r"[.!?]+", text)
    return [s.strip() for s in parts if s.strip()]


def is_too_short(text: str, min_chars: int = 20) -> bool:
    """Перевіряє, чи текст занадто короткий для аналізу."""
    return len(text.strip()) < min_chars
