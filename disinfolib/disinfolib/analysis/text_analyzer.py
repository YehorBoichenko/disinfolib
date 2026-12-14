"""
TextAnalyzer — головний клас для аналізу одного тексту.

Використання:
    from disinfolib import TextAnalyzer

    analyzer = TextAnalyzer()
    result = analyzer.analyze("Вороги знищать усіх! Небезпека для кожного!")
    print(result.score)          # 0.72
    print(result.techniques)     # [<appeal_to_fear>, <exaggeration>]
    print(result.is_disinformation)  # True
"""

from __future__ import annotations

import concurrent.futures
from pathlib import Path
from typing import Dict, List, Optional, Union

from .detectors.base import BaseDetector
from .detectors.rule_based import RuleBasedDetector
from .ensemble import EnsembleAnalyzer
from ..core.language_detector import LanguageDetector
from ..config.schema import DisinfoConfig
from ..models.result import AnalysisResult
from ..utils.logger import get_logger, configure_logging
from ..utils.text_utils import clean_text, is_too_short

logger = get_logger(__name__)

# Реєстр детекторів (name → клас)
_DETECTOR_REGISTRY: Dict[str, type] = {
    "rule_based": RuleBasedDetector,
}


def _register_optional_detectors() -> None:
    """Реєструє детектори з опціональних extras якщо вони встановлені."""
    try:
        from .detectors.ml_detector import MLDetector  # type: ignore
        _DETECTOR_REGISTRY["ml"] = MLDetector
    except ImportError:
        pass

    try:
        from .detectors.ai_detector import AIDetector  # type: ignore
        _DETECTOR_REGISTRY["ai"] = AIDetector
    except ImportError:
        pass


_register_optional_detectors()


class TextAnalyzer:
    """
    Аналізує окремі тексти на наявність дезінформації та пропаганди.

    Підтримує:
    - Автодетекцію мови (langdetect)
    - Кілька детекторів одночасно (ensemble)
    - Пакетний аналіз (analyze_batch)

    Args:
        config: DisinfoConfig або None (використовуються defaults).
        detectors: Список детекторів або None (з config).
        threshold: Поріг для рішення або None (з config).
        languages: Список мов або None (з config).
        patterns_dir: Директорія з YAML патернами або None (вбудовані).

    Приклад:
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Текст новини...")
        if result.is_disinformation:
            print(result.explanation)
    """

    def __init__(
        self,
        config: Optional[DisinfoConfig] = None,
        detectors: Optional[List[Union[str, BaseDetector]]] = None,
        threshold: Optional[float] = None,
        languages: Optional[List[str]] = None,
        patterns_dir: Optional[Path] = None,
    ):
        self._config = config or DisinfoConfig()
        configure_logging(self._config.log_level)

        # Пріоритет: явні параметри > config
        effective_threshold = threshold if threshold is not None else self._config.threshold
        effective_languages = languages or self._config.languages
        effective_detectors_spec = detectors or self._config.detectors

        # Ініціалізація детекторів
        self._detectors: List[BaseDetector] = self._build_detectors(
            effective_detectors_spec, patterns_dir
        )
        if not self._detectors:
            logger.warning("Жоден детектор не ініціалізовано, додаємо RuleBasedDetector за замовчуванням")
            self._detectors = [RuleBasedDetector(patterns_dir)]

        # Зберігаємо ефективний threshold
        self._threshold = effective_threshold

        # Ensemble
        self._ensemble = EnsembleAnalyzer(
            detectors=self._detectors,
            threshold=effective_threshold,
        )

        # Детектор мови
        self._lang_detector = LanguageDetector(
            supported=effective_languages,
            fallback=effective_languages[0] if effective_languages else "uk",
        )

        self._auto_detect_lang = self._config.auto_detect_language
        logger.info(
            f"TextAnalyzer ініціалізовано: детектори={[d.name for d in self._detectors]}, "
            f"threshold={effective_threshold}, мови={effective_languages}"
        )

    def analyze(
        self,
        text: str,
        language: Optional[str] = None,
    ) -> AnalysisResult:
        """
        Аналізує один текст.

        Args:
            text: Вхідний текст (може бути брудний HTML, з URL, тощо).
            language: ISO 639-1 код мови. Якщо None — автодетекція.

        Returns:
            AnalysisResult з score, is_disinformation, techniques, пояснення.
        """
        if not text or is_too_short(text, min_chars=40):
            return self._empty_result(text or "", language or "uk")

        # Очищення тексту
        cleaned = clean_text(text)

        # Визначення мови
        if language is not None:
            detected_lang = language
        elif self._auto_detect_lang:
            detected_lang = self._lang_detector.detect(cleaned)
        else:
            detected_lang = self._config.languages[0] if self._config.languages else "uk"

        logger.debug(f"Аналіз тексту (мова={detected_lang}, довжина={len(cleaned)})")

        return self._ensemble.analyze(cleaned, detected_lang)

    def analyze_batch(
        self,
        texts: List[str],
        language: Optional[str] = None,
        max_workers: Optional[int] = None,
    ) -> List[AnalysisResult]:
        """
        Аналізує список текстів.

        Args:
            texts: Список текстів.
            language: Спільна мова (або None для автодетекції кожного).
            max_workers: Кількість потоків. Якщо None — з config.

        Returns:
            Список AnalysisResult у тому ж порядку.
        """
        workers = max_workers or self._config.max_workers

        if workers <= 1 or len(texts) <= 1:
            return [self.analyze(t, language) for t in texts]

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(self.analyze, t, language) for t in texts]
            return [f.result() for f in futures]

    def _build_detectors(
        self,
        specs: List[Union[str, BaseDetector]],
        patterns_dir: Optional[Path],
    ) -> List[BaseDetector]:
        """
        Будує список детекторів зі specs.

        specs може містити рядки ("rule_based", "ml") або екземпляри BaseDetector.
        """
        result: List[BaseDetector] = []
        for spec in specs:
            if isinstance(spec, BaseDetector):
                result.append(spec)
                continue

            if spec not in _DETECTOR_REGISTRY:
                logger.warning(
                    f"Невідомий детектор '{spec}'. "
                    f"Доступні: {list(_DETECTOR_REGISTRY.keys())}"
                )
                continue

            detector_cls = _DETECTOR_REGISTRY[spec]

            # Перевірка доступності залежностей
            if not detector_cls.is_available():
                logger.debug(
                    f"Детектор '{spec}' недоступний — "
                    f"не встановлено залежності (pip install disinfolib[{spec}])"
                )
                continue

            # AI без ключа — тихо пропускаємо (не помилка конфігурації)
            if spec == "ai" and not self._config.ai_api_key:
                logger.debug("Детектор 'ai' пропущено — ai_api_key не задано")
                continue

            # Конструктор з параметрами
            try:
                if spec == "rule_based":
                    instance = detector_cls(patterns_dir=patterns_dir)
                elif spec == "ml":
                    kwargs = {}
                    ml_model = getattr(self._config, "ml_model", None)
                    if ml_model:
                        kwargs["model_name"] = ml_model
                    instance = detector_cls(**kwargs)
                elif spec == "ai":
                    instance = detector_cls(
                        provider=self._config.ai_provider or "gemini",
                        api_key=self._config.ai_api_key,
                        model=self._config.ai_model or None,
                    )
                else:
                    instance = detector_cls()
                result.append(instance)
                logger.debug(f"Детектор '{spec}' ініціалізовано")
            except Exception as e:
                logger.error(f"Помилка ініціалізації детектора '{spec}': {e}")

        return result

    def _empty_result(self, text: str, language: str) -> AnalysisResult:
        return AnalysisResult(
            text=text,
            language=language,
            score=0.0,
            is_disinformation=False,
            confidence=0.0,
            threshold=self._threshold,
        )

    def add_detector(self, detector: BaseDetector) -> None:
        """
        Додає власний детектор до пайплайну.

        Ensemble автоматично перебудовується.
        """
        self._detectors.append(detector)
        self._ensemble = EnsembleAnalyzer(
            detectors=self._detectors,
            threshold=self._threshold,
        )
        logger.info(f"Додано детектор: {detector.name!r}")

    @property
    def detector_names(self) -> List[str]:
        return [d.name for d in self._detectors]
