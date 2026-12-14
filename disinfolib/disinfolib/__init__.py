"""
disinfolib — Потокова бібліотека для виявлення й моніторингу дезінформації
у багатомовних текстових потоках.

Основний API:

    from disinfolib import TextAnalyzer, DisinfoBroker, DisinfoConfig

    # Аналіз одного тексту
    analyzer = TextAnalyzer()
    result = analyzer.analyze("Вороги знищать усіх! Небезпека для кожного!")
    print(result.score)              # 0.72
    print(result.is_disinformation)  # True
    print(result.techniques)         # [PropagandaTechnique.APPEAL_TO_FEAR, ...]

    # Потоковий моніторинг
    broker = DisinfoBroker()
    broker.add_source("rss", urls=["https://example.com/rss"])
    for event in broker.stream():
        if event.is_disinformation:
            print(event.title, event.score)
"""

__version__ = "1.0.0"
__author__ = "disinfolib contributors"

# Моделі даних
from .models.technique import PropagandaTechnique, get_technique_label
from .models.result import AnalysisResult, StreamResult
from .models.message import RawMessage

# Конфігурація
from .config.schema import DisinfoConfig

# Аналіз тексту
from .analysis.text_analyzer import TextAnalyzer
from .analysis.detectors.base import BaseDetector, DetectorResult
from .analysis.detectors.rule_based import RuleBasedDetector
from .analysis.ensemble import EnsembleAnalyzer
from .analysis.patterns.loader import PatternLoader

# Утиліти
from .utils.logger import configure_logging

# Core
from .core.broker import DisinfoBroker
from .core.event_bus import EventBus

# Storage
from .storage.base import BaseStorage
from .storage.memory import InMemoryStorage
from .storage.sqlite import SQLiteStorage
from .storage.csv_writer import CSVStorage

# Monitoring
from .monitoring.stats_tracker import StatsTracker, StreamStats
from .monitoring.alert_manager import AlertManager, AlertRule, Alert
from .monitoring.metrics import DisinfoMetrics

# Sources — lazy через __getattr__ щоб не ламати при відсутніх опціональних deps
def __getattr__(name):
    if name == "DisinfoBroker":
        from .core.broker import DisinfoBroker
        return DisinfoBroker
    if name == "RSSSource":
        from .sources.rss import RSSSource
        return RSSSource
    if name == "TelegramSource":
        from .sources.telegram import TelegramSource
        return TelegramSource
    if name == "FileSource":
        from .sources.file_source import FileSource
        return FileSource
    if name == "KafkaSource":
        from .sources.kafka import KafkaSource
        return KafkaSource
    if name == "SQLiteStorage":
        from .storage.sqlite import SQLiteStorage
        return SQLiteStorage
    if name == "CSVStorage":
        from .storage.csv_writer import CSVStorage
        return CSVStorage
    raise AttributeError(f"module 'disinfolib' has no attribute {name!r}")


__all__ = [
    # Версія
    "__version__",

    # Моделі
    "PropagandaTechnique",
    "get_technique_label",
    "AnalysisResult",
    "StreamResult",
    "RawMessage",

    # Конфіг
    "DisinfoConfig",

    # Аналіз
    "TextAnalyzer",
    "BaseDetector",
    "DetectorResult",
    "RuleBasedDetector",
    "EnsembleAnalyzer",
    "PatternLoader",

    # Утиліти
    "configure_logging",

    # Core
    "DisinfoBroker",
    "EventBus",

    # Storage
    "BaseStorage",
    "InMemoryStorage",
    "SQLiteStorage",
    "CSVStorage",

    # Monitoring
    "StatsTracker",
    "StreamStats",
    "AlertManager",
    "AlertRule",
    "Alert",
    "DisinfoMetrics",

    # Lazy-імпорти (доступні через __getattr__)
    "RSSSource",
    "TelegramSource",
    "KafkaSource",
    "FileSource",
    "SQLiteStorage",
    "CSVStorage",
]
