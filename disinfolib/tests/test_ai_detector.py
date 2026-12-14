"""
Тести для AIDetector — LLM-based детектора пропаганди.

Всі тести використовують моки httpx.Client.
Реальні API запити не надсилаються.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, Mock, patch

import pytest

from disinfolib.analysis.detectors.ai_detector import AIDetector, _SYSTEM_PROMPT
from disinfolib.analysis.detectors.base import DetectorResult
from disinfolib.models.technique import PropagandaTechnique


# ------------------------------------------------------------------ #
# Тестові дані                                                         #
# ------------------------------------------------------------------ #

_PROPAGANDA_RESPONSE = json.dumps({
    "score": 0.75,
    "techniques": ["appeal_to_fear", "name_calling"],
    "markers": ["загроза знищення", "вороги знищать"],
    "explanation": "Текст використовує апеляцію до страху та навішування ярликів.",
})

_NEUTRAL_RESPONSE = json.dumps({
    "score": 0.05,
    "techniques": [],
    "markers": [],
    "explanation": "",
})

_MULTI_TECHNIQUE_RESPONSE = json.dumps({
    "score": 0.88,
    "techniques": ["appeal_to_fear", "dehumanization", "bandwagon"],
    "markers": ["нелюди", "загроза знищення", "всі вже знають"],
    "explanation": "Виявлено апеляцію до страху, дегуманізацію та апеляцію до більшості.",
})


def _gemini_response(content: str) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": content}]}}]}


def _openai_response(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


def _make_httpx_mock(response_data: dict) -> Mock:
    """Повертає mock httpx.Client що повертає задані дані."""
    mock_resp = Mock()
    mock_resp.json.return_value = response_data
    mock_resp.raise_for_status = Mock()

    mock_client = Mock()
    mock_client.__enter__ = Mock(return_value=mock_client)
    mock_client.__exit__ = Mock(return_value=False)
    mock_client.post = Mock(return_value=mock_resp)

    return mock_client


# ------------------------------------------------------------------ #
# Ініціалізація                                                        #
# ------------------------------------------------------------------ #


class TestAIDetectorInit:
    def test_name_and_weight(self):
        d = AIDetector(api_key="key")
        assert d.name == "ai"
        assert d.weight == 1.5

    def test_default_provider_gemini(self):
        d = AIDetector(api_key="key")
        assert d._provider == "gemini"

    def test_custom_provider_openrouter(self):
        d = AIDetector(provider="openrouter", api_key="key")
        assert d._provider == "openrouter"

    def test_custom_model(self):
        d = AIDetector(api_key="key", model="gemini-pro")
        assert d._model == "gemini-pro"

    def test_empty_api_key_no_exception(self):
        """Відсутній api_key не кидає виняток при ініціалізації."""
        d = AIDetector(provider="gemini", api_key="")
        assert d._api_key == ""

    def test_provider_lowercase_normalized(self):
        d = AIDetector(provider="GEMINI", api_key="key")
        assert d._provider == "gemini"


# ------------------------------------------------------------------ #
# Доступність                                                          #
# ------------------------------------------------------------------ #


class TestAIDetectorAvailability:
    def test_is_available_returns_bool(self):
        assert isinstance(AIDetector.is_available(), bool)

    def test_is_available_true_when_httpx_present(self):
        with patch.dict("sys.modules", {"httpx": MagicMock()}):
            assert AIDetector.is_available() is True

    def test_is_available_false_when_httpx_missing(self):
        with patch.dict("sys.modules", {"httpx": None}):
            assert AIDetector.is_available() is False


# ------------------------------------------------------------------ #
# Граничні випадки                                                     #
# ------------------------------------------------------------------ #


class TestAIDetectorEdgeCases:
    def test_empty_text_returns_zero(self):
        d = AIDetector(api_key="key")
        r = d.detect("", "uk")
        assert r.score == 0.0

    def test_short_text_returns_zero(self):
        d = AIDetector(api_key="key")
        r = d.detect("Коротко.", "uk")
        assert r.score == 0.0

    def test_no_api_key_returns_zero(self):
        d = AIDetector(api_key="")
        r = d.detect("Довгий текст для аналізу пропаганди у новинах", "uk")
        assert r.score == 0.0

    def test_api_exception_returns_zero(self):
        d = AIDetector(api_key="key")
        mock_client = Mock()
        mock_client.__enter__ = Mock(return_value=mock_client)
        mock_client.__exit__ = Mock(return_value=False)
        mock_client.post = Mock(side_effect=Exception("Connection refused"))

        with patch("httpx.Client", return_value=mock_client):
            r = d.detect("Довгий тестовий текст для аналізу пропаганди", "uk")

        assert r.score == 0.0
        assert r.techniques == []

    def test_unknown_provider_raises(self):
        d = AIDetector(provider="unknown_ai", api_key="key")
        with pytest.raises(ValueError, match="Непідтримуваний провайдер"):
            d._call_api("Тестовий текст для аналізу пропаганди у новинах")


# ------------------------------------------------------------------ #
# Gemini провайдер                                                     #
# ------------------------------------------------------------------ #


class TestAIDetectorGemini:
    @pytest.fixture
    def detector(self):
        return AIDetector(provider="gemini", api_key="test-gemini-key")

    def test_propaganda_score_and_techniques(self, detector):
        client = _make_httpx_mock(_gemini_response(_PROPAGANDA_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Загроза знищення! Вороги знищать усіх!", "uk")
        assert r.score == 0.75
        assert PropagandaTechnique.APPEAL_TO_FEAR in r.techniques
        assert PropagandaTechnique.NAME_CALLING in r.techniques

    def test_neutral_text_low_score(self, detector):
        client = _make_httpx_mock(_gemini_response(_NEUTRAL_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Верховна рада прийняла закон про бюджет на 2026 рік.", "uk")
        assert r.score < 0.35

    def test_explanation_provided(self, detector):
        client = _make_httpx_mock(_gemini_response(_PROPAGANDA_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Загроза знищення! Вороги!", "uk")
        assert r.explanation is not None
        assert len(r.explanation) > 0

    def test_markers_provided(self, detector):
        client = _make_httpx_mock(_gemini_response(_PROPAGANDA_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Загроза знищення! Вороги!", "uk")
        assert len(r.found_markers) > 0
        assert "загроза знищення" in r.found_markers

    def test_returns_detector_result_type(self, detector):
        client = _make_httpx_mock(_gemini_response(_NEUTRAL_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Верховна рада прийняла закон про бюджет.", "uk")
        assert isinstance(r, DetectorResult)

    def test_post_called_with_api_key_param(self, detector):
        client = _make_httpx_mock(_gemini_response(_NEUTRAL_RESPONSE))
        with patch("httpx.Client", return_value=client):
            detector.detect("Верховна рада прийняла закон про бюджет на 2026.", "uk")
        call_kwargs = client.post.call_args
        assert "key" in call_kwargs.kwargs.get("params", {})
        assert call_kwargs.kwargs["params"]["key"] == "test-gemini-key"

    def test_multiple_techniques_response(self, detector):
        client = _make_httpx_mock(_gemini_response(_MULTI_TECHNIQUE_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Ці нелюди! Загроза знищення!", "uk")
        assert r.score == 0.88
        assert len(r.techniques) == 3


# ------------------------------------------------------------------ #
# OpenRouter провайдер                                                 #
# ------------------------------------------------------------------ #


class TestAIDetectorOpenRouter:
    @pytest.fixture
    def detector(self):
        return AIDetector(provider="openrouter", api_key="test-or-key")

    def test_propaganda_detected(self, detector):
        client = _make_httpx_mock(_openai_response(_PROPAGANDA_RESPONSE))
        with patch("httpx.Client", return_value=client):
            r = detector.detect("Загроза знищення! Небезпека для всіх!", "uk")
        assert r.score == 0.75
        assert PropagandaTechnique.APPEAL_TO_FEAR in r.techniques

    def test_post_called_with_bearer_auth(self, detector):
        client = _make_httpx_mock(_openai_response(_NEUTRAL_RESPONSE))
        with patch("httpx.Client", return_value=client):
            detector.detect("Верховна рада прийняла закон про бюджет на 2026.", "uk")
        call_kwargs = client.post.call_args
        headers = call_kwargs.kwargs.get("headers", {})
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test-or-key"

    def test_http_referer_header_present(self, detector):
        client = _make_httpx_mock(_openai_response(_NEUTRAL_RESPONSE))
        with patch("httpx.Client", return_value=client):
            detector.detect("Верховна рада прийняла закон про бюджет на 2026.", "uk")
        call_kwargs = client.post.call_args
        headers = call_kwargs.kwargs.get("headers", {})
        assert "HTTP-Referer" in headers


# ------------------------------------------------------------------ #
# Парсинг JSON                                                         #
# ------------------------------------------------------------------ #


class TestAIDetectorParseResponse:
    @pytest.fixture
    def detector(self):
        return AIDetector(api_key="key")

    def test_parse_clean_json(self, detector):
        r = detector._parse_response(_PROPAGANDA_RESPONSE)
        assert r.score == 0.75
        assert PropagandaTechnique.APPEAL_TO_FEAR in r.techniques

    def test_parse_json_in_markdown_block(self, detector):
        wrapped = f"```json\n{_PROPAGANDA_RESPONSE}\n```"
        r = detector._parse_response(wrapped)
        assert r.score == 0.75

    def test_parse_json_with_surrounding_text(self, detector):
        with_text = f"Here is my analysis:\n\n{_PROPAGANDA_RESPONSE}\n\nEnd."
        r = detector._parse_response(with_text)
        assert r.score == 0.75

    def test_parse_invalid_json_returns_zero(self, detector):
        r = detector._parse_response("This is not JSON at all, just plain text.")
        assert r.score == 0.0
        assert r.techniques == []

    def test_score_clamped_above_one(self, detector):
        bad = json.dumps({"score": 2.5, "techniques": [], "markers": [], "explanation": ""})
        r = detector._parse_response(bad)
        assert r.score <= 1.0

    def test_score_clamped_below_zero(self, detector):
        bad = json.dumps({"score": -1.0, "techniques": [], "markers": [], "explanation": ""})
        r = detector._parse_response(bad)
        assert r.score >= 0.0

    def test_unknown_technique_does_not_raise(self, detector):
        with_unknown = json.dumps({
            "score": 0.5,
            "techniques": ["totally_unknown_technique", "appeal_to_fear"],
            "markers": [],
            "explanation": "test",
        })
        r = detector._parse_response(with_unknown)
        assert isinstance(r.score, float)
        assert PropagandaTechnique.APPEAL_TO_FEAR in r.techniques

    def test_empty_techniques_list(self, detector):
        neutral = json.dumps({"score": 0.0, "techniques": [], "markers": [], "explanation": ""})
        r = detector._parse_response(neutral)
        assert r.techniques == []

    def test_markers_truncated_at_10(self, detector):
        many_markers = json.dumps({
            "score": 0.5,
            "techniques": ["loaded_language"],
            "markers": [f"marker_{i}" for i in range(20)],
            "explanation": "Test",
        })
        r = detector._parse_response(many_markers)
        assert len(r.found_markers) <= 10

    def test_explanation_truncated_at_500_chars(self, detector):
        long_explanation = "A" * 1000
        payload = json.dumps({
            "score": 0.5,
            "techniques": [],
            "markers": [],
            "explanation": long_explanation,
        })
        r = detector._parse_response(payload)
        assert len(r.explanation) <= 500

    def test_technique_scores_distributed(self, detector):
        r = detector._parse_response(_MULTI_TECHNIQUE_RESPONSE)
        assert len(r.technique_scores) == 3
        total = sum(r.technique_scores.values())
        assert abs(total - r.score) < 0.01  # Сума ≈ score


# ------------------------------------------------------------------ #
# _extract_json                                                        #
# ------------------------------------------------------------------ #


class TestExtractJson:
    def test_plain_json_object(self):
        s = '{"score": 0.5, "techniques": []}'
        result = AIDetector._extract_json(s)
        assert json.loads(result)

    def test_markdown_json_block(self):
        s = '```json\n{"score": 0.5}\n```'
        result = AIDetector._extract_json(s)
        assert json.loads(result)["score"] == 0.5

    def test_json_in_surrounding_text(self):
        s = 'Analysis:\n{"score": 0.7, "techniques": ["name_calling"]}\nDone.'
        result = AIDetector._extract_json(s)
        assert json.loads(result)["score"] == 0.7

    def test_no_json_returns_original(self):
        s = "No JSON here at all"
        result = AIDetector._extract_json(s)
        assert result == s


# ------------------------------------------------------------------ #
# Системний промпт                                                     #
# ------------------------------------------------------------------ #


class TestSystemPrompt:
    def test_prompt_not_empty(self):
        assert len(_SYSTEM_PROMPT) > 100

    def test_prompt_mentions_technique_detection(self):
        assert "TECHNIQUE" in _SYSTEM_PROMPT.upper()

    def test_prompt_lists_technique_codes(self):
        required_codes = ["name_calling", "appeal_to_fear", "whataboutism", "dehumanization"]
        for code in required_codes:
            assert code in _SYSTEM_PROMPT, f"Код {code!r} відсутній у системному промпті"

    def test_prompt_includes_json_format(self):
        assert '"score"' in _SYSTEM_PROMPT
        assert '"techniques"' in _SYSTEM_PROMPT
        assert '"markers"' in _SYSTEM_PROMPT
