"""
AlertManager — відправляє алерти при перевищенні порогів.

Система правил (AlertRule):
  - condition: callable(StreamStats) → bool
  - handler:   callable(Alert) — що робити при спрацюванні
  - cooldown:  мінімальний інтервал між алертами одного правила (секунди)
  - severity:  "info" | "warning" | "critical"

AlertManager.track() викликається для кожного StreamResult.
Він оновлює внутрішній StatsTracker і перевіряє всі правила.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from disinfolib.models.result import StreamResult
from disinfolib.monitoring.stats_tracker import StatsTracker, StreamStats

logger = logging.getLogger(__name__)


# ======================================================================
# Dataclasses
# ======================================================================


@dataclass
class Alert:
    """Об'єкт алерту, що передається в handler."""

    rule_name: str
    severity: str
    message: str
    stats: StreamStats
    triggered_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    trigger_result: Optional[StreamResult] = None   # Повідомлення що викликало алерт

    def __str__(self) -> str:
        return (
            f"[{self.severity.upper()}] {self.rule_name}: {self.message} "
            f"(at {self.triggered_at.isoformat()})"
        )


@dataclass
class AlertRule:
    """
    Правило алерту.

    Args:
        name:       Унікальна назва правила.
        condition:  Функція (stats: StreamStats) → bool.
                    True = алерт спрацьовує.
        handler:    Функція (alert: Alert) → None. Викликається при алерті.
        severity:   "info" | "warning" | "critical".
        cooldown:   Мінімум секунд між двома алертами цього правила.
        message:    Шаблон повідомлення (або callable(stats) → str).
        enabled:    True = правило активне.

    Приклад:
        rule = AlertRule(
            name="high_rate",
            condition=lambda s: s.rate_last_100 > 0.40,
            handler=lambda a: send_telegram(a.message),
            severity="warning",
            cooldown=300,
        )
    """

    name: str
    condition: Callable[[StreamStats], bool]
    handler: Callable[[Alert], None]
    severity: str = "warning"
    cooldown: float = 300.0
    message: str = "Перевищено поріг дезінформації"
    enabled: bool = True


# ======================================================================
# AlertManager
# ======================================================================


class AlertManager:
    """
    Перевіряє правила та відправляє алерти.

    Потокобезпечний. Кожне правило має cooldown — алерт не повторюється
    частіше ніж раз на cooldown секунд.

    Використання:
        manager = AlertManager()

        manager.add_rule(AlertRule(
            name="high_rate",
            condition=lambda s: s.rate_last_100 > 0.30,
            handler=lambda alert: print(alert),
            severity="warning",
            cooldown=600,
        ))

        broker.add_monitor(manager)

        # Алерти зберігаються і доступні після:
        for alert in manager.history:
            print(alert)
    """

    def __init__(
        self,
        tracker: Optional[StatsTracker] = None,
        check_every: int = 10,
    ) -> None:
        """
        Ініціалізація.

        Args:
            tracker:     Зовнішній StatsTracker (якщо None — створюється новий).
            check_every: Перевіряти правила кожні N повідомлень.
                         0 = перевіряти кожного разу.
        """
        self._tracker = tracker or StatsTracker()
        self._check_every = max(0, check_every)
        self._rules: List[AlertRule] = []
        self._last_fired: Dict[str, float] = {}   # rule.name → time.monotonic()
        self._history: List[Alert] = []
        self._lock = threading.Lock()
        self._processed_count = 0

    # ------------------------------------------------------------------ #
    # Управління правилами                                                 #
    # ------------------------------------------------------------------ #

    def add_rule(self, rule: AlertRule) -> "AlertManager":
        """
        Додає правило алерту.

        Returns:
            self (для ланцюгових викликів)
        """
        with self._lock:
            self._rules.append(rule)
        logger.debug("AlertManager: додано правило '%s'", rule.name)
        return self

    def remove_rule(self, name: str) -> bool:
        """
        Видаляє правило за назвою.

        Returns:
            True якщо правило знайдено і видалено.
        """
        with self._lock:
            before = len(self._rules)
            self._rules = [r for r in self._rules if r.name != name]
            removed = len(self._rules) < before
        if removed:
            logger.debug("AlertManager: видалено правило '%s'", name)
        return removed

    def enable_rule(self, name: str, enabled: bool = True) -> None:
        """Вмикає або вимикає правило."""
        with self._lock:
            for rule in self._rules:
                if rule.name == name:
                    rule.enabled = enabled
                    break

    # ------------------------------------------------------------------ #
    # Обробка результатів                                                  #
    # ------------------------------------------------------------------ #

    def track(self, result: StreamResult) -> None:
        """
        Оновлює статистику і перевіряє правила.

        Потокобезпечний.
        """
        self._tracker.track(result)

        with self._lock:
            self._processed_count += 1
            count = self._processed_count
            rules_snapshot = list(self._rules)

        if self._check_every == 0 or count % self._check_every == 0:
            stats = self._tracker.get_stats()
            self._check_rules(rules_snapshot, stats, result)

    # ------------------------------------------------------------------ #
    # Перевірка правил                                                     #
    # ------------------------------------------------------------------ #

    def _check_rules(
        self,
        rules: List[AlertRule],
        stats: StreamStats,
        trigger_result: Optional[StreamResult],
    ) -> None:
        """Перевіряє всі активні правила і відправляє алерти."""
        now = time.monotonic()

        for rule in rules:
            if not rule.enabled:
                continue

            # Cooldown
            last = self._last_fired.get(rule.name, 0.0)
            if now - last < rule.cooldown:
                continue

            # Перевірка умови
            try:
                triggered = rule.condition(stats)
            except Exception as exc:
                logger.warning(
                    "AlertManager: помилка в condition '%s' — %s",
                    rule.name, exc
                )
                continue

            if not triggered:
                continue

            # Формуємо повідомлення
            if callable(rule.message):
                try:
                    msg = rule.message(stats)
                except Exception:
                    msg = rule.name
            else:
                msg = rule.message

            alert = Alert(
                rule_name=rule.name,
                severity=rule.severity,
                message=msg,
                stats=stats,
                trigger_result=trigger_result,
            )

            # Зберігаємо
            self._last_fired[rule.name] = now
            with self._lock:
                self._history.append(alert)

            # Відправляємо
            try:
                rule.handler(alert)
            except Exception as exc:
                logger.error(
                    "AlertManager: помилка в handler '%s' — %s",
                    rule.name, exc
                )

            logger.info(
                "AlertManager: спрацювало правило '%s' [%s]",
                rule.name, rule.severity
            )

    # ------------------------------------------------------------------ #
    # Доступ до даних                                                      #
    # ------------------------------------------------------------------ #

    @property
    def history(self) -> List[Alert]:
        """Список всіх спрацьованих алертів (snapshot)."""
        with self._lock:
            return list(self._history)

    @property
    def stats(self) -> StreamStats:
        """Поточна статистика."""
        return self._tracker.get_stats()

    def clear_history(self) -> None:
        """Очищає журнал алертів."""
        with self._lock:
            self._history.clear()

    def __repr__(self) -> str:
        return (
            f"AlertManager(rules={len(self._rules)}, "
            f"alerts={len(self._history)})"
        )
