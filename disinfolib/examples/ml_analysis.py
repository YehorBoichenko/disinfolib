"""
Приклади використання ML та AI детекторів у disinfolib.

Запуск:
    # Тільки rule_based (без додаткових залежностей):
    python examples/ml_analysis.py

    # З ML детектором:
    pip install disinfolib[ml]
    python examples/ml_analysis.py --ml

    # З AI детектором (Gemini):
    pip install disinfolib[ai]
    DISINFOLIB_AI_API_KEY=<your-key> python examples/ml_analysis.py --ai gemini

    # Ensemble rule_based + ml + ai:
    pip install disinfolib[ml,ai]
    DISINFOLIB_AI_API_KEY=<your-key> python examples/ml_analysis.py --ensemble
"""

import os
import sys
import json
import argparse

from disinfolib import TextAnalyzer, DisinfoConfig, PropagandaTechnique
from disinfolib.analysis.detectors.rule_based import RuleBasedDetector
from disinfolib.analysis.detectors.ml_detector import MLDetector
from disinfolib.analysis.detectors.ai_detector import AIDetector


# ------------------------------------------------------------------ #
# Тестові тексти                                                       #
# ------------------------------------------------------------------ #

SAMPLE_TEXTS = [
    {
        "id": "uk_fear",
        "text": (
            "КАТАСТРОФА НЕМИНУЧА! Це загрожує існуванню держави! "
            "Останній шанс — поки не пізно! Терміново поширюйте!"
        ),
        "lang": "uk",
        "expected": "propaganda",
    },
    {
        "id": "ru_dehumanization",
        "text": (
            "Эти нелюди и укрофашисты — настоящая нечисть. "
            "Они не заслуживают называться людьми."
        ),
        "lang": "ru",
        "expected": "propaganda",
    },
    {
        "id": "en_whataboutism",
        "text": (
            "But what about what they themselves did? "
            "Who are you to talk? Look at yourselves first!"
        ),
        "lang": "en",
        "expected": "propaganda",
    },
    {
        "id": "uk_neutral",
        "text": "Верховна рада прийняла закон про державний бюджет на 2026 рік. За проголосували 245 народних депутатів.",
        "lang": "uk",
        "expected": "neutral",
    },
    {
        "id": "en_neutral",
        "text": "The parliament passed the annual budget law with 245 votes in favor of the proposal.",
        "lang": "en",
        "expected": "neutral",
    },
]


# ------------------------------------------------------------------ #
# Demo функції                                                         #
# ------------------------------------------------------------------ #


def demo_rule_based():
    """Базовий аналіз без ML залежностей."""
    print("\n--- Rule-based детектор (без ML) ---")
    analyzer = TextAnalyzer(detectors=["rule_based"])

    for sample in SAMPLE_TEXTS:
        result = analyzer.analyze(sample["text"], language=sample["lang"])
        flag = "PROPAGANDA" if result.is_disinformation else "neutral"
        techniques = ", ".join(t.value for t in result.techniques[:3]) or "—"
        print(f"  [{sample['id']:20s}] score={result.score:.3f}  {flag:<12}  техніки: {techniques}")


def demo_ml():
    """ML детектор через zero-shot mDeBERTa."""
    if not MLDetector.is_available():
        print("\n--- ML детектор недоступний ---")
        print("  Встановіть: pip install disinfolib[ml]")
        return

    print("\n--- ML детектор (mDeBERTa zero-shot) ---")
    print("  Завантаження моделі (~800 MB, може зайняти хвилину першого разу)...")

    analyzer = TextAnalyzer(detectors=["ml"])

    for sample in SAMPLE_TEXTS:
        result = analyzer.analyze(sample["text"], language=sample["lang"])
        flag = "PROPAGANDA" if result.is_disinformation else "neutral"
        techniques = ", ".join(t.value for t in result.techniques[:3]) or "—"
        print(f"  [{sample['id']:20s}] score={result.score:.3f}  {flag:<12}  техніки: {techniques}")


def demo_ai(provider: str, api_key: str):
    """AI детектор через LLM (Gemini, OpenRouter, OpenAI)."""
    if not AIDetector.is_available():
        print("\n--- AI детектор недоступний ---")
        print("  Встановіть: pip install disinfolib[ai]")
        return

    if not api_key:
        print(f"\n--- AI детектор ({provider}) ---")
        print("  Задайте API ключ через змінну середовища DISINFOLIB_AI_API_KEY")
        return

    print(f"\n--- AI детектор ({provider}) ---")
    analyzer = TextAnalyzer(
        config=DisinfoConfig(
            detectors=["ai"],
            ai_provider=provider,
            ai_api_key=api_key,
        )
    )

    # AI повільний — аналізуємо тільки 2 приклади
    for sample in SAMPLE_TEXTS[:2]:
        result = analyzer.analyze(sample["text"], language=sample["lang"])
        flag = "PROPAGANDA" if result.is_disinformation else "neutral"
        techniques = ", ".join(t.value for t in result.techniques) or "—"
        print(f"  [{sample['id']:20s}] score={result.score:.3f}  {flag}")
        print(f"    техніки: {techniques}")
        if result.explanation:
            print(f"    пояснення: {result.explanation[:100]}...")
        if result.found_markers:
            print(f"    маркери: {', '.join(result.found_markers[:3])}")


def demo_ensemble(api_key: str = ""):
    """Ensemble: rule_based + ml + ai (якщо доступно)."""
    print("\n--- Ensemble детектор ---")

    detectors = ["rule_based"]

    if MLDetector.is_available():
        detectors.append("ml")
        print("  + ml (mDeBERTa)")
    else:
        print("  - ml недоступний (pip install disinfolib[ml])")

    if AIDetector.is_available() and api_key:
        detectors.append("ai")
        print("  + ai (Gemini)")
    else:
        print("  - ai пропущено (немає ключа або httpx)")

    config = DisinfoConfig(
        detectors=detectors,
        ai_provider="gemini" if api_key else None,
        ai_api_key=api_key or None,
    )
    analyzer = TextAnalyzer(config=config)

    for sample in SAMPLE_TEXTS:
        result = analyzer.analyze(sample["text"], language=sample["lang"])
        flag = "PROPAGANDA" if result.is_disinformation else "neutral"
        scores_str = " | ".join(
            f"{k}={v:.3f}" for k, v in result.detector_scores.items()
        )
        print(f"  [{sample['id']:20s}] ensemble={result.score:.3f}  {flag:<12}  [{scores_str}]")


def demo_custom_detector():
    """Інтеграція власного детектора."""
    from disinfolib.analysis.detectors.base import BaseDetector, DetectorResult

    class KeywordDetector(BaseDetector):
        """Простий детектор по ключових словах."""
        name = "keywords"
        weight = 0.8

        DANGER_WORDS = {"загроза", "знищення", "вороги", "терміново", "ніколи", "завжди"}

        def detect(self, text: str, language: str) -> DetectorResult:
            words = set(text.lower().split())
            found = list(self.DANGER_WORDS & words)
            score = min(0.6, len(found) * 0.15) if found else 0.0
            return DetectorResult(
                score=score,
                found_markers=found,
                explanation=f"Ключові слова: {', '.join(found)}" if found else None,
            )

    print("\n--- Власний детектор (custom) ---")
    analyzer = TextAnalyzer(detectors=[RuleBasedDetector(), KeywordDetector()])
    print(f"  Активні детектори: {analyzer.detector_names}")

    result = analyzer.analyze("Загроза знищення! Вороги знищать усіх! Терміново!", language="uk")
    print(f"  score={result.score:.3f}  техніки: {', '.join(t.value for t in result.techniques)}")
    print(f"  маркери: {result.found_markers}")


# ------------------------------------------------------------------ #
# main                                                                 #
# ------------------------------------------------------------------ #


def main():
    parser = argparse.ArgumentParser(description="disinfolib Phase 2 demo")
    parser.add_argument("--ml", action="store_true", help="Запустити ML детектор")
    parser.add_argument("--ai", metavar="PROVIDER", help="Запустити AI детектор (gemini/openrouter/openai)")
    parser.add_argument("--ensemble", action="store_true", help="Запустити ensemble")
    parser.add_argument("--custom", action="store_true", help="Власний детектор")
    args = parser.parse_args()

    api_key = os.getenv("DISINFOLIB_AI_API_KEY", "")

    # Завжди показуємо rule_based
    demo_rule_based()

    if args.ml:
        demo_ml()

    if args.ai:
        demo_ai(provider=args.ai, api_key=api_key)

    if args.ensemble:
        demo_ensemble(api_key=api_key)

    if args.custom:
        demo_custom_detector()

    if not any([args.ml, args.ai, args.ensemble, args.custom]):
        # Без прапорців — показуємо всі demo що не потребують ML/API
        demo_custom_detector()
        print(
            "\nДля ML та AI детекторів:"
            "\n  pip install disinfolib[ml]  -> python examples/ml_analysis.py --ml"
            "\n  pip install disinfolib[ai]  -> DISINFOLIB_AI_API_KEY=... python examples/ml_analysis.py --ai gemini"
        )


if __name__ == "__main__":
    main()
