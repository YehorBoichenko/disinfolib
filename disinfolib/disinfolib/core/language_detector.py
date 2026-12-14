"""
Автоматична детекція мови тексту.

Використовує langdetect — легка бібліотека без завантаження великих моделей.
Підтримує 55 мов, включаючи українську та російську.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from ..utils.logger import get_logger

logger = get_logger(__name__)

# Мови, які бібліотека підтримує патернами
SUPPORTED_LANGUAGES = {"uk", "ru", "en"}

# ISO 639-1 коди, що повертає langdetect
_LANGDETECT_AVAILABLE = False
try:
    from langdetect import detect as _ld_detect
    from langdetect import detect_langs as _ld_detect_langs
    from langdetect import DetectorFactory

    # Фіксуємо seed для детермінізму
    DetectorFactory.seed = 0
    _LANGDETECT_AVAILABLE = True
except ImportError:
    logger.warning(
        "langdetect не встановлено. Автодетекція мови недоступна. "
        "Встановіть: pip install langdetect"
    )


class LanguageDetector:
    """
    Визначає мову тексту.

    Якщо langdetect не встановлено або текст занадто короткий —
    повертає fallback_language.

    Args:
        supported: Перелік мов, які підтримує поточна конфігурація.
                   Якщо визначена мова не у списку — повертається fallback.
        fallback: Мова за замовчуванням якщо детекція неможлива.
        min_text_len: Мінімальна довжина тексту для спроби детекції.
    """

    def __init__(
        self,
        supported: Optional[List[str]] = None,
        fallback: str = "uk",
        min_text_len: int = 30,
    ):
        self._supported = set(supported or SUPPORTED_LANGUAGES)
        self._fallback = fallback
        self._min_len = min_text_len

    def detect(self, text: str) -> str:
        """
        Визначає мову рядка.

        Args:
            text: Вхідний текст.

        Returns:
            ISO 639-1 код мови ("uk", "ru", "en", ...) або fallback.
        """
        if not text or len(text.strip()) < self._min_len:
            return self._fallback

        if not _LANGDETECT_AVAILABLE:
            return self._fallback

        try:
            lang = _ld_detect(text)
            # langdetect інколи повертає "zh-cn" — беремо перші 2 символи
            lang = lang[:2]
            if lang in self._supported:
                return lang
            # Мова визначена, але не підтримується — повертаємо fallback
            logger.debug(f"Мова '{lang}' не у списку підтримуваних, fallback='{self._fallback}'")
            return self._fallback
        except Exception as e:
            logger.debug(f"Помилка langdetect: {e}")
            return self._fallback

    def detect_with_confidence(self, text: str) -> Tuple[str, float]:
        """
        Визначає мову з оцінкою впевненості.

        Returns:
            (мова, ймовірність 0.0–1.0)
        """
        if not text or len(text.strip()) < self._min_len:
            return self._fallback, 0.0

        if not _LANGDETECT_AVAILABLE:
            return self._fallback, 0.0

        try:
            results = _ld_detect_langs(text)
            if results:
                best = results[0]
                lang = best.lang[:2]
                prob = float(best.prob)
                if lang in self._supported:
                    return lang, round(prob, 3)
                return self._fallback, 0.0
        except Exception as e:
            logger.debug(f"Помилка langdetect: {e}")

        return self._fallback, 0.0

    @staticmethod
    def is_available() -> bool:
        """Чи встановлено langdetect."""
        return _LANGDETECT_AVAILABLE
