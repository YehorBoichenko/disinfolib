"""
Ensemble-аналізатор: об'єднує результати кількох детекторів.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .detectors.base import BaseDetector, DetectorResult
from ..models.result import AnalysisResult
from ..models.technique import PropagandaTechnique
from ..utils.logger import get_logger

logger = get_logger(__name__)


class EnsembleAnalyzer:
    """
    Об'єднує результати детекторів у фінальний AnalysisResult.

    Алгоритм:
    1. Запускає кожен детектор з його вагою.
    2. Рахує зважене середнє score.
    3. Якщо всі детектори погоджуються (consensus bonus) — +8%.
    4. Об'єднує техніки з усіх детекторів.
    5. Порівнює з threshold для прийняття рішення.

    Args:
        detectors: Список ініціалізованих детекторів.
        threshold: Поріг для класифікації як дезінформація (0.0–1.0).
    """

    def __init__(
        self,
        detectors: List[BaseDetector],
        threshold: float = 0.35,
    ):
        if not detectors:
            raise ValueError("Потрібен хоча б один детектор.")
        self._detectors = detectors
        self._threshold = threshold

    def analyze(self, text: str, language: str) -> AnalysisResult:
        """
        Запускає всі детектори та повертає об'єднаний результат.

        Args:
            text: Очищений текст для аналізу.
            language: ISO 639-1 код мови.

        Returns:
            AnalysisResult з фінальним score та рішенням.
        """
        detector_results: Dict[str, DetectorResult] = {}

        for detector in self._detectors:
            try:
                result = detector.detect(text, language)
                detector_results[detector.name] = result
                logger.debug(
                    f"Детектор {detector.name!r}: score={result.score:.3f}, "
                    f"техніки={[t.value for t in result.techniques]}"
                )
            except Exception as e:
                logger.warning(f"Детектор {detector.name!r} повернув помилку: {e}")

        if not detector_results:
            return self._empty_result(text, language)

        # Зважена середня тільки по активних детекторах (score > 0).
        # Детектор що повернув 0.0 — абстентувався ("не знайшов свідчень"),
        # він не є голосом "проти" і не знижує загальний score.
        active = {
            d.name: detector_results[d.name]
            for d in self._detectors
            if d.name in detector_results and detector_results[d.name].score > 0.0
        }
        if active:
            active_weight = sum(d.weight for d in self._detectors if d.name in active)
            weighted_sum = sum(
                active[d.name].score * d.weight
                for d in self._detectors
                if d.name in active
            )
            ensemble_score = weighted_sum / active_weight
        else:
            ensemble_score = 0.0

        # Consensus bonus: якщо всі активні детектори вище threshold
        if len(active) >= 2:
            above_threshold = sum(
                1 for r in active.values() if r.score >= self._threshold
            )
            if above_threshold == len(active):
                consensus_bonus = 0.08
                logger.debug(f"Consensus bonus +{consensus_bonus:.2f} (всі активні детектори > threshold)")
                ensemble_score = min(1.0, ensemble_score + consensus_bonus)

        ensemble_score = round(ensemble_score, 4)
        is_disinformation = ensemble_score >= self._threshold

        # Довіра: ступінь відповідності детекторів
        confidence = self._compute_confidence(detector_results, ensemble_score)

        # Об'єднання технік (union, без дублів)
        all_techniques: List[PropagandaTechnique] = []
        seen_techniques: set = set()
        for result in detector_results.values():
            for tech in result.techniques:
                if tech not in seen_techniques:
                    seen_techniques.add(tech)
                    all_techniques.append(tech)

        # Сортуємо техніки за частотою
        tech_freq: Dict[PropagandaTechnique, int] = {}
        for result in detector_results.values():
            for tech in result.techniques:
                tech_freq[tech] = tech_freq.get(tech, 0) + 1
        all_techniques.sort(key=lambda t: tech_freq.get(t, 0), reverse=True)

        # Об'єднання маркерів
        all_markers: List[str] = []
        seen_markers: set = set()
        for result in detector_results.values():
            for m in result.found_markers:
                if m not in seen_markers:
                    seen_markers.add(m)
                    all_markers.append(m)

        # Пояснення
        explanation = self._build_explanation(detector_results)

        return AnalysisResult(
            text=text,
            language=language,
            score=ensemble_score,
            is_disinformation=is_disinformation,
            confidence=confidence,
            threshold=self._threshold,
            techniques=all_techniques,
            detector_scores={k: round(v.score, 4) for k, v in detector_results.items()},
            found_markers=all_markers[:15],
            explanation=explanation,
            keywords=all_markers[:10],
        )

    def _compute_confidence(
        self,
        detector_results: Dict[str, DetectorResult],
        ensemble_score: float,
    ) -> float:
        """
        Впевненість = узгодженість АКТИВНИХ детекторів (score > 0).

        Детектори що повернули 0.0 (абстентувалися) не враховуються —
        їх відсутність не є незгодою, вони просто нічого не знайшли.
        """
        active_scores = [r.score for r in detector_results.values() if r.score > 0.0]

        if len(active_scores) == 0:
            return 0.0  # Нічого не знайшов жоден детектор

        if len(active_scores) == 1:
            # Один детектор активний — впевненість помірна
            return round(min(0.65, active_scores[0]), 4)

        avg = sum(active_scores) / len(active_scores)
        variance = sum((s - avg) ** 2 for s in active_scores) / len(active_scores)
        confidence = max(0.0, 1.0 - variance * 4)
        return round(min(1.0, confidence), 4)

    def _build_explanation(
        self, detector_results: Dict[str, DetectorResult]
    ) -> Optional[str]:
        """Формує зведене пояснення з усіх детекторів."""
        parts = []
        for det_name, result in detector_results.items():
            if result.explanation:
                parts.append(f"[{det_name}] {result.explanation}")
        return "\n\n".join(parts) if parts else None

    def _empty_result(self, text: str, language: str) -> AnalysisResult:
        return AnalysisResult(
            text=text,
            language=language,
            score=0.0,
            is_disinformation=False,
            confidence=0.0,
            threshold=self._threshold,
        )
