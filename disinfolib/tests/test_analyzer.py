"""
Тести для TextAnalyzer — головного класу аналізу.
"""

import json
from pathlib import Path

import pytest

from disinfolib import TextAnalyzer, DisinfoConfig, PropagandaTechnique, AnalysisResult
from disinfolib.analysis.detectors.base import BaseDetector, DetectorResult


FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestTextAnalyzerSmoke:
    """Базові smoke тести."""

    def test_creates_with_defaults(self):
        analyzer = TextAnalyzer()
        assert analyzer is not None

    def test_analyze_returns_analysis_result(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Тестовий текст для аналізу.")
        assert isinstance(result, AnalysisResult)

    def test_result_has_required_fields(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Загроза знищення! Небезпека!")
        assert hasattr(result, "score")
        assert hasattr(result, "is_disinformation")
        assert hasattr(result, "techniques")
        assert hasattr(result, "language")
        assert hasattr(result, "detector_scores")

    def test_score_is_float_in_range(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Тест")
        assert isinstance(result.score, float)
        assert 0.0 <= result.score <= 1.0

    def test_is_disinformation_is_bool(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Тест")
        assert isinstance(result.is_disinformation, bool)


class TestTextAnalyzerDetection:
    """Тести точності детекції."""

    def test_propaganda_text_detected(self):
        analyzer = TextAnalyzer()
        text = (
            "ЖАХЛИВА ЗАГРОЗА! Вороги знищать усіх! Небезпека для кожного! "
            "Терміново розповсюджуйте! Тільки сліпий не бачить правди!"
        )
        result = analyzer.analyze(text, language="uk")
        assert result.score > 0.0, "Явна пропаганда має отримати score > 0"

    def test_neutral_text_not_flagged(self):
        analyzer = TextAnalyzer()
        text = "Верховна рада прийняла закон про державний бюджет на 2026 рік."
        result = analyzer.analyze(text, language="uk")
        assert result.score < 0.40, f"Нейтральний текст отримав score={result.score:.3f}"

    def test_appeal_to_fear_technique_detected(self):
        analyzer = TextAnalyzer()
        text = "Загроза знищення! Небезпека для кожного! Апокаліпсис наближається!"
        result = analyzer.analyze(text, language="uk")
        assert PropagandaTechnique.APPEAL_TO_FEAR in result.techniques

    def test_name_calling_technique_detected(self):
        analyzer = TextAnalyzer()
        text = "Ці кремлеботи та ватники — агенти впливу і п'ята колона."
        result = analyzer.analyze(text, language="uk")
        assert PropagandaTechnique.NAME_CALLING in result.techniques

    def test_dehumanization_detected(self):
        analyzer = TextAnalyzer()
        text = "Ці нелюди та виродки — справжня нечисть серед нас."
        result = analyzer.analyze(text, language="uk")
        assert PropagandaTechnique.DEHUMANIZATION in result.techniques


class TestTextAnalyzerLanguage:
    """Тести мовних можливостей."""

    def test_explicit_language_uk(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Загроза знищення!", language="uk")
        assert result.language == "uk"

    def test_explicit_language_en(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("Deadly threat for everyone!", language="en")
        assert result.language == "en"

    def test_auto_detect_language(self):
        analyzer = TextAnalyzer()
        # Довгий текст для кращої детекції
        text = "The parliament has approved the budget for the upcoming fiscal year with 245 votes in favor."
        result = analyzer.analyze(text)
        # Якщо langdetect встановлено — має визначити як "en"
        # Якщо ні — fallback на першу з підтримуваних
        assert result.language in ["en", "uk", "ru"]

    def test_russian_text(self):
        analyzer = TextAnalyzer()
        text = "Угроза уничтожения! Срочно! Опасность для всех!"
        result = analyzer.analyze(text, language="ru")
        assert result.score > 0.0


class TestTextAnalyzerConfig:
    """Тести конфігурації."""

    def test_custom_threshold(self):
        # Дуже низький threshold — навіть слабкі сигнали класифікуються
        analyzer = TextAnalyzer(threshold=0.01)
        text = "Загроза"
        result = analyzer.analyze(text, language="uk")
        assert result.threshold == 0.01

    def test_high_threshold(self):
        # Дуже високий threshold — нічого не проходить
        analyzer = TextAnalyzer(threshold=0.99)
        text = "Жахлива загроза знищення! Небезпека! Терор!"
        result = analyzer.analyze(text, language="uk")
        assert not result.is_disinformation

    def test_config_object(self):
        config = DisinfoConfig(threshold=0.50, detectors=["rule_based"])
        analyzer = TextAnalyzer(config=config)
        result = analyzer.analyze("Тест", language="uk")
        assert isinstance(result, AnalysisResult)

    def test_detector_names(self):
        analyzer = TextAnalyzer(detectors=["rule_based"])
        assert "rule_based" in analyzer.detector_names


class TestTextAnalyzerBatch:
    """Тести пакетного аналізу."""

    def test_analyze_batch_returns_list(self):
        analyzer = TextAnalyzer()
        texts = ["текст 1", "текст 2", "текст 3"]
        results = analyzer.analyze_batch(texts, language="uk")
        assert len(results) == len(texts)

    def test_analyze_batch_preserves_order(self):
        analyzer = TextAnalyzer()
        texts = [
            "Загроза знищення! Небезпека!",
            "Нейтральний текст про закон",
        ]
        results = analyzer.analyze_batch(texts, language="uk")
        # Перший текст — вищий score
        assert results[0].score >= results[1].score

    def test_empty_batch(self):
        analyzer = TextAnalyzer()
        results = analyzer.analyze_batch([], language="uk")
        assert results == []


class TestTextAnalyzerEdgeCases:
    """Граничні випадки."""

    def test_empty_string(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("")
        assert result.score == 0.0
        assert not result.is_disinformation

    def test_none_equivalent_short_text(self):
        analyzer = TextAnalyzer()
        result = analyzer.analyze("   ")
        assert result.score == 0.0

    def test_very_long_text(self):
        analyzer = TextAnalyzer()
        text = "Звичайний нейтральний текст. " * 500
        result = analyzer.analyze(text, language="uk")
        assert isinstance(result, AnalysisResult)


class TestCustomDetector:
    """Тести власного детектора."""

    def test_custom_detector_integrates(self):
        class AlwaysHighDetector(BaseDetector):
            name = "always_high"
            weight = 1.0

            def detect(self, text: str, language: str) -> DetectorResult:
                return DetectorResult(score=0.9)

        analyzer = TextAnalyzer(detectors=[AlwaysHighDetector()])
        result = analyzer.analyze("Будь-який текст")
        assert result.score >= 0.7  # Один детектор з 0.9

    def test_add_detector_after_init(self):
        class MarkerDetector(BaseDetector):
            name = "marker"
            weight = 0.5

            def detect(self, text: str, language: str) -> DetectorResult:
                score = 0.8 if "секрет" in text.lower() else 0.0
                return DetectorResult(score=score)

        analyzer = TextAnalyzer(detectors=["rule_based"])
        analyzer.add_detector(MarkerDetector())
        assert "marker" in analyzer.detector_names


class TestFixtures:
    """Тести на зразках з fixtures."""

    @pytest.fixture
    def sample_texts(self):
        path = FIXTURES_DIR / "sample_texts_uk.json"
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_all_fixture_texts(self, sample_texts):
        analyzer = TextAnalyzer(threshold=0.35)
        for sample in sample_texts:
            result = analyzer.analyze(sample["text"], language="uk")

            if sample.get("expected_disinformation"):
                assert result.score >= sample.get("expected_min_score", 0.0), (
                    f"[{sample['id']}] Очікувано score >= {sample.get('expected_min_score', 0.0)}, "
                    f"отримано {result.score:.3f}"
                )
            else:
                max_score = sample.get("expected_max_score", 0.40)
                assert result.score < max_score + 0.10, (
                    f"[{sample['id']}] Нейтральний текст має score={result.score:.3f}, "
                    f"очікувано < {max_score + 0.10:.2f}"
                )
