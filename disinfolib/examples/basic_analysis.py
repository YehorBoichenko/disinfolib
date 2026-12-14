"""
Приклад: базовий аналіз тексту через disinfolib.

Запуск:
    cd disinfolib
    pip install -e .
    python examples/basic_analysis.py
"""

from disinfolib import TextAnalyzer, DisinfoConfig, PropagandaTechnique


def demo_single_text():
    """Аналіз одного тексту."""
    print("=" * 60)
    print("ДЕМО 1: Аналіз одного тексту")
    print("=" * 60)

    analyzer = TextAnalyzer()

    texts = [
        # Пропаганда
        (
            "ЖАХЛИВА ЗАГРОЗА! Вороги знищать усіх! Небезпека для кожного! "
            "Терміново розповсюджуйте! Тільки сліпий не бачить правди!",
            "uk",
            "Очікуємо: ПРОПАГАНДА",
        ),
        # Whataboutism
        (
            "А що щодо того, що вони самі робили? А от у них ситуація набагато гірша! "
            "Хто б говорив — самі ж так роблять!",
            "uk",
            "Очікуємо: Whataboutism",
        ),
        # Нейтральний
        (
            "Верховна рада прийняла закон про державний бюджет на 2026 рік. "
            "За проголосували 245 народних депутатів.",
            "uk",
            "Очікуємо: НЕЙТРАЛЬНИЙ",
        ),
        # Англійська
        (
            "The parliament approved the budget for the upcoming fiscal year "
            "with 245 votes in favor of the legislation.",
            "en",
            "Очікуємо: НЕЙТРАЛЬНИЙ (EN)",
        ),
    ]

    for text, lang, comment in texts:
        result = analyzer.analyze(text, language=lang)

        flag = "ДЕЗІНФОРМАЦІЯ" if result.is_disinformation else "чистий"
        print(f"\n{comment}")
        print(f"  Текст: {text[:80]}...")
        print(f"  Score: {result.score:.3f} | {flag}")
        print(f"  Мова:  {result.language}")
        print(f"  Техніки: {result.technique_names or '—'}")
        if result.found_markers:
            print(f"  Маркери: {result.found_markers[:5]}")


def demo_batch():
    """Пакетний аналіз."""
    print("\n" + "=" * 60)
    print("ДЕМО 2: Пакетний аналіз")
    print("=" * 60)

    analyzer = TextAnalyzer()
    texts = [
        "Жахливий злочин! Ганебна зрада! Кошмарний провал!",
        "Хунтівці та зрадники показали своє обличчя.",
        "НБУ оголосив про зміну облікової ставки на 0.5%.",
        "Deadly threat! Enemies will destroy everyone! Urgent!",
        "The central bank raised interest rates by 25 basis points.",
    ]
    languages = ["uk", "uk", "uk", "en", "en"]

    results = analyzer.analyze_batch(
        [t for t in texts],
        max_workers=1,  # Детерміновано
    )

    print(f"\n{'#':<3} {'Score':>6} {'Флаг':<15} {'Текст'}")
    print("-" * 70)
    for i, (text, result) in enumerate(zip(texts, results)):
        flag = "ДЕЗІНФОРМ." if result.is_disinformation else "чистий"
        print(f"{i+1:<3} {result.score:.3f}  {flag:<15} {text[:50]}")


def demo_custom_detector():
    """Власний детектор."""
    print("\n" + "=" * 60)
    print("ДЕМО 3: Власний детектор")
    print("=" * 60)

    from disinfolib import BaseDetector
    from disinfolib.analysis.detectors.base import DetectorResult

    class CapslockDetector(BaseDetector):
        """Детектує зловживання ВЕРХНІМ РЕГІСТРОМ."""
        name = "capslock_check"
        weight = 0.5

        def detect(self, text: str, language: str) -> DetectorResult:
            from disinfolib.utils.text_utils import uppercase_ratio
            ratio = uppercase_ratio(text)
            score = min(0.8, ratio * 2.0) if ratio > 0.20 else 0.0
            return DetectorResult(
                score=score,
                explanation=f"Частка великих літер: {ratio:.1%}" if score > 0 else None,
            )

    # Аналізатор з вбудованим + власним детектором
    from disinfolib import RuleBasedDetector
    analyzer = TextAnalyzer(detectors=[RuleBasedDetector(), CapslockDetector()])

    texts = [
        "ЦЕ КРИТИЧНО!!! НЕБЕЗПЕКА ДЛЯ ВСІХ!!!",
        "Звичайний нейтральний текст новини.",
    ]
    for text in texts:
        result = analyzer.analyze(text, language="uk")
        print(f"\n  Текст: {text}")
        print(f"  Score: {result.score:.3f} | {'ДЕЗІНФО' if result.is_disinformation else 'чистий'}")
        print(f"  Детектори: {result.detector_scores}")


def demo_config():
    """Конфігурація."""
    print("\n" + "=" * 60)
    print("ДЕМО 4: Конфігурація")
    print("=" * 60)

    # Жорстка конфігурація
    config = DisinfoConfig(
        threshold=0.50,       # Вищий поріг
        languages=["uk", "en"],
        detectors=["rule_based"],
        log_level="WARNING",
    )
    analyzer = TextAnalyzer(config=config)

    text = "Загроза знищення! Небезпека!"
    result = analyzer.analyze(text, language="uk")
    print(f"\n  Threshold=0.50: score={result.score:.3f}, is_disinfo={result.is_disinformation}")

    # М'яка конфігурація
    config2 = DisinfoConfig(threshold=0.20)
    analyzer2 = TextAnalyzer(config=config2)
    result2 = analyzer2.analyze(text, language="uk")
    print(f"  Threshold=0.20: score={result2.score:.3f}, is_disinfo={result2.is_disinformation}")


def demo_json_output():
    """JSON-виведення результату."""
    print("\n" + "=" * 60)
    print("ДЕМО 5: JSON виведення")
    print("=" * 60)

    analyzer = TextAnalyzer()
    result = analyzer.analyze(
        "Хунтівці та загарбники загрожують знищенням. Небезпека для всіх!",
        language="uk",
    )
    print(result.to_json(indent=2))


if __name__ == "__main__":
    demo_single_text()
    demo_batch()
    demo_custom_detector()
    demo_config()
    demo_json_output()
