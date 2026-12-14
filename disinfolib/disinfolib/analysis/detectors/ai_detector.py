"""
AI-детектор пропаганди на основі LLM.

Надсилає текст до LLM з академічно обґрунтованим промптом для ідентифікації
технік маніпуляції. Повертає структурований JSON.

Підтримувані провайдери:
  - gemini:      Google Gemini REST API
  - openrouter:  OpenRouter.ai (OpenAI-сумісний)
  - openai:      OpenAI API

Потребує: pip install disinfolib[ai]  → httpx>=0.26

Архітектурний принцип промпту:
  Детектуємо ТЕХНІКУ (як говориться) — не ЗМІСТ (яка позиція).
  "Треба домовлятися" — не пропаганда.
  "Тільки ідіот не розуміє, що треба домовлятися" — пропаганда (bandwagon).
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from .base import BaseDetector, DetectorResult
from ...models.technique import PropagandaTechnique, get_technique_from_code
from ...utils.logger import get_logger
from ...utils.text_utils import truncate

logger = get_logger(__name__)

# ------------------------------------------------------------------ #
# Системний промпт                                                     #
# ------------------------------------------------------------------ #

_SYSTEM_PROMPT = """\
You are a propaganda analysis expert trained in academic propaganda theory \
(IPA-1937, Jowett & O'Donnell, NATO StratCom Centre of Excellence).

Your task is to identify propaganda TECHNIQUES (HOW something is said) in text \
— NOT to evaluate the political position or content itself.

CORE PRINCIPLE: Detect the TECHNIQUE, not the position.
- "We must negotiate" is NOT propaganda.
- "Only an idiot thinks we should NOT negotiate" IS propaganda (bandwagon + name_calling).
- "The enemy attacked" is neutral reporting. "The subhuman enemy" is dehumanization.

Available technique codes and their definitions:
- name_calling: Derogatory labels attached to people/groups without reasoned argument
- appeal_to_fear: Fear-mongering, threats of catastrophe, existential panic
- loaded_language: Emotionally charged words designed to bypass rational thinking
- whataboutism: Deflecting criticism by pointing to others' wrongdoings ("what about X?")
- dehumanization: Portraying groups as subhuman, animals, vermin, or objects
- bandwagon: Pressure through "everyone knows" / "only fools disagree" claims
- black_white: False dilemma — presenting only two extreme options
- glittering_generalities: Vague idealistic phrases with no substance ("our values", "the free world")
- absolute_judgment: Sweeping generalizations attributing traits to an entire nation or ethnic group
- appeal_to_authority: References to unnamed/unverified experts without evidence
- exaggeration: Deliberate catastrophizing or disproportionate overstatement
- false_causality: Fake or misleading cause-and-effect between unrelated events
- manipulative_pattern: Pseudo-logic, conspiracy theories, rhetorical pressure
- cult_of_personality: Glorifying a leader as savior, messiah, or irreplaceable father of nation
- defeat_euphemisms: Military losses framed as strategy ("planned withdrawal", "goodwill gesture")
- silencing_dissent: Labeling critics as traitors, foreign agents, enemies of the people

Return ONLY valid JSON — no markdown, no explanation outside the JSON object:
{
  "score": 0.0,
  "techniques": [],
  "markers": [],
  "explanation": ""
}

Field definitions:
- score: float 0.0–1.0 (overall manipulation intensity of the text)
- techniques: list of technique codes from the list above that are present
- markers: specific phrases or words from the text that triggered detection (max 8)
- explanation: brief explanation in the SAME LANGUAGE as the input text (2–3 sentences)

If no propaganda techniques are found, return score=0.0 with empty lists and no explanation.\
"""

# ------------------------------------------------------------------ #
# Provider endpoints та моделі за замовчуванням                        #
# ------------------------------------------------------------------ #

_DEFAULT_MODELS: Dict[str, str] = {
    "gemini": "gemini-2.0-flash",
    "openrouter": "meta-llama/llama-3.1-8b-instruct:free",
    "openai": "gpt-4o-mini",
}

_ENDPOINTS: Dict[str, str] = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
}


class AIDetector(BaseDetector):
    """
    LLM-детектор пропаганди.

    Надсилає текст до LLM з академічним промптом для ідентифікації технік.
    Повертає структурований DetectorResult.

    Переваги перед rule_based/ml:
    - Найвища точність на складних / нових формулюваннях.
    - Пояснення надається мовою тексту.
    - Розуміє іронію, контекст, імпліцитні техніки.

    Обмеження:
    - Потребує API ключ та інтернет-з'єднання.
    - ~1–3 сек/запит (latency мережі + LLM inference).
    - Платний для більшості провайдерів (крім безкоштовних тарифів).

    Args:
        provider: 'gemini', 'openrouter', або 'openai'.
        api_key: API ключ провайдера.
        model: Назва моделі. Якщо None — дефолтна для провайдера.
        timeout: Таймаут HTTP запиту в секундах.
        max_chars: Максимальна довжина тексту для API.
    """

    name = "ai"
    weight = 1.5  # Найвищий — найвища точність

    def __init__(
        self,
        provider: str = "gemini",
        api_key: str = "",
        model: Optional[str] = None,
        timeout: float = 30.0,
        max_chars: int = 4000,
    ):
        self._provider = provider.lower()
        self._api_key = api_key
        self._model = model or _DEFAULT_MODELS.get(self._provider, "")
        self._timeout = timeout
        self._max_chars = max_chars

        if not api_key:
            logger.warning(
                f"AIDetector: api_key не задано для провайдера '{provider}'. "
                "Детектор повертатиме score=0.0."
            )

    # ------------------------------------------------------------------ #
    # BaseDetector interface                                               #
    # ------------------------------------------------------------------ #

    def detect(self, text: str, language: str = "uk") -> DetectorResult:
        """
        Аналізує текст через LLM.

        Args:
            text: Очищений текст.
            language: ISO 639-1 код мови (для логування).

        Returns:
            DetectorResult з score, techniques, explanation.
        """
        if not text or len(text.strip()) < 20:
            return DetectorResult(score=0.0)

        if not self._api_key:
            logger.error("AIDetector: відсутній api_key, пропускаємо аналіз")
            return DetectorResult(score=0.0)

        try:
            return self._call_api(text)
        except Exception as e:
            logger.error(f"AIDetector: помилка API [{self._provider}]: {e}", exc_info=True)
            return DetectorResult(score=0.0)

    @classmethod
    def is_available(cls) -> bool:
        """Повертає True якщо httpx встановлено."""
        try:
            import httpx  # noqa: F401
            return True
        except ImportError:
            return False

    # ------------------------------------------------------------------ #
    # API виклики                                                          #
    # ------------------------------------------------------------------ #

    def _call_api(self, text: str) -> DetectorResult:
        """Маршрутизує виклик до відповідного провайдера."""
        truncated = truncate(text, self._max_chars)

        if self._provider == "gemini":
            raw = self._call_gemini(truncated)
        elif self._provider in ("openrouter", "openai"):
            raw = self._call_openai_compat(truncated)
        else:
            raise ValueError(
                f"Непідтримуваний провайдер: '{self._provider}'. "
                f"Доступні: {list(_DEFAULT_MODELS.keys())}"
            )

        return self._parse_response(raw)

    def _call_gemini(self, text: str) -> str:
        """Запит до Google Gemini REST API."""
        import httpx  # noqa: PLC0415

        url = _ENDPOINTS["gemini"].format(model=self._model)
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": f"{_SYSTEM_PROMPT}\n\nAnalyze this text:\n\n{text}"}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 512,
                "responseMimeType": "application/json",
            },
        }

        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(
                url,
                json=payload,
                params={"key": self._api_key},
            )
            response.raise_for_status()
            data = response.json()

        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as e:
            raise ValueError(f"Несподіваний формат відповіді Gemini: {data}") from e

    def _call_openai_compat(self, text: str) -> str:
        """Запит до OpenAI-сумісного API (OpenRouter або OpenAI)."""
        import httpx  # noqa: PLC0415

        provider_key = "openrouter" if self._provider == "openrouter" else "openai"
        url = _ENDPOINTS[provider_key]

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._provider == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/disinfolib/disinfolib"

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Analyze this text:\n\n{text}"},
            ],
            "temperature": 0.1,
            "max_tokens": 512,
            "response_format": {"type": "json_object"},
        }

        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise ValueError(f"Несподіваний формат відповіді API: {data}") from e

    # ------------------------------------------------------------------ #
    # Парсинг відповіді                                                    #
    # ------------------------------------------------------------------ #

    def _parse_response(self, raw: str) -> DetectorResult:
        """
        Парсить JSON відповідь від LLM.

        Намагається витягти JSON навіть якщо модель додала зайвий текст.
        """
        json_text = self._extract_json(raw)

        try:
            data = json.loads(json_text)
        except json.JSONDecodeError as e:
            logger.warning(
                f"AIDetector: не вдалося розпарсити JSON: {e}\n"
                f"Відповідь (перші 300 символів): {raw[:300]}"
            )
            return DetectorResult(score=0.0)

        # score
        score = float(data.get("score", 0.0))
        score = max(0.0, min(1.0, score))

        # techniques
        technique_codes: List[str] = data.get("techniques", [])
        techniques: List[PropagandaTechnique] = []
        for code in technique_codes:
            if isinstance(code, str) and code.strip():
                tech = get_technique_from_code(code.strip().lower())
                if tech not in techniques:
                    techniques.append(tech)

        # Per-technique scores (рівномірний розподіл від загального score)
        technique_scores: Dict[str, float] = {}
        if techniques:
            per_tech = round(score / len(techniques), 4)
            for t in techniques:
                technique_scores[t.value] = per_tech

        # markers
        markers: List[str] = [str(m) for m in data.get("markers", []) if m][:10]

        # explanation
        explanation: Optional[str] = data.get("explanation") or None
        if explanation:
            explanation = str(explanation)[:500]

        logger.debug(
            f"AIDetector [{self._provider}]: score={score:.3f}, "
            f"техніки={[t.value for t in techniques]}"
        )

        return DetectorResult(
            score=round(score, 4),
            techniques=techniques,
            found_markers=markers,
            explanation=explanation,
            technique_scores=technique_scores,
        )

    @staticmethod
    def _extract_json(text: str) -> str:
        """
        Витягує JSON об'єкт з тексту відповіді.

        Деякі моделі обгортають відповідь у markdown або додають пояснення.
        """
        # Markdown ```json...```
        md_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if md_match:
            return md_match.group(1)

        # Перший JSON об'єкт у тексті
        brace_match = re.search(r"\{.*\}", text, re.DOTALL)
        if brace_match:
            return brace_match.group(0)

        return text
