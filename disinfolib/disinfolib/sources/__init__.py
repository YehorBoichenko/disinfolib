"""
Джерела даних для disinfolib.

Кожне джерело успадковується від BaseSource і реалізує
синхронний __iter__ та async __aiter__, що видають RawMessage.

Доступні джерела:
    RSSSource     — RSS/Atom фіди (feedparser, вбудовано)
    FileSource    — JSONL/JSON/CSV/TXT файли (без залежностей)
    TelegramSource — Telegram канали (потребує: pip install disinfolib[telegram])
    KafkaSource   — Apache Kafka топіки (потребує: pip install disinfolib[kafka])
"""

from disinfolib.sources.base import BaseSource
from disinfolib.sources.file_source import FileSource
from disinfolib.sources.rss import RSSSource

__all__ = [
    "BaseSource",
    "FileSource",
    "RSSSource",
    "TelegramSource",
    "KafkaSource",
]


def __getattr__(name: str):
    """
    Lazy import для опціональних джерел.

    TelegramSource і KafkaSource імпортуються лише при звертанні,
    щоб не падати з ImportError якщо telethon/kafka не встановлено.
    """
    if name == "TelegramSource":
        from disinfolib.sources.telegram import TelegramSource  # noqa: PLC0415
        return TelegramSource
    if name == "KafkaSource":
        from disinfolib.sources.kafka import KafkaSource  # noqa: PLC0415
        return KafkaSource
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
