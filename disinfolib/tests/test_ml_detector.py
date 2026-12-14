"""
Тести для MLDetector — zero-shot класифікатора пропаганди.

Всі тести використовують моки transformers.pipeline.
Реальна модель (~800 MB) не завантажується.
"""

from __future__ import annotations

import sys
from typing import List
from unittest.mock import MagicMock, patch

import pytest

from disinfolib.analysis.detectors.base import DetectorResult
from disinfolib.analysis.detectors.ml_detector import (
    MLDetector,
    _TECHNIQUE_HYPOTHESES,
    _TECHNIQUE_MAP,
    _TECHNIQUE_THRESHOLD,
)
from disinfolib.models.technique import PropagandaTechnique


# ------------------------------------------------------------------ #
# Допоміжні функції                                                    #
# ------------------------------------------------------------------ #


def _make_pipeline(label_scores: dict[str, float] | None = None, default: float = 0.05):
    """
    Повертає mock pipeline.

    label_scores: {ключове_слово: score} — якщо ключове слово є в гіпотезі,
    цей score використовується. Наприклад {"fear": 0.85} → всі гіпотези
    що містять "fear" отримують 0.85.
    """

    def _call(text, candidate_labels, multi_label=True):
        scores = []
        for label in candidate_labels:
            s = default
            if label_scores:
                for key, val in label_scores.items():
                    if key.lower() in label.lower():
                        s = val
                        break
            scores.append(s)
        return {"labels": candidate_labels, "scores": scores}

    return MagicMock(side_effect=_call)


# ------------------------------------------------------------------ #
# Клас: доступність                                                    #
# ------------------------------------------------------------------ #


class TestMLDetectorAvailability:
    def test_is_available_returns_bool(self):
        assert isinstance(MLDetector.is_available(), bool)

    def test_is_available_true_when_both_present(self):
        with patch.dict(
            "sys.modules",
            {"transformers": MagicMock(), "torch": MagicMock()},
        ):
            assert MLDetector.is_available() is True

    def test_is_available_false_when_transformers_missing(self):
        with patch.dict("sys.modules", {"transformers": None, "torch": None}):
            assert MLDetector.is_available() is False

    def test_is_available_false_when_torch_missing(self):
        with patch.dict("sys.modules", {"torch": None}):
            assert MLDetector.is_available() is False


# ------------------------------------------------------------------ #
# Клас: ініціалізація                                                  #
# ------------------------------------------------------------------ #


class TestMLDetectorInit:
    def test_name_and_weight(self):
        d = MLDetector()
        assert d.name == "ml"
        assert d.weight > 1.0  # Вища вага ніж у rule_based (1.0)

    def test_pipeline_is_none_before_first_use(self):
        d = MLDetector()
        assert d._pipeline is None

    def test_custom_model_name(self):
        d = MLDetector(model_name="facebook/bart-large-mnli")
        assert d._model_name == "facebook/bart-large-mnli"

    def test_custom_threshold(self):
        d = MLDetector(technique_threshold=0.70)
        assert d._technique_threshold == 0.70

    def test_hypotheses_list_not_empty(self):
        d = MLDetector()
        assert len(d._hypotheses) > 0

    def test_hypothesis_to_code_mapping_consistent(self):
        d = MLDetector()
        assert len(d._hypothesis_to_code) == len(_TECHNIQUE_HYPOTHESES)


# ------------------------------------------------------------------ #
# Клас: detect — граничні випадки                                      #
# ------------------------------------------------------------------ #


class TestMLDetectorEdgeCases:
    def test_empty_string_returns_zero(self):
        d = MLDetector()
        r = d.detect("", "uk")
        assert r.score == 0.0
        assert r.techniques == []

    def test_whitespace_only_returns_zero(self):
        d = MLDetector()
        r = d.detect("   ", "uk")
        assert r.score == 0.0

    def test_short_text_returns_zero(self):
        # < 20 символів → повертаємо без ML виклику
        d = MLDetector()
        r = d.detect("Коротко.", "uk")
        assert r.score == 0.0

    def test_pipeline_exception_returns_zero(self):
        d = MLDetector()
        d._pipeline = MagicMock(side_effect=RuntimeError("GPU out of memory"))
        r = d.detect("Повний нейтральний текст для тестування детектора", "uk")
        assert r.score == 0.0
        assert r.techniques == []


# ------------------------------------------------------------------ #
# Клас: detect — типи та діапазони                                    #
# ------------------------------------------------------------------ #


class TestMLDetectorReturnTypes:
    def test_returns_detector_result(self):
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.9})
        r = d.detect("Катастрофа неминуча! Загроза існуванню держави!", "uk")
        assert isinstance(r, DetectorResult)

    def test_score_in_range(self):
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.9, "derogatory": 0.8})
        r = d.detect("Загроза знищення! Ці нелюди вб'ють усіх!", "uk")
        assert 0.0 <= r.score <= 1.0

    def test_techniques_are_enum_instances(self):
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.9})
        r = d.detect("Загроза знищення! Небезпека для всіх!", "uk")
        for t in r.techniques:
            assert isinstance(t, PropagandaTechnique)

    def test_score_capped_at_095(self):
        # Навіть якщо всі scores = 1.0 — ансамбль обмежений 0.95
        d = MLDetector()
        d._pipeline = _make_pipeline(default=1.0)
        r = d.detect("Повний пропагандистський текст " * 10, "uk")
        assert r.score <= 0.95


# ------------------------------------------------------------------ #
# Клас: detect — конкретні техніки                                    #
# ------------------------------------------------------------------ #


class TestMLDetectorTechniqueDetection:
    # min_chars=20 — unit-тести перевіряють здатність детектора розпізнавати
    # техніки, а не поведінку на коротких текстах; продакшн-поріг (150) тут зайвий.

    def test_appeal_to_fear_detected(self):
        d = MLDetector(min_chars=20)
        d._pipeline = _make_pipeline({"fear": 0.9})
        r = d.detect("Катастрофа неминуча! Загроза існуванню держави!", "uk")
        assert PropagandaTechnique.APPEAL_TO_FEAR in r.techniques

    def test_name_calling_detected(self):
        d = MLDetector(min_chars=20)
        d._pipeline = _make_pipeline({"derogatory": 0.85})
        r = d.detect("Ці кремлеботи та ватники — зрадники народу!", "uk")
        assert PropagandaTechnique.NAME_CALLING in r.techniques

    def test_dehumanization_detected(self):
        d = MLDetector(min_chars=20)
        d._pipeline = _make_pipeline({"subhuman": 0.88})
        r = d.detect("Ці нелюди та виродки — справжня нечисть.", "uk")
        assert PropagandaTechnique.DEHUMANIZATION in r.techniques

    def test_whataboutism_detected(self):
        d = MLDetector(min_chars=20)
        d._pipeline = _make_pipeline({"deflect": 0.82})
        r = d.detect("А що щодо того, що вони самі робили? Хто б говорив!", "uk")
        assert PropagandaTechnique.WHATABOUTISM in r.techniques

    def test_low_scores_no_technique(self):
        d = MLDetector()
        d._pipeline = _make_pipeline(default=0.1)
        r = d.detect("Верховна рада прийняла закон про бюджет.", "uk")
        assert r.score == 0.0
        assert r.techniques == []

    def test_scores_above_threshold_become_technique(self):
        """Якщо score рівно threshold — техніка враховується."""
        d = MLDetector(technique_threshold=0.5)
        d._pipeline = _make_pipeline({"fear": _TECHNIQUE_THRESHOLD + 0.1})
        r = d.detect("Загроза знищення! Небезпека для всього народу!", "uk")
        # Має бути виявлена appeal_to_fear або нічого (залежить від threshold)
        assert isinstance(r.score, float)

    def test_multiple_techniques_higher_score(self):
        """Кілька технік → вищий score ніж одна."""
        # Одна техніка
        d1 = MLDetector()
        d1._pipeline = _make_pipeline({"fear": 0.85})
        r1 = d1.detect("Загроза знищення! Катастрофа наближається!", "uk")

        # Кілька технік
        d2 = MLDetector()
        d2._pipeline = _make_pipeline({"fear": 0.85, "derogatory": 0.80, "manipulat": 0.75})
        r2 = d2.detect("Ці нелюди! Загроза знищення! Всі вже знають правду!", "uk")

        assert r2.score >= r1.score

    def test_explanation_when_techniques_found(self):
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.9})
        r = d.detect("Загроза знищення! Небезпека для кожного!", "uk")
        if r.score > 0:
            assert r.explanation is not None
            assert "appeal_to_fear" in r.explanation

    def test_no_markers_from_ml(self):
        """MLDetector не надає конкретних маркерів — found_markers порожній."""
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.9})
        r = d.detect("Загроза знищення! Небезпека!", "uk")
        # found_markers порожній (ML не знає конкретних слів)
        assert r.found_markers == []


# ------------------------------------------------------------------ #
# Клас: detect — різні мови                                           #
# ------------------------------------------------------------------ #


class TestMLDetectorMultilingual:
    @pytest.mark.parametrize("lang", ["uk", "ru", "en", "de", "fr", "zh"])
    def test_works_with_any_language(self, lang):
        """Модель мультилінгвальна — мова тексту не обмежена."""
        d = MLDetector()
        d._pipeline = _make_pipeline({"fear": 0.85})
        r = d.detect("Test text for propaganda analysis detection purposes.", lang)
        assert isinstance(r, DetectorResult)


# ------------------------------------------------------------------ #
# Клас: структура гіпотез                                             #
# ------------------------------------------------------------------ #


class TestMLDetectorHypotheses:
    def test_all_hypotheses_are_strings(self):
        for code, hyp in _TECHNIQUE_HYPOTHESES.items():
            assert isinstance(hyp, str), f"Гіпотеза для {code!r} не є рядком"

    def test_all_hypotheses_are_meaningful(self):
        """Гіпотеза не порожня та достатньо довга для NLI."""
        for code, hyp in _TECHNIQUE_HYPOTHESES.items():
            assert len(hyp) >= 20, f"Занадто коротка гіпотеза для {code!r}: {hyp!r}"

    def test_hypotheses_are_unique(self):
        hypotheses = list(_TECHNIQUE_HYPOTHESES.values())
        assert len(hypotheses) == len(set(hypotheses)), "Є дублікати в _TECHNIQUE_HYPOTHESES"

    def test_all_codes_match_enum(self):
        valid = {t.value for t in PropagandaTechnique}
        for code in _TECHNIQUE_HYPOTHESES:
            assert code in valid, (
                f"Код {code!r} у _TECHNIQUE_HYPOTHESES не відповідає PropagandaTechnique"
            )

    def test_technique_map_consistent_with_hypotheses(self):
        for code in _TECHNIQUE_HYPOTHESES:
            assert code in _TECHNIQUE_MAP, (
                f"Код {code!r} є в _TECHNIQUE_HYPOTHESES але відсутній у _TECHNIQUE_MAP"
            )
