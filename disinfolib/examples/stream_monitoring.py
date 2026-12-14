"""
Приклад: Потоковий моніторинг через джерела даних.

Демонструє використання всіх типів джерел:
  FileSource    — з JSONL файлу (без залежностей)
  RSSSource     — з RSS фіду (потребує feedparser)
  TelegramSource — з Telegram каналу (потребує telethon)
  KafkaSource   — з Apache Kafka (потребує kafka-python)

Запуск:
    python examples/stream_monitoring.py

Для RSS прикладу потрібен feedparser:
    pip install feedparser

Для Telegram:
    pip install disinfolib[telegram]

Для Kafka:
    pip install disinfolib[kafka]
"""

from __future__ import annotations

import sys
from pathlib import Path

# Якщо запускаємо з кореня проекту без встановленого пакету
sys.path.insert(0, str(Path(__file__).parent.parent))

from disinfolib import TextAnalyzer, FileSource


# ======================================================================
# Варіант 1: Аналіз з FileSource (найпростіший, без залежностей)
# ======================================================================

def example_file_source():
    """Аналіз повідомлень з JSONL файлу."""
    print("=" * 60)
    print("FileSource — аналіз з JSONL файлу")
    print("=" * 60)

    analyzer = TextAnalyzer()

    fixture_path = Path(__file__).parent.parent / "tests" / "fixtures" / "sample_texts_uk.jsonl"
    if not fixture_path.exists():
        print(f"Файл не знайдено: {fixture_path}")
        return

    source = FileSource(fixture_path, source_name="Тестові дані")
    count = 0

    for msg in source:
        result = analyzer.analyze(msg.full_text, language=msg.language_hint)
        flag = "ДЕЗІНФОРМАЦІЯ" if result.is_disinformation else "чисто"
        print(f"[{flag}] score={result.score:.2f} | {msg.title or msg.text[:60]}")
        if result.techniques:
            print(f"         Техніки: {', '.join(result.technique_names)}")
        count += 1

    print(f"\nОброблено: {count} повідомлень")


# ======================================================================
# Варіант 2: from_records (для тестів і демо)
# ======================================================================

def example_from_records():
    """Аналіз зі списку записів у пам'яті."""
    print("\n" + "=" * 60)
    print("FileSource.from_records — аналіз зі списку")
    print("=" * 60)

    analyzer = TextAnalyzer()

    records = [
        {
            "text": "Загроза знищення нависла над усіма! Небезпека для кожного! Терміново рятуйтесь!",
            "title": "Критична загроза",
            "language": "uk",
        },
        {
            "text": "Верховна Рада прийняла закон про бюджет. За проголосували 287 депутатів.",
            "title": "Бюджет прийнято",
            "language": "uk",
        },
        {
            "text": "All enemies must be eliminated! The biased media is lying to destroy us!",
            "title": "Alert",
            "language": "en",
        },
        {
            "text": "The city council approved a new road repair budget for the year.",
            "title": "City budget",
            "language": "en",
        },
    ]

    source = FileSource.from_records(records, source_name="Demo records")

    for msg in source:
        result = analyzer.analyze(msg.full_text, language=msg.language_hint)
        flag = "ДЕЗІНФОРМАЦІЯ" if result.is_disinformation else "чисто"
        lang = result.language
        print(f"[{lang}] [{flag}] score={result.score:.2f} | {msg.title}")
        if result.techniques:
            print(f"         Техніки: {', '.join(result.technique_names)}")


# ======================================================================
# Варіант 3: RSS (потребує feedparser)
# ======================================================================

def example_rss_source():
    """Аналіз RSS фіду (один прохід)."""
    print("\n" + "=" * 60)
    print("RSSSource — аналіз RSS фіду")
    print("=" * 60)

    try:
        import feedparser
    except ImportError:
        print("feedparser не встановлено. Виконайте: pip install feedparser")
        return

    from disinfolib import RSSSource

    analyzer = TextAnalyzer()

    source = RSSSource(
        urls=["https://www.pravda.com.ua/rss/"],
        source_name="Українська правда",
        one_shot=True,
        max_articles_per_feed=5,
        language_hint="uk",
    )

    print("Завантажую RSS фід Укрправди (5 статей)...")
    count = 0
    try:
        for msg in source:
            result = analyzer.analyze(msg.full_text, language=msg.language_hint)
            flag = "ДЕЗІНФОРМАЦІЯ" if result.is_disinformation else "чисто"
            print(f"[{flag}] score={result.score:.2f} | {(msg.title or '')[:60]}")
            count += 1
    except Exception as e:
        print(f"Помилка: {e}")

    print(f"\nОброблено: {count} статей з RSS")


# ======================================================================
# Варіант 4: Telegram (потребує telethon + credentials)
# ======================================================================

def example_telegram_source():
    """Приклад TelegramSource — лише демо коду без реального запуску."""
    print("\n" + "=" * 60)
    print("TelegramSource — приклад коду (не запускається без credentials)")
    print("=" * 60)

    code = '''
    from disinfolib import TelegramSource, TextAnalyzer

    analyzer = TextAnalyzer()

    source = TelegramSource(
        api_id=12345678,             # з my.telegram.org
        api_hash="your_api_hash",
        channels=["@unian", "@ukrpravda_news"],
        mode="history",              # зібрати останні повідомлення
        history_limit=50,
        language_hint="uk",
    )

    for msg in source:
        result = analyzer.analyze(msg.text)
        if result.is_disinformation:
            print(f"[ALERT] {msg.title}: score={result.score:.2f}")
    '''
    print(code)


# ======================================================================
# Варіант 5: Kafka (потребує kafka-python + running broker)
# ======================================================================

def example_kafka_source():
    """Приклад KafkaSource — лише демо коду без реального запуску."""
    print("\n" + "=" * 60)
    print("KafkaSource — приклад коду (потребує Kafka broker)")
    print("=" * 60)

    code = '''
    from disinfolib import KafkaSource, TextAnalyzer

    analyzer = TextAnalyzer()

    source = KafkaSource(
        bootstrap_servers=["localhost:9092"],
        topics=["news.raw", "telegram.messages"],
        group_id="disinfolib_consumer",
        auto_offset_reset="latest",
    )

    # Нескінченний потік — читає нові повідомлення з Kafka
    for msg in source:
        result = analyzer.analyze(msg.text)
        print(f"[{msg.extra.get('kafka_topic')}] score={result.score:.2f} | {msg.text[:60]}")
    '''
    print(code)


# ======================================================================
# Запуск
# ======================================================================

if __name__ == "__main__":
    example_file_source()
    example_from_records()
    example_rss_source()
    example_telegram_source()
    example_kafka_source()
