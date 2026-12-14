"""
Моніторинг та алерти для disinfolib.

Доступні компоненти:
    StatsTracker   — накопичує статистику потоку в реальному часі
    AlertManager   — відправляє алерти при перевищенні порогів
    AlertRule      — правило алерту (condition + handler + cooldown)
    Alert          — об'єкт алерту, що передається в handler
    DisinfoMetrics — Prometheus-сумісні метрики

Підключення до брокера:
    tracker = StatsTracker()
    alerts  = AlertManager(tracker=tracker)
    metrics = DisinfoMetrics()

    broker.add_monitor(tracker)
    broker.add_monitor(alerts)
    broker.add_monitor(metrics)
"""

from disinfolib.monitoring.stats_tracker import StatsTracker, StreamStats, SourceStats
from disinfolib.monitoring.alert_manager import AlertManager, AlertRule, Alert
from disinfolib.monitoring.metrics import DisinfoMetrics

__all__ = [
    "StatsTracker",
    "StreamStats",
    "SourceStats",
    "AlertManager",
    "AlertRule",
    "Alert",
    "DisinfoMetrics",
]
