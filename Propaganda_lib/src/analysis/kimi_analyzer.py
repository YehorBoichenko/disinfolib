"""
Kimi K2.6 аналізатор пропаганди через прямий виклик Moonshot AI API.
Основний AI-детектор. Gemini / OpenRouter — резерв при недоступності.
"""

import asyncio
import os
from typing import Any, Dict, Optional

import aiohttp

from ..utils.logger import get_logger
from .gemini_analyzer import _SYSTEM_PROMPT, _empty, _fix_json

logger = get_logger(__name__)

_KIMI_URL = "https://api.moonshot.ai/v1/chat/completions"
_MODEL = "kimi-k2.6"

_UK_CHARS = set("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяАБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ")
_RU_ONLY = set("ыъэёЫЪЭЁ")


def _force_ukrainian(text: str) -> str:
    """Якщо пояснення не українською — повертаємо нейтральний fallback українською."""
    if not text:
        return "Маніпулятивних прийомів не виявлено."
    # Якщо є суто російські символи (ы, ъ, э, ё) — не українська
    if any(c in _RU_ONLY for c in text):
        return "Маніпулятивних прийомів не виявлено — пояснення недоступне."
    # Якщо латиниця переважає (відповідь англійською)
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    cyrillic = sum(1 for c in text if c in _UK_CHARS)
    if latin > cyrillic and len(text) > 20:
        return "Маніпулятивних прийомів не виявлено — пояснення недоступне."
    return text

# Окремий ліміт паралельних AI-запитів на джерело (разом 5): сплеск постів
# з Telegram-каналів не займає всі слоти й не гальмує AI-аналіз RSS.
_LANE_LIMITS = {"rss": 3, "telegram": 2, "catchup": 3}
_semaphores: Dict[str, asyncio.Semaphore] = {}


def _get_semaphore(lane: str = "rss") -> asyncio.Semaphore:
    lane = lane if lane in _LANE_LIMITS else "rss"
    if lane not in _semaphores:
        _semaphores[lane] = asyncio.Semaphore(_LANE_LIMITS[lane])
    return _semaphores[lane]


class KimiAnalyzer:
    """Аналізатор пропаганди через Kimi K2.6 API (Moonshot AI)."""

    def __init__(self, api_key: str):
        self._api_key = api_key
        logger.info(f"KimiAnalyzer ініціалізовано: {_MODEL}")

    async def analyze(self, text: str, language: str = "uk", lane: str = "rss") -> Dict[str, Any]:
        if not text:
            return _empty()

        async with _get_semaphore(lane):
            return await self._call(text)

    async def _call(self, text: str, _retry: bool = True) -> Dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": _MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": f"{_SYSTEM_PROMPT}\n\nAnalyze this text:\n\n{text[:4000]}",
                }
            ],
            # kimi-k2.6 — reasoning-модель: з увімкненим thinking всі max_tokens
            # йдуть на міркування і content порожній. Без thinking API вимагає temperature=0.6
            "thinking": {"type": "disabled"},
            "temperature": 0.6,
            "max_tokens": 1000,
            "response_format": {"type": "json_object"},
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    _KIMI_URL,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=45),
                ) as resp:
                    if resp.status == 429:
                        logger.warning("KimiAnalyzer: 429 rate limit, fallback")
                        return await self._fallback(text)
                    if resp.status != 200:
                        body = await resp.text()
                        logger.error(f"KimiAnalyzer HTTP {resp.status}: {body[:200]}")
                        return await self._fallback(text)

                    data = await resp.json()

            raw = data["choices"][0]["message"]["content"] or ""
            parsed = _fix_json(raw)
            score = float(parsed.get("score", 0.0))

            explanation = parsed.get("explanation", "")
            explanation = _force_ukrainian(explanation)

            result = {
                "ai_score":       score,
                "ai_techniques":  parsed.get("techniques", []),
                "ai_markers":     parsed.get("markers", []),
                "ai_explanation": explanation,
            }
            logger.info(f"KimiAnalyzer: score={score:.2f}")
            return result

        except asyncio.TimeoutError:
            logger.warning("KimiAnalyzer: timeout (45s), fallback")
            return await self._fallback(text)
        except Exception as e:
            logger.error(f"KimiAnalyzer помилка: {e}")
            return await self._fallback(text)

    async def _fallback(self, text: str) -> Dict[str, Any]:
        """Gemini -> OpenRouter при недоступності Kimi."""
        from .gemini_analyzer import get_gemini_analyzer
        gemini = get_gemini_analyzer()
        if gemini:
            logger.info("KimiAnalyzer: fallback -> Gemini")
            return await gemini.analyze(text)

        from .openrouter_analyzer import get_openrouter_analyzer
        openrouter = get_openrouter_analyzer()
        if openrouter:
            logger.info("KimiAnalyzer: fallback -> OpenRouter")
            return await openrouter.analyze(text)

        return _empty()


_instance: Optional[KimiAnalyzer] = None


def get_kimi_analyzer() -> Optional[KimiAnalyzer]:
    global _instance
    if _instance is not None:
        return _instance

    api_key = os.getenv("KIMI_API_KEY", "")
    if not api_key:
        return None

    _instance = KimiAnalyzer(api_key=api_key)
    return _instance
