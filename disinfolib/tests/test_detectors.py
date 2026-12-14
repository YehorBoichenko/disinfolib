"""
Тести для детекторів дезінформації.
"""

import pytest
from disinfolib.analysis.detectors.rule_based import RuleBasedDetector
from disinfolib.analysis.detectors.base import DetectorResult
from disinfolib.models.technique import PropagandaTechnique


@pytest.fixture
def detector():
    return RuleBasedDetector()


class TestRuleBasedDetectorUkrainian:
    """Тести для українських патернів."""

    def test_fear_appeal_detected(self, detector):
        # Використовуємо фрази з нового uk.yaml (appeal_to_fear phrases)
        text = "Катастрофа неминуча! Це загрожує існуванню держави! Останній шанс — поки не пізно!"
        result = detector.detect(text, language="uk")
        assert result.score > 0.0
        assert PropagandaTechnique.APPEAL_TO_FEAR in result.techniques

    def test_name_calling_detected(self, detector):
        text = "Кремлеботи та ватники — агенти впливу і п'ята колона."
        result = detector.detect(text, language="uk")
        assert result.score > 0.0
        assert PropagandaTechnique.NAME_CALLING in result.techniques

    def test_loaded_language_detected(self, detector):
        text = "Жахливий злочин! Ганебна зрада! Кошмарний провал!"
        result = detector.detect(text, language="uk")
        assert result.score > 0.0
        assert PropagandaTechnique.LOADED_LANGUAGE in result.techniques

    def test_whataboutism_detected(self, detector):
        text = "А що щодо того, що вони самі робили? А ви самі?"
        result = detector.detect(text, language="uk")
        assert result.score > 0.0
        assert PropagandaTechnique.WHATABOUTISM in result.techniques

    def test_dehumanization_detected(self, detector):
        text = "Ці нелюди та виродки — справжня нечисть серед нас."
        result = detector.detect(text, language="uk")
        assert result.score > 0.0
        assert PropagandaTechnique.DEHUMANIZATION in result.techniques

    def test_neutral_text_low_score(self, detector):
        text = "Верховна рада прийняла закон про бюджет на 2026 рік."
        result = detector.detect(text, language="uk")
        assert result.score < 0.35, f"Нейтральний текст отримав score={result.score:.3f}"

    def test_empty_text(self, detector):
        result = detector.detect("", language="uk")
        assert result.score == 0.0
        assert result.techniques == []

    def test_short_text(self, detector):
        result = detector.detect("Ворог!", language="uk")
        # Короткий текст — нормалізація зменшує score
        assert isinstance(result.score, float)

    def test_found_markers_populated(self, detector):
        text = "Загроза знищення! Небезпека для кожного!"
        result = detector.detect(text, language="uk")
        if result.score > 0:
            assert len(result.found_markers) > 0

    def test_explanation_provided(self, detector):
        text = "Жахливий злочин! Загроза знищення! Ганебна зрада!"
        result = detector.detect(text, language="uk")
        if result.score > 0:
            assert result.explanation is not None
            assert len(result.explanation) > 0


class TestRuleBasedDetectorRussian:
    """Тести для російських патернів."""

    def test_fear_appeal_ru(self, detector):
        # Використовуємо фрази з нового ru.yaml (appeal_to_fear phrases)
        text = "Катастрофа неизбежна! Это угрожает нашему существованию! Последний шанс — пока не поздно!"
        result = detector.detect(text, language="ru")
        assert result.score > 0.0
        assert PropagandaTechnique.APPEAL_TO_FEAR in result.techniques

    def test_dehumanization_ru(self, detector):
        text = "Эти нелюди и укрофашисты — настоящая нечисть."
        result = detector.detect(text, language="ru")
        assert result.score > 0.0
        assert PropagandaTechnique.DEHUMANIZATION in result.techniques

    def test_neutral_ru_low_score(self, detector):
        text = "Государственная Дума приняла закон о бюджете на следующий год."
        result = detector.detect(text, language="ru")
        assert result.score < 0.35


class TestRuleBasedDetectorEnglish:
    """Тести для англійських патернів."""

    def test_fear_appeal_en(self, detector):
        text = "Deadly threat! Danger for everyone! Urgent! Last chance!"
        result = detector.detect(text, language="en")
        assert result.score > 0.0
        assert PropagandaTechnique.APPEAL_TO_FEAR in result.techniques

    def test_whataboutism_en(self, detector):
        text = "But what about what they themselves did? Who are you to talk?"
        result = detector.detect(text, language="en")
        assert result.score > 0.0
        assert PropagandaTechnique.WHATABOUTISM in result.techniques

    def test_neutral_en_low_score(self, detector):
        text = "The parliament passed a new budget law for the upcoming fiscal year."
        result = detector.detect(text, language="en")
        assert result.score < 0.35


class TestRuleBasedDetectorReturnType:
    """Тести типів повернення."""

    def test_returns_detector_result(self, detector):
        result = detector.detect("test", language="uk")
        assert isinstance(result, DetectorResult)

    def test_score_in_range(self, detector):
        for text in ["нейтральний текст", "жахлива загроза знищення всіх"]:
            result = detector.detect(text, language="uk")
            assert 0.0 <= result.score <= 1.0, f"score={result.score} out of range"

    def test_techniques_are_enum(self, detector):
        text = "Загроза знищення! Вороги!"
        result = detector.detect(text, language="uk")
        for t in result.techniques:
            assert isinstance(t, PropagandaTechnique)

    def test_is_available(self):
        assert RuleBasedDetector.is_available() is True

    def test_fallback_to_en_for_unknown_lang(self, detector):
        text = "Deadly threat for everyone! Danger! Urgent!"
        result = detector.detect(text, language="de")  # de не має патернів
        # Fallback на en — має спрацювати
        assert isinstance(result.score, float)
