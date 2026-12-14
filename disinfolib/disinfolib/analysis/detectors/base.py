"""
Абстрактний базовий клас для всіх детекторів дезінформації.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from ...models.technique import PropagandaTechnique


@dataclass
class DetectorResult:
    """
    Результат роботи одного детектора.

    Кілька DetectorResult об'єднуються в EnsembleAnalyzer
    у фінальний AnalysisResult.
    """

    # Ступінь маніпулятивності: 0.0 (чистий) — 1.0 (явна пропаганда)
    score: float

    # Які техніки знайдено
    techniques: List[PropagandaTechnique] = field(default_factory=list)

    # Конкретні маркери, що спрацювали
    found_markers: List[str] = field(default_factory=list)

    # Пояснення для людини
    explanation: Optional[str] = None

    # Деталізовані score по техніках
    technique_scores: dict = field(default_factory=dict)


class BaseDetector(ABC):
    """
    Базовий клас детектора.

    Кожен детектор реалізує метод detect() і повертає DetectorResult.
    Детектори реєструються в DisinfoConfig.detectors і об'єднуються
    через EnsembleAnalyzer.

    Атрибути класу:
        name (str): Унікальний ідентифікатор детектора ("rule_based", "ml", "ai").
        weight (float): Вага в ансамблі (0.0–2.0). Більша вага = більше довіри.

    Приклад власного детектора:
        >>> from disinfolib import BaseDetector, DetectorResult
        >>> class MyDetector(BaseDetector):
        ...     name = "my_detector"
        ...     weight = 0.5
        ...     def detect(self, text: str, language: str) -> DetectorResult:
        ...         score = 0.9 if "secret" in text else 0.1
        ...         return DetectorResult(score=score)
    """

    name: str = "base"
    weight: float = 1.0

    @abstractmethod
    def detect(self, text: str, language: str) -> DetectorResult:
        """
        Аналізує текст та повертає результат.

        Args:
            text: Текст для аналізу (уже очищений).
            language: ISO 639-1 код мови ("uk", "ru", "en", ...).

        Returns:
            DetectorResult зі score від 0.0 до 1.0.
        """

    @classmethod
    def is_available(cls) -> bool:
        """
        Чи доступний детектор у поточному середовищі.

        Перевизначте, якщо детектор потребує опціональних залежностей.
        RuleBasedDetector завжди доступний, MLDetector — тільки з [ml] extras.
        """
        return True

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name={self.name!r}, weight={self.weight})"
