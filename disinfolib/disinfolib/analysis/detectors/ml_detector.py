"""
ML-детектор пропаганди на основі zero-shot classification.

Використовує mDeBERTa-v3-base-mnli-xnli для багатомовної класифікації
без донавчання та без прив'язки до конкретної мови тексту.

Потребує: pip install disinfolib[ml]
  (transformers>=4.37, torch>=2.1)

Технічна схема:
  1. Для тексту запускає zero-shot NLI pipeline з гіпотезами технік.
  2. Відбирає техніки з entailment score > threshold.
  3. Рахує ensemble score з diminishing returns.

Переваги над rule_based:
  - Розуміє перефразування та контекст.
  - Не залежить від конкретних слів зі словника.
  - Мультилінгвальна: той самий код для UK/RU/EN/DE/...

Обмеження:
  - ~800 MB RAM для завантаження моделі.
  - ~200 мс/текст на CPU.
  - Не вказує КОНКРЕТНІ маркери у тексті (тільки знайдені техніки).
"""

from __future__ import annotations

import os
# Відключаємо TensorFlow до будь-якого імпорту transformers —
# інакше конфлікт версій protobuf в середовищах де встановлений TF.
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
os.environ.setdefault("USE_TF", "0")

from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from .base import BaseDetector, DetectorResult
from ...models.technique import PropagandaTechnique
from ...utils.logger import get_logger

logger = get_logger(__name__)

# ------------------------------------------------------------------ #
# Конфігурація                                                         #
# ------------------------------------------------------------------ #

_DEFAULT_MODEL = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"

# Підвищений поріг — зменшує false positives на war/conflict тематиці
_TECHNIQUE_THRESHOLD = 0.68

# Гіпотези для zero-shot NLI.
# Ключ: код техніки (має збігатись з PropagandaTechnique.value)
# Значення: hypothesis template (EN — модель навчена переважно на EN NLI)
#
# ВАЖЛИВО: гіпотеза описує МАНІПУЛЯТИВНУ ТЕХНІКУ, а не тему або зміст.
# Правильно: "text MANIPULATES through fear" (техніка)
# Неправильно: "text discusses fear or danger" (тема)
_TECHNIQUE_HYPOTHESES: Dict[str, str] = {
    "appeal_to_fear": (
        "This text deliberately MANIPULATES the reader through exaggerated fear and panic "
        "to bypass rational thinking, rather than reporting actual dangers factually"
    ),
    "name_calling": (
        "This text ATTACKS individuals or groups using derogatory labels and insults "
        "as a substitute for reasoned argument, not as descriptive reporting"
    ),
    "loaded_language": (
        "This text MANIPULATES emotions through systematically charged vocabulary "
        "designed to provoke strong reactions and bypass critical thinking"
    ),
    "whataboutism": (
        "This text AVOIDS addressing criticism by redirecting attention to opponents' "
        "faults instead of responding to the original point on its merits"
    ),
    "dehumanization": (
        "This text DEHUMANIZES people by portraying them as subhuman, animals, parasites, "
        "or monsters — stripping them of human qualities to justify hostility"
    ),
    "bandwagon": (
        "This text PRESSURES the reader into agreement by claiming universal consensus "
        "or shaming dissenters as foolish, instead of presenting evidence"
    ),
    "black_white": (
        "This text FORCES a false choice between only two extreme positions, "
        "deliberately ignoring any middle ground, nuance, or compromise"
    ),
    "exaggeration": (
        "This text DISTORTS reality by grossly overstating or understating events "
        "far beyond any reasonable interpretation of the facts"
    ),
    "manipulative_pattern": (
        "This text uses PSEUDO-LOGIC, conspiracy framing, or rhetorical tricks "
        "to manipulate the reader into false conclusions"
    ),
    "glittering_generalities": (
        "This text SUBSTITUTES vague emotionally positive abstractions for concrete "
        "argument, using empty idealistic phrases to win approval without substance"
    ),
    "absolute_judgment": (
        "This text makes SWEEPING generalizations that attribute fixed inherent "
        "negative traits to an entire nation, ethnicity, or group without exception"
    ),
    "false_causality": (
        "This text FABRICATES a cause-and-effect relationship between events "
        "that are unrelated or whose connection is deliberately misrepresented"
    ),
    "silencing_dissent": (
        "This text DISCREDITS critics by labeling them as traitors, foreign agents, "
        "or enemies instead of engaging with their arguments"
    ),
    "cult_of_personality": (
        "This text GLORIFIES a leader as an irreplaceable savior or messiah "
        "whose personal qualities alone determine the fate of the nation"
    ),
}

# Коди технік що відповідають PropagandaTechnique enum
_VALID_CODES = {t.value for t in PropagandaTechnique}
_TECHNIQUE_MAP: Dict[str, PropagandaTechnique] = {
    code: PropagandaTechnique(code)
    for code in _TECHNIQUE_HYPOTHESES
    if code in _VALID_CODES
}


def _pick_device() -> int:
    """GPU (0), якщо torch зібрано з CUDA і відеокарта доступна, інакше CPU (-1)."""
    try:
        import torch  # noqa: PLC0415
        return 0 if torch.cuda.is_available() else -1
    except ImportError:
        return -1


@lru_cache(maxsize=2)
def _load_pipeline(model_name: str):
    """
    Завантажує zero-shot classification pipeline.

    Кешується — модель завантажується лише один раз на процес.
    """
    from transformers import pipeline  # noqa: PLC0415

    logger.info(f"Завантаження ML моделі '{model_name}'...")
    pipe = pipeline(
        "zero-shot-classification",
        model=model_name,
        multi_label=True,
        device=_pick_device(),  # 0 = GPU (якщо CUDA-збірка torch), -1 = CPU
        # Усі гіпотези тексту (по одній NLI-парі на техніку) — одним пакетом:
        # по одній (batch_size=1) CPU завантажується гірше, результат той самий.
        batch_size=len(_TECHNIQUE_HYPOTHESES),
    )
    logger.info(f"ML модель '{model_name}' завантажена")
    return pipe


class MLDetector(BaseDetector):
    """
    Zero-shot ML-детектор пропаганди.

    Використовує mDeBERTa-v3-base-mnli-xnli (або інша NLI модель) для
    визначення технік маніпуляції без навчання та без мовних словників.

    Args:
        model_name: HuggingFace model ID. Можна замінити на будь-яку NLI модель.
        technique_threshold: Мінімальний entailment score (0.0–1.0).
        max_chars: Максимальна довжина тексту для токенізатора.
    """

    name = "ml"
    weight = 1.0  # Знижено з 1.3 — підвищений threshold компенсує точністю

    def __init__(
        self,
        model_name: str = _DEFAULT_MODEL,
        technique_threshold: float = _TECHNIQUE_THRESHOLD,
        max_chars: int = 2000,
        min_chars: int = 150,
    ):
        self._model_name = model_name
        self._technique_threshold = technique_threshold
        self._max_chars = max_chars
        self._min_chars = min_chars
        self._pipeline = None  # Ліниво ініціалізується при першому виклику

        # Список гіпотез у фіксованому порядку
        self._hypotheses: List[str] = list(_TECHNIQUE_HYPOTHESES.values())
        self._hypothesis_to_code: Dict[str, str] = {
            v: k for k, v in _TECHNIQUE_HYPOTHESES.items()
        }

    # ------------------------------------------------------------------ #
    # BaseDetector interface                                               #
    # ------------------------------------------------------------------ #

    def detect(self, text: str, language: str = "uk") -> DetectorResult:
        """
        Класифікує текст за техніками пропаганди через zero-shot NLI.

        Args:
            text: Очищений текст (без HTML, нормалізований unicode).
            language: ISO 639-1 код мови (модель мультилінгвальна, для логування).

        Returns:
            DetectorResult з score, techniques, explanation.
        """
        if not text or len(text.strip()) < self._min_chars:
            return DetectorResult(score=0.0)

        try:
            self._ensure_pipeline()
            return self._classify(text)
        except Exception as e:
            logger.error(f"MLDetector: помилка класифікації: {e}", exc_info=True)
            return DetectorResult(score=0.0)

    @classmethod
    def is_available(cls) -> bool:
        """Повертає True якщо transformers та torch встановлено."""
        try:
            import transformers  # noqa: F401
            import torch  # noqa: F401
            return True
        except ImportError:
            return False

    # ------------------------------------------------------------------ #
    # Внутрішня логіка                                                     #
    # ------------------------------------------------------------------ #

    def _ensure_pipeline(self) -> None:
        """Ліниво ініціалізує pipeline при першому виклику."""
        if self._pipeline is None:
            self._pipeline = _load_pipeline(self._model_name)

    def _classify(self, text: str) -> DetectorResult:
        """Виконує zero-shot класифікацію та обробляє результат."""
        text_for_model = text[: self._max_chars]

        output = self._pipeline(
            text_for_model,
            candidate_labels=self._hypotheses,
            multi_label=True,
        )

        # {hypothesis: entailment_score}
        hypothesis_scores: Dict[str, float] = dict(
            zip(output["labels"], output["scores"])
        )

        # Відбираємо техніки вище threshold
        detected: List[Tuple[PropagandaTechnique, float]] = []
        explanation_parts: List[str] = []

        for hypothesis, score in hypothesis_scores.items():
            if score < self._technique_threshold:
                continue
            code = self._hypothesis_to_code.get(hypothesis)
            if not code:
                continue
            technique = _TECHNIQUE_MAP.get(code)
            if technique:
                detected.append((technique, score))
                explanation_parts.append(f"{code} ({score:.2f})")

        if not detected:
            return DetectorResult(score=0.0)

        # Сортуємо за score (вищий перший)
        detected.sort(key=lambda x: x[1], reverse=True)

        # Ensemble score з diminishing returns
        scores_only = [s for _, s in detected]
        ensemble = scores_only[0]
        for i, s in enumerate(scores_only[1:], 1):
            ensemble += s * (0.6 ** i)
        ensemble = round(min(0.95, ensemble), 4)

        techniques = [t for t, _ in detected]
        technique_scores = {t.value: round(s, 4) for t, s in detected}

        explanation = (
            "ML виявлено: " + ", ".join(explanation_parts)
            if explanation_parts
            else None
        )

        logger.debug(
            f"MLDetector: score={ensemble}, "
            f"техніки={[t.value for t in techniques]}"
        )

        return DetectorResult(
            score=ensemble,
            techniques=techniques,
            found_markers=[],  # NLI не надає конкретних маркерів
            explanation=explanation,
            technique_scores=technique_scores,
        )
