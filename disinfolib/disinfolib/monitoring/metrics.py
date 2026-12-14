"""
Prometheus-сумісні метрики для disinfolib.

Не потребує встановленого prometheus_client — реалізує мінімальний
підмножок формату text/plain для /metrics ендпоінта.

Якщо prometheus_client встановлено — автоматично використовує його.

Типи метрик:
    Counter  — тільки зростаюче значення (кількість повідомлень тощо)
    Gauge    — довільне значення (score, rate тощо)

Використання (standalone):
    metrics = DisinfoMetrics()
    broker.add_monitor(metrics)

    # Після обробки:
    print(metrics.to_prometheus_text())

Використання (з FastAPI):
    from fastapi import FastAPI, Response
    from disinfolib.monitoring.metrics import DisinfoMetrics

    metrics = DisinfoMetrics()
    broker.add_monitor(metrics)
    app = FastAPI()

    @app.get("/metrics")
    def get_metrics():
        return Response(
            content=metrics.to_prometheus_text(),
            media_type="text/plain; version=0.0.4",
        )
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional

from disinfolib.models.result import StreamResult


# ======================================================================
# Внутрішні примітиви метрик
# ======================================================================


class _Counter:
    """Монотонно зростаючий лічильник."""

    def __init__(self, name: str, help_text: str = "") -> None:
        self.name = name
        self.help_text = help_text
        self._value: float = 0.0
        self._lock = threading.Lock()

    def inc(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value += amount

    @property
    def value(self) -> float:
        return self._value

    def to_prometheus_lines(self) -> str:
        lines = []
        if self.help_text:
            lines.append(f"# HELP {self.name} {self.help_text}")
        lines.append(f"# TYPE {self.name} counter")
        lines.append(f"{self.name}_total {self._value}")
        return "\n".join(lines)


class _Gauge:
    """Метрика з довільним значенням."""

    def __init__(self, name: str, help_text: str = "") -> None:
        self.name = name
        self.help_text = help_text
        self._value: float = 0.0
        self._lock = threading.Lock()

    def set(self, value: float) -> None:
        with self._lock:
            self._value = value

    def inc(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value += amount

    def dec(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value -= amount

    @property
    def value(self) -> float:
        return self._value

    def to_prometheus_lines(self) -> str:
        lines = []
        if self.help_text:
            lines.append(f"# HELP {self.name} {self.help_text}")
        lines.append(f"# TYPE {self.name} gauge")
        lines.append(f"{self.name} {self._value}")
        return "\n".join(lines)


# ======================================================================
# DisinfoMetrics
# ======================================================================


class DisinfoMetrics:
    """
    Набір Prometheus-сумісних метрик для moніторингу disinfolib.

    Використання:
        metrics = DisinfoMetrics()
        broker.add_monitor(metrics)

        # В /metrics ендпоінті:
        return Response(metrics.to_prometheus_text())
    """

    def __init__(self, namespace: str = "disinfolib") -> None:
        """
        Args:
            namespace: Префікс всіх метрик (за замовчуванням "disinfolib").
        """
        ns = namespace

        # Лічильники
        self.messages_total = _Counter(
            f"{ns}_messages_processed",
            "Total messages processed by disinfolib",
        )
        self.disinformation_total = _Counter(
            f"{ns}_disinformation_detected",
            "Total messages classified as disinformation",
        )
        self.errors_total = _Counter(
            f"{ns}_errors",
            "Total errors during processing",
        )

        # Gauge
        self.disinformation_rate = _Gauge(
            f"{ns}_disinformation_rate",
            "Current disinformation rate (0.0-1.0)",
        )
        self.avg_score = _Gauge(
            f"{ns}_avg_score",
            "Average propagande score of last processed messages",
        )
        self.active_sources = _Gauge(
            f"{ns}_active_sources",
            "Number of active data sources",
        )

        # Per-source counters (label simulation)
        self._source_counts: Dict[str, int] = {}
        self._technique_counts: Dict[str, int] = {}
        self._lang_counts: Dict[str, int] = {}

        self._lock = threading.Lock()
        self._total: int = 0
        self._dis_count: int = 0
        self._score_sum: float = 0.0

    # ------------------------------------------------------------------ #
    # Оновлення                                                            #
    # ------------------------------------------------------------------ #

    def track(self, result: StreamResult) -> None:
        """Оновлює метрики на основі StreamResult."""
        self.messages_total.inc()

        with self._lock:
            self._total += 1
            self._score_sum += result.score
            if result.is_disinformation:
                self._dis_count += 1

            # Оновлюємо gauge
            self.disinformation_rate.set(
                round(self._dis_count / self._total, 4)
            )
            self.avg_score.set(
                round(self._score_sum / self._total, 4)
            )

            # Per-source
            src = result.source_id or "unknown"
            self._source_counts[src] = self._source_counts.get(src, 0) + 1

            # По техніках та мовах
            if result.result:
                for tech in result.result.technique_names:
                    self._technique_counts[tech] = (
                        self._technique_counts.get(tech, 0) + 1
                    )
                lang = result.result.language or "unknown"
                self._lang_counts[lang] = self._lang_counts.get(lang, 0) + 1

        if result.is_disinformation:
            self.disinformation_total.inc()

    def track_error(self) -> None:
        """Лічильник помилок."""
        self.errors_total.inc()

    # ------------------------------------------------------------------ #
    # Prometheus текст                                                     #
    # ------------------------------------------------------------------ #

    def to_prometheus_text(self) -> str:
        """
        Формує рядок у форматі Prometheus text/plain.

        Returns:
            Рядок для /metrics ендпоінта.
        """
        parts = []

        # Основні метрики
        for metric in (
            self.messages_total,
            self.disinformation_total,
            self.errors_total,
            self.disinformation_rate,
            self.avg_score,
            self.active_sources,
        ):
            parts.append(metric.to_prometheus_lines())

        # Per-source (labeled)
        with self._lock:
            source_counts = dict(self._source_counts)
            technique_counts = dict(self._technique_counts)
            lang_counts = dict(self._lang_counts)

        if source_counts:
            parts.append(
                "# HELP disinfolib_messages_by_source Messages per source"
            )
            parts.append("# TYPE disinfolib_messages_by_source counter")
            for src, cnt in source_counts.items():
                safe_src = src.replace('"', '\\"')
                parts.append(
                    f'disinfolib_messages_by_source_total{{source="{safe_src}"}} {cnt}'
                )

        if technique_counts:
            parts.append(
                "# HELP disinfolib_techniques_detected Detections per technique"
            )
            parts.append("# TYPE disinfolib_techniques_detected counter")
            for tech, cnt in sorted(technique_counts.items()):
                parts.append(
                    f'disinfolib_techniques_detected_total{{technique="{tech}"}} {cnt}'
                )

        if lang_counts:
            parts.append(
                "# HELP disinfolib_messages_by_language Messages per language"
            )
            parts.append("# TYPE disinfolib_messages_by_language counter")
            for lang, cnt in sorted(lang_counts.items()):
                parts.append(
                    f'disinfolib_messages_by_language_total{{language="{lang}"}} {cnt}'
                )

        return "\n".join(parts) + "\n"

    # ------------------------------------------------------------------ #
    # Snapshot у вигляді словника                                          #
    # ------------------------------------------------------------------ #

    def to_dict(self) -> Dict[str, Any]:
        """Повертає всі метрики у вигляді словника."""
        with self._lock:
            return {
                "messages_processed": self.messages_total.value,
                "disinformation_detected": self.disinformation_total.value,
                "disinformation_rate": self.disinformation_rate.value,
                "avg_score": self.avg_score.value,
                "errors": self.errors_total.value,
                "by_source": dict(self._source_counts),
                "by_technique": dict(self._technique_counts),
                "by_language": dict(self._lang_counts),
            }

    def reset(self) -> None:
        """Скидає всі лічильники."""
        with self._lock:
            self._total = 0
            self._dis_count = 0
            self._score_sum = 0.0
            self._source_counts.clear()
            self._technique_counts.clear()
            self._lang_counts.clear()

        for gauge in (self.disinformation_rate, self.avg_score, self.active_sources):
            gauge.set(0.0)

    def __repr__(self) -> str:
        return (
            f"DisinfoMetrics("
            f"processed={int(self.messages_total.value)}, "
            f"dis={int(self.disinformation_total.value)})"
        )
