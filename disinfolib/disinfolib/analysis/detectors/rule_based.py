"""
Rule-based детектор пропаганди.

Базується на YAML словниках маркерів:
- analysis/patterns/uk.yaml
- analysis/patterns/ru.yaml
- analysis/patterns/en.yaml

Не потребує жодних зовнішніх ML залежностей.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from .base import BaseDetector, DetectorResult
from ..patterns.loader import PatternLoader
from ...models.technique import PropagandaTechnique, get_technique_from_code
from ...utils.logger import get_logger

logger = get_logger(__name__)


class RuleBasedDetector(BaseDetector):
    """
    Детектор на основі словникових патернів.

    Завантажує YAML файли з маркерами для кожної мови та шукає
    відповідності у тексті. Алгоритм зважує знахідки та повертає
    score від 0.0 до 1.0.

    Переваги:
    - Детерміністичний результат
    - Без залежностей від ML
    - Пояснює КОНКРЕТНІ знайдені маркери
    - Підтримка будь-якої мови через YAML

    Обмеження:
    - Не розуміє контексту
    - Чутливий до нових формулювань, яких немає у словнику

    Args:
        patterns_dir: Шлях до директорії з YAML. Якщо None — вбудовані.
    """

    name = "rule_based"
    weight = 1.0

    def __init__(self, patterns_dir: Optional[Path] = None):
        self._loader = PatternLoader(patterns_dir)

    def detect(self, text: str, language: str) -> DetectorResult:
        """
        Аналізує текст за патернами заданої мови.

        Якщо патернів для мови немає — пробує "en" як fallback,
        потім повертає порожній результат.
        """
        lang_patterns = self._loader.get(language)

        # Якщо мова не підтримується — fallback на en
        if not lang_patterns.techniques and language != "en":
            logger.debug(f"Немає патернів для '{language}', fallback на 'en'")
            lang_patterns = self._loader.get("en")

        if not lang_patterns.techniques:
            return DetectorResult(score=0.0)

        # Аналіз тексту
        raw_results: Dict[str, tuple] = lang_patterns.analyze(text)

        if not raw_results:
            return DetectorResult(score=0.0)

        # Збираємо техніки та маркери
        techniques: List[PropagandaTechnique] = []
        found_markers: List[str] = []
        technique_scores: Dict[str, float] = {}
        explanation_parts: List[str] = []

        for tech_name, (score, markers) in raw_results.items():
            if score > 0.0:
                technique_scores[tech_name] = round(score, 4)
                techniques.append(get_technique_from_code(tech_name))
                found_markers.extend(markers)

                # Знаходимо мітку техніки для пояснення
                tech_info = lang_patterns.techniques.get(tech_name)
                label = tech_info.label if tech_info else tech_name
                if markers:
                    explanation_parts.append(
                        f"{label}: {', '.join(markers[:3])}"
                    )
                else:
                    explanation_parts.append(label)

        # Ensemble score з diminishing returns
        scores_sorted = sorted(technique_scores.values(), reverse=True)
        if not scores_sorted:
            ensemble = 0.0
        else:
            ensemble = scores_sorted[0]
            for i, s in enumerate(scores_sorted[1:], 1):
                ensemble += s * (0.7 ** i)
            ensemble = min(0.95, ensemble)

        explanation = "Знайдено:\n- " + "\n- ".join(explanation_parts) if explanation_parts else None

        # Дедуплікація технік
        seen = set()
        unique_techniques = []
        for t in techniques:
            if t not in seen:
                seen.add(t)
                unique_techniques.append(t)

        return DetectorResult(
            score=round(ensemble, 4),
            techniques=unique_techniques,
            found_markers=list(dict.fromkeys(found_markers))[:15],
            explanation=explanation,
            technique_scores=technique_scores,
        )

    @classmethod
    def is_available(cls) -> bool:
        return True  # Немає зовнішніх залежностей
