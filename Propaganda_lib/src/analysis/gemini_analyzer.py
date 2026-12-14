"""
Gemini AI детектор пропаганди через офіційний google-genai SDK.
Детектор 3 з трьох: rule_based → ml (mDeBERTa) → gemini-2.5-flash.
"""

import asyncio
import json
import os
import re
import time
from typing import Any, Dict, Optional

from google import genai
from google.genai import types

from ..utils.logger import get_logger

logger = get_logger(__name__)

_SYSTEM_PROMPT = """Ти — аналітик медіаманіпуляцій. Твоє завдання: фіксувати прийоми впливу в тексті. Ти не оцінюєш, не виправдовуєш, не засуджуєш — лише описуєш що саме і як саме зроблено.

МОВА ВІДПОВІДІ: виключно українська. Не англійська, не російська — тільки українська, незалежно від мови вхідного тексту.

--- ГОЛОВНЕ ПРАВИЛО ---
Ти фіксуєш ПРИЙОМ, а не оцінюєш зміст чи автора.
"Росія атакувала" — факт. "Росія знову виявила свою справжню варварську природу" — loaded_language + presupposition.
Обидва тексти можуть бути про одну подію. Тільки другий використовує прийом.

--- КОНТЕКСТ І КАВИЧКИ ---
Кавички в українських медіа часто є прийомом: «"мирні переговори"» натякає на скептицизм без прямого твердження. Це irony_marker — фіксуй.
Іронія і сарказм — теж прийом. "Геніальний стратег" про противника — name_calling через іронію.

--- МЕТАФІЗИЧНІ ТЕМИ ---
Використання відьом, таро, мольфарів, астрологів, екстрасенсів для коментаря СУСПІЛЬНО-ПОЛІТИЧНИХ тем — це pseudoscience_authority.
Ціль: вплив на аудиторію через обхід критичного мислення, легітимізація страхів і чуток через "надприродне" джерело.
Приклад: "Відьма Марія Тиха передбачила мобілізацію жінок" на новинному сайті — це pseudoscience_authority + appeal_to_fear.

--- ШКАЛА ---
0.00–0.07 : суто факти, хто/що/коли/де, нейтральна лексика
0.08–0.20 : 1-2 забарвлені слова або легкий фреймінг
0.21–0.40 : чіткі прийоми, вибіркова подача, стратегічна лексика
0.41–0.60 : системна маніпуляція, кілька прийомів, конструювання наративу
0.61–0.80 : скоординований вплив, дегуманізація, бінарний світ
0.81–1.00 : заклики, ненависть, явна дезінформація

--- КОДИ ПРИЙОМІВ ---
ВАЖЛИВО — розрізняй name_calling і loaded_language:
  name_calling     — ярлик-образа чи кличка застосована до ЛЮДИНИ або ГРУПИ: "орки", "ватники", "нацисти", "терорист Путін"
  loaded_language  — ідеологічно або емоційно заряджений опис ДІЇ, ПОДІЇ, СТАНУ: "ядерні погрози", "варварська агресія", "геноцид", "злочинний режим"
  Фраза "ядерні погрози Путіна" — це loaded_language або presupposition, але НЕ name_calling.

КОДИ ПРИЙОМІВ:
loaded_language        — заряджений опис дії чи події поданий як нейтральний факт ("ядерні погрози", "варварська агресія", "героїчний опір")
framing                — факти вписані у готовий інтерпретаційний фрейм що нав'язує висновок
presupposition         — спірна інтерпретація вбудована як беззаперечний фон ("продовжує злочинну агресію" = злочинність як даність)
manufactured_consensus — штучне враження загальної згоди ("весь цивілізований світ", "всі розуміють", "ніхто не сумнівається")
appeal_to_authority    — посилання на анонімних або нерелевантних "експертів", "аналітиків", "захід", "міжнародну спільноту"
victimhood_framing     — страждання однієї сторони систематично висуваються на перший план для обґрунтування позиції
selective_agency       — асиметричний розподіл ролей діяча/жертви ("Росія вбиває" vs "загинули люди")
normalization          — крайня або спірна позиція подана як самоочевидна ("звісно", "очевидно", "безумовно")
bandwagon              — тиск через уявну загальну думку або норму
black_white            — лише два полюси, без нюансів, без третьої позиції
glittering_generalities— розмиті позитивні абстракції без змісту ("демократія", "свобода", "цивілізація", "цінності")
absolute_judgment      — узагальнення на цілий народ, групу, державу як щось незмінне
name_calling           — образливий ярлик або кличка застосована до людини/групи: "терорист Путін", "орки", "ватники", "нацисти". УВАГА: просте вживання імені ("Путін сказав") — НЕ є name_calling
appeal_to_fear         — нагнітання страху поза межами фактичної загрози
silencing_dissent      — альтернативні погляди подані як ворожа пропаганда або зрада
false_causality        — хибний причинно-наслідковий зв'язок між непов'язаними подіями
exaggeration           — навмисне перебільшення масштабу або значимості
slogans                — порожні повторювані фрази замість аналізу ("Слава Україні", "до перемоги")
emotional_punctuation  — надмірні !!!, КАПС, риторичні питання для емоційного тиску
flag_waving            — експлуатація патріотичних почуттів для придушення критики
defeat_euphemisms      — поразки або відступ подані як стратегія ("перегрупування", "жест доброї волі")
irony_marker           — кавички або іронія як прихований коментар без прямого твердження
pseudoscience_authority— відьми, таро, мольфари, астрологи, екстрасенси як джерела для суспільно-політичних тем

--- ФОРМАТ ---
Повертай ТІЛЬКИ валідний JSON:
{"score": 0.0, "techniques": [], "markers": [], "explanation": ""}

score       : float 0.0–1.0
techniques  : коди прийомів. Якщо score > 0.07 — перелічи всі, що спрацювали.
markers     : точні фрази з тексту (максимум 10). Обов'язково якщо score > 0.07.
explanation : обов'язкове. ТІЛЬКИ УКРАЇНСЬКОЮ. 2-4 речення.

  ЩО ПИСАТИ: назви прийом і поясни яку саме мовну або структурну операцію він виконує.
  Правильно: "Фраза 'ядерні погрози' є loaded_language — слово 'погрози' є оціночною інтерпретацією дії, поданою як встановлений факт."
  Правильно: "Кавички навколо 'перемог' є irony_marker — скептицизм передається без прямого твердження."
  Правильно: "Слово 'героїчні' є loaded_language — оціночний епітет поданий як нейтральний дескриптор."

  ЩО НЕ ПИСАТИ (заборонено):
  — "оскільки вказує на образливе визначення дії" — це висновок, а не опис прийому
  — "викликає негативне сприйняття X" або "формує образ Y" — це оцінка ефекту
  — "що є пропагандистським штампом" — це висновок про намір
  — не вказуй чиї інтереси обслуговує текст, хто правий, хто винний
  — не використовуй слова "агресор", "жертва", "злочинець", "терорист" у своєму поясненні
  — тільки фіксуй: ЯКА мовна операція + ЧОМУ вона є відхиленням від нейтрального опису

  Якщо score < 0.08 — одне речення: "Маніпулятивних прийомів не виявлено."
НІКОЛИ не залишай explanation порожнім."""

# Free tier: 5 req/min, 20 req/day → one request per 13 s to stay safe
_MIN_INTERVAL = 13.0


def _fix_json(raw: str) -> dict:
    """Parse Gemini JSON response, fixing common formatting issues."""
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    raw = raw.strip()

    # Try direct parse first
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Fix unquoted keys: word: → "word": (only if not already quoted)
    fixed = re.sub(r'(?<!["\w])([a-zA-Z_][a-zA-Z0-9_]*)\s*(?=\s*:)', r'"\1"', raw)
    # Remove trailing commas before } or ]
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)

    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        pass

    # Last resort: extract score via regex and return partial result
    score_m = re.search(r'"?score"?\s*:\s*([\d.]+)', raw)
    score = float(score_m.group(1)) if score_m else 0.0
    techs_m = re.findall(r'"([a-z_]+)"', raw)
    valid_techs = {
        "name_calling", "appeal_to_fear", "loaded_language", "whataboutism",
        "dehumanization", "bandwagon", "black_white", "glittering_generalities",
        "absolute_judgment", "appeal_to_authority", "exaggeration", "false_causality",
        "manipulative_pattern", "cult_of_personality", "defeat_euphemisms",
        "silencing_dissent", "emotional_punctuation",
    }
    techniques = [t for t in techs_m if t in valid_techs]
    return {"score": score, "techniques": techniques, "markers": [], "explanation": ""}


class GeminiAnalyzer:
    """Аналізатор пропаганди через Google Gemini 2.5 Flash."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        # JSON-режим (response_mime_type) доступний лише у v1beta; SDK за замовчуванням бере v1
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        self._model = model
        self._lock = asyncio.Lock()
        self._last_call: float = 0.0
        logger.info(f"GeminiAnalyzer ініціалізовано: {model}")

    async def analyze(self, text: str, language: str = "uk") -> Dict[str, Any]:
        if not text:
            return _empty()

        async with self._lock:
            elapsed = time.monotonic() - self._last_call
            if elapsed < _MIN_INTERVAL:
                await asyncio.sleep(_MIN_INTERVAL - elapsed)

            result = await self._call(text)
            self._last_call = time.monotonic()
            return result

    async def _call(self, text: str, retry: bool = True) -> Dict[str, Any]:
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=f"{_SYSTEM_PROMPT}\n\nAnalyze this text:\n\n{text[:4000]}",
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=1500,
                    response_mime_type="application/json",
                ),
            )

            raw = response.text or ""
            data = _fix_json(raw)

            return {
                "ai_score":       float(data.get("score", 0.0)),
                "ai_techniques":  data.get("techniques", []),
                "ai_markers":     data.get("markers", []),
                "ai_explanation": data.get("explanation", ""),
            }

        except Exception as e:
            err = str(e)
            if "429" in err:
                logger.warning("GeminiAnalyzer: quota exhausted, fallback -> OpenRouter")
                from .openrouter_analyzer import get_openrouter_analyzer
                fallback = get_openrouter_analyzer()
                if fallback:
                    return await fallback.analyze(text)

            logger.error(f"GeminiAnalyzer помилка: {e}")
            return _empty()


def _empty() -> Dict[str, Any]:
    return {"ai_score": 0.0, "ai_techniques": [], "ai_markers": [], "ai_explanation": ""}


_instance: Optional[GeminiAnalyzer] = None


def get_gemini_analyzer() -> Optional[GeminiAnalyzer]:
    global _instance
    if _instance is not None:
        return _instance

    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        return None

    _instance = GeminiAnalyzer(api_key=api_key)
    return _instance
