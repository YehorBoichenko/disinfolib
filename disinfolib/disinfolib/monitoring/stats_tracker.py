"""
StatsTracker — накопичує статистику потоку в реальному часі.

Потокобезпечний — можна підключати до паралельних потоків.

Метрики:
- total_processed:       загальна кількість оброблених повідомлень
- disinformation_count:  кількість виявлень
- disinformation_rate:   частка 0.0–1.0
- by_source:             по джерелах
- by_technique:          по техніках пропаганди
- by_language:           по мовах
- avg_score:             середній score
- top_markers:           найчастіші маркери
- hourly_breakdown:      кількість по годинах (UTC)
- rate_last_N:           частка за останні N результатів (sliding window)
"""

from __future__ import annotations

import threading
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

from disinfolib.models.result import StreamResult


class SourceStats:
    """Статистика по одному джерелу."""

    __slots__ = ("total", "disinformation", "avg_score")

    def __init__(self) -> None:
        self.total: int = 0
        self.disinformation: int = 0
        self.avg_score: float = 0.0

    def update(self, result: StreamResult) -> None:
        n = self.total
        self.avg_score = (self.avg_score * n + result.score) / (n + 1)
        self.total += 1
        if result.is_disinformation:
            self.disinformation += 1

    @property
    def rate(self) -> float:
        return round(self.disinformation / self.total, 4) if self.total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "disinformation": self.disinformation,
            "rate": self.rate,
            "avg_score": round(self.avg_score, 4),
        }


class StreamStats:
    """Знімок статистики у момент часу."""

    def __init__(
        self,
        total_processed: int,
        disinformation_count: int,
        avg_score: float,
        by_source: Dict[str, Dict],
        by_technique: Dict[str, int],
        by_language: Dict[str, int],
        top_markers: List[Tuple[str, int]],
        hourly_breakdown: Dict[str, int],
        rate_last_100: float,
    ) -> None:
        self.total_processed = total_processed
        self.disinformation_count = disinformation_count
        self.disinformation_rate = (
            round(disinformation_count / total_processed, 4)
            if total_processed > 0 else 0.0
        )
        self.avg_score = round(avg_score, 4)
        self.by_source = by_source
        self.by_technique = by_technique
        self.by_language = by_language
        self.top_markers = top_markers
        self.hourly_breakdown = hourly_breakdown
        self.rate_last_100 = rate_last_100

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_processed": self.total_processed,
            "disinformation_count": self.disinformation_count,
            "disinformation_rate": self.disinformation_rate,
            "avg_score": self.avg_score,
            "by_source": self.by_source,
            "by_technique": self.by_technique,
            "by_language": self.by_language,
            "top_markers": self.top_markers,
            "hourly_breakdown": self.hourly_breakdown,
            "rate_last_100": self.rate_last_100,
        }

    def __repr__(self) -> str:
        return (
            f"StreamStats(total={self.total_processed}, "
            f"dis={self.disinformation_count}, "
            f"rate={self.disinformation_rate:.3f})"
        )


class StatsTracker:
    """
    Накопичує статистику потоку в реальному часі.

    Використання:
        tracker = StatsTracker()
        broker.add_monitor(tracker)

        # Після обробки кількох повідомлень:
        stats = tracker.get_stats()
        print(f"Оброблено: {stats.total_processed}")
        print(f"Дезінформація: {stats.disinformation_rate:.1%}")
        print(f"Топ техніки: {stats.by_technique}")
    """

    def __init__(self, sliding_window: int = 100) -> None:
        """
        Args:
            sliding_window: Розмір sliding window для rate_last_N.
        """
        self._lock = threading.Lock()
        self._sliding_window = sliding_window

        # Основні лічильники
        self._total: int = 0
        self._dis_count: int = 0
        self._score_sum: float = 0.0

        # По категоріях
        self._by_source: Dict[str, SourceStats] = {}
        self._by_technique: Counter = Counter()
        self._by_language: Counter = Counter()
        self._marker_counter: Counter = Counter()

        # По годинах (UTC, ключ = "YYYY-MM-DD HH")
        self._hourly: Counter = Counter()

        # Sliding window (deque з bool: True = дезінформація)
        self._window: Deque[bool] = deque(maxlen=sliding_window)

    # ------------------------------------------------------------------ #
    # Оновлення                                                            #
    # ------------------------------------------------------------------ #

    def track(self, result: StreamResult) -> None:
        """
        Оновлює статистику на основі нового StreamResult.

        Потокобезпечний метод — можна викликати з кількох потоків.
        """
        with self._lock:
            self._total += 1
            self._score_sum += result.score

            if result.is_disinformation:
                self._dis_count += 1

            # Джерело
            src_id = result.source_id or "unknown"
            if src_id not in self._by_source:
                self._by_source[src_id] = SourceStats()
            self._by_source[src_id].update(result)

            # Техніки та маркери
            if result.result:
                for tech in result.result.technique_names:
                    self._by_technique[tech] += 1
                for marker in result.result.found_markers:
                    self._marker_counter[marker] += 1
                lang = result.result.language
                self._by_language[lang] += 1

            # Годинний зріз
            hour_key = datetime.now(timezone.utc).strftime("%Y-%m-%d %H")
            self._hourly[hour_key] += 1

            # Sliding window
            self._window.append(result.is_disinformation)

    # ------------------------------------------------------------------ #
    # Отримання статистики                                                 #
    # ------------------------------------------------------------------ #

    def get_stats(self) -> StreamStats:
        """
        Повертає знімок поточної статистики.

        Returns:
            StreamStats з усіма накопиченими метриками.
        """
        with self._lock:
            total = self._total
            dis_count = self._dis_count
            avg_score = self._score_sum / total if total > 0 else 0.0
            by_source = {k: v.to_dict() for k, v in self._by_source.items()}
            by_technique = dict(self._by_technique.most_common())
            by_language = dict(self._by_language.most_common())
            top_markers = self._marker_counter.most_common(20)
            hourly = dict(self._hourly)

            # Rate за sliding window
            window = list(self._window)
            rate_last = (
                round(sum(window) / len(window), 4) if window else 0.0
            )

        return StreamStats(
            total_processed=total,
            disinformation_count=dis_count,
            avg_score=avg_score,
            by_source=by_source,
            by_technique=by_technique,
            by_language=by_language,
            top_markers=top_markers,
            hourly_breakdown=hourly,
            rate_last_100=rate_last,
        )

    def reset(self) -> None:
        """Скидає всю накопичену статистику."""
        with self._lock:
            self._total = 0
            self._dis_count = 0
            self._score_sum = 0.0
            self._by_source.clear()
            self._by_technique.clear()
            self._by_language.clear()
            self._marker_counter.clear()
            self._hourly.clear()
            self._window.clear()

    @property
    def total(self) -> int:
        """Кількість оброблених повідомлень."""
        return self._total

    @property
    def disinformation_count(self) -> int:
        """Кількість виявлень."""
        return self._dis_count

    @property
    def disinformation_rate(self) -> float:
        """Поточна частка дезінформації."""
        return round(self._dis_count / self._total, 4) if self._total > 0 else 0.0

    def __repr__(self) -> str:
        return (
            f"StatsTracker(total={self._total}, "
            f"dis={self._dis_count}, "
            f"rate={self.disinformation_rate:.3f})"
        )
