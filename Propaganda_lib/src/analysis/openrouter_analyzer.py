"""
OpenRouter fallback — використовується коли Gemini quota вичерпана.
Той самий prompt, той самий формат відповіді.
"""

import asyncio
import json
import os
from typing import Any, Dict, Optional

import aiohttp

from ..utils.logger import get_logger
from .gemini_analyzer import _SYSTEM_PROMPT, _empty, _fix_json

logger = get_logger(__name__)

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Перебираємо по черзі, якщо попередня залімічена
_FALLBACK_MODELS = [
    "moonshotai/kimi-k2.6:free",
    "deepseek/deepseek-v4-flash:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
]


class OpenRouterAnalyzer:
    """Fallback аналізатор через OpenRouter API."""

    def __init__(self, api_key: str):
        self._api_key = api_key
        logger.info("OpenRouterAnalyzer ініціалізовано")

    async def analyze(self, text: str, language: str = "uk") -> Dict[str, Any]:
        if not text:
            return _empty()

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:8000",
            "X-Title": "Propaganda Detection System",
        }

        for model in _FALLBACK_MODELS:
            payload = {
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": f"{_SYSTEM_PROMPT}\n\nAnalyze this text:\n\n{text[:4000]}",
                    }
                ],
                "temperature": 0.1,
                "max_tokens": 1500,
                "response_format": {"type": "json_object"},
            }
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        _OPENROUTER_URL,
                        json=payload,
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as resp:
                        if resp.status == 429:
                            logger.warning(f"OpenRouter {model}: 429, next model")
                            await asyncio.sleep(5)
                            continue
                        if resp.status != 200:
                            body = await resp.text()
                            logger.error(f"OpenRouter {model} HTTP {resp.status}: {body[:100]}")
                            continue
                        data = await resp.json()

                raw = data["choices"][0]["message"]["content"] or ""
                parsed = _fix_json(raw)
                score = float(parsed.get("score", 0.0))
                result = {
                    "ai_score":       score,
                    "ai_techniques":  parsed.get("techniques", []),
                    "ai_markers":     parsed.get("markers", []),
                    "ai_explanation": parsed.get("explanation", ""),
                }
                logger.info(f"OpenRouter {model}: score={score:.2f}")
                return result

            except Exception as e:
                logger.error(f"OpenRouter {model} error: {e}")
                continue

        logger.error("OpenRouter: all models failed")
        return _empty()


_instance: Optional[OpenRouterAnalyzer] = None


def get_openrouter_analyzer() -> Optional[OpenRouterAnalyzer]:
    global _instance
    if _instance is not None:
        return _instance

    api_key = os.getenv("OPENROUTER_API_KEY", "")
    if not api_key:
        return None

    _instance = OpenRouterAnalyzer(api_key=api_key)
    return _instance
