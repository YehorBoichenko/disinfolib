"""
Препроцесор тексту для ML-детекторів.

Базовий режим (без зовнішніх залежностей):
- Очищення HTML, URL, зайвих пробілів
- Unicode NFC нормалізація
- Нижній регістр + токенізація

Розширений режим (з опціональними пакетами):
- pymorphy3 лематизація для UK/RU (pip install pymorphy3 pymorphy3-dicts-uk)
- NLTK лематизація для EN (pip install nltk)
"""

from __future__ import annotations

import re
from typing import List, Optional

from ..utils.text_utils import clean_text, normalize_unicode, tokenize
from ..utils.logger import get_logger

logger = get_logger(__name__)


# Базові стопслова (без зовнішніх бібліотек)
_STOPWORDS: dict[str, set[str]] = {
    "uk": {
        "і", "та", "що", "як", "але", "або", "з", "у", "в", "на",
        "до", "по", "за", "від", "про", "це", "той", "ця", "те",
        "він", "вона", "вони", "ми", "ви", "я", "ж", "би", "б",
        "де", "коли", "хто", "яка", "якого", "яке",
    },
    "ru": {
        "и", "в", "на", "с", "по", "от", "к", "за", "что", "как",
        "но", "или", "также", "это", "тот", "та", "те", "он", "она",
        "они", "мы", "вы", "я", "же", "бы", "б", "где", "когда",
        "кто", "которого", "которая", "которые",
    },
    "en": {
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to",
        "for", "of", "with", "by", "is", "are", "was", "were", "be",
        "been", "has", "have", "had", "this", "that", "these", "those",
        "i", "we", "you", "he", "she", "they", "it", "its",
    },
}


class TextPreprocessor:
    """
    Нормалізує текст для ML-аналізу.

    Args:
        lemmatize: Вмикає лематизацію якщо pymorphy3/NLTK встановлено.
        remove_stopwords: Видаляє стопслова з токенів.
        max_chars: Максимальна кількість символів (обрізається при перевищенні).
    """

    def __init__(
        self,
        lemmatize: bool = False,
        remove_stopwords: bool = False,
        max_chars: int = 4096,
    ):
        self._lemmatize = lemmatize
        self._remove_stopwords = remove_stopwords
        self._max_chars = max_chars

        # Лематизатори (ліниво ініціалізуються)
        self._morph_uk: Optional[object] = None
        self._morph_ru: Optional[object] = None
        self._nltk_lemmatizer: Optional[object] = None

        if lemmatize:
            self._init_lemmatizers()

    # ------------------------------------------------------------------ #
    # Публічний API                                                        #
    # ------------------------------------------------------------------ #

    def process(self, text: str, language: str = "uk") -> str:
        """
        Нормалізує текст: очищення → unicode → опціональна лематизація.

        Args:
            text: Вхідний текст (може містити HTML, URL, emoji).
            language: ISO 639-1 код мови.

        Returns:
            Нормалізований рядок.
        """
        if not text:
            return ""

        text = clean_text(text, remove_urls=True, remove_html=True)
        text = normalize_unicode(text)

        if len(text) > self._max_chars:
            text = text[: self._max_chars]

        if self._lemmatize:
            text = self._do_lemmatize(text, language)

        return text.strip()

    def tokenize_and_process(self, text: str, language: str = "uk") -> List[str]:
        """
        Нормалізує текст та повертає список токенів.

        Args:
            text: Вхідний текст.
            language: ISO 639-1 код мови.

        Returns:
            Список нормалізованих токенів (нижній регістр, без пунктуації).
        """
        processed = self.process(text, language)
        tokens = tokenize(processed)

        if self._remove_stopwords:
            tokens = self._filter_stopwords(tokens, language)

        return tokens

    # ------------------------------------------------------------------ #
    # Лематизація                                                          #
    # ------------------------------------------------------------------ #

    def _init_lemmatizers(self) -> None:
        """Ліниво ініціалізує лематизатори якщо пакети доступні."""
        # pymorphy3 для UK
        try:
            import pymorphy3
            import pymorphy3_dicts_uk  # noqa: F401
            self._morph_uk = pymorphy3.MorphAnalyzer(lang="uk")
            logger.debug("pymorphy3 (UK) ініціалізовано")
        except ImportError:
            logger.debug("pymorphy3-dicts-uk не знайдено, лематизація UK вимкнена")

        # pymorphy3 для RU (якщо є)
        try:
            import pymorphy3
            # Перевіряємо що pymorphy2-dicts-ru або pymorphy3-dicts-ru доступні
            self._morph_ru = pymorphy3.MorphAnalyzer(lang="ru")
            logger.debug("pymorphy3 (RU) ініціалізовано")
        except (ImportError, ValueError):
            logger.debug("pymorphy3 RU аналізатор не знайдено, лематизація RU вимкнена")

        # NLTK для EN
        try:
            from nltk.stem import WordNetLemmatizer
            import nltk
            try:
                from nltk.corpus import wordnet  # noqa: F401
            except LookupError:
                nltk.download("wordnet", quiet=True)
                nltk.download("omw-1.4", quiet=True)
            self._nltk_lemmatizer = WordNetLemmatizer()
            logger.debug("NLTK WordNetLemmatizer ініціалізовано")
        except ImportError:
            logger.debug("NLTK не знайдено, лематизація EN вимкнена")

    def _do_lemmatize(self, text: str, language: str) -> str:
        """Лематизує текст відповідним аналізатором."""
        if language == "uk" and self._morph_uk:
            return self._lemmatize_morph(text, self._morph_uk)
        if language == "ru" and self._morph_ru:
            return self._lemmatize_morph(text, self._morph_ru)
        if language == "en" and self._nltk_lemmatizer:
            return self._lemmatize_en(text)
        return text

    @staticmethod
    def _lemmatize_morph(text: str, morph) -> str:
        """Лематизація через pymorphy3."""
        words = re.findall(r"\b\w+\b", text)
        result_words = []
        for word in words:
            parsed = morph.parse(word)
            normal = parsed[0].normal_form if parsed else word
            result_words.append(normal)
        return " ".join(result_words)

    def _lemmatize_en(self, text: str) -> str:
        """Лематизація через NLTK."""
        words = re.findall(r"\b\w+\b", text.lower())
        lemmas = [self._nltk_lemmatizer.lemmatize(w) for w in words]
        return " ".join(lemmas)

    # ------------------------------------------------------------------ #
    # Стопслова                                                            #
    # ------------------------------------------------------------------ #

    def _filter_stopwords(self, tokens: List[str], language: str) -> List[str]:
        """Видаляє стопслова з токенів."""
        stops = _STOPWORDS.get(language, set())
        return [t for t in tokens if t not in stops and len(t) > 1]

    # ------------------------------------------------------------------ #
    # Утиліти                                                              #
    # ------------------------------------------------------------------ #

    @staticmethod
    def is_lemmatization_available(language: str) -> bool:
        """Перевіряє чи доступна лематизація для заданої мови."""
        if language in ("uk", "ru"):
            try:
                import pymorphy3  # noqa: F401
                return True
            except ImportError:
                return False
        if language == "en":
            try:
                import nltk  # noqa: F401
                return True
            except ImportError:
                return False
        return False
