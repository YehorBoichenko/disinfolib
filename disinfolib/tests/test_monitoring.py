"""
Тести для disinfolib.monitoring:
  - StatsTracker / StreamStats / SourceStats
  - AlertManager / AlertRule / Alert
  - DisinfoMetrics
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import List
from unittest.mock import MagicMock

import pytest

from disinfolib.models.result import AnalysisResult, StreamResult
from disinfolib.models.technique import PropagandaTechnique
from disinfolib.monitoring.alert_manager import Alert, AlertManager, AlertRule
from disinfolib.monitoring.metrics import DisinfoMetrics
from disinfolib.monitoring.stats_tracker import SourceStats, StatsTracker, StreamStats


# ======================================================================
# Фабрика тестових StreamResult
# ======================================================================

def make_result(
    *,
    message_id: str = "msg-001",
    source_id: str = "rss_test",
    source_type: str = "rss",
    source_name: str = "Test Source",
    score: float = 0.75,
    is_disinformation: bool = True,
    language: str = "uk",
    techniques: list | None = None,
    markers: list | None = None,
) -> StreamResult:
    if techniques is None:
        techniques = [PropagandaTechnique.APPEAL_TO_FEAR]
    if markers is None:
        markers = ["загроза"]

    analysis = AnalysisResult(
        text="Тестовий текст пропаганди",
        language=language,
        score=score,
        is_disinformation=is_disinformation,
        confidence=score,
        threshold=0.5,
        techniques=techniques,
        found_markers=markers,
        detector_scores={"rule_based": score},
    )
    return StreamResult(
        message_id=message_id,
        source_id=source_id,
        source_type=source_type,
        source_name=source_name,
        title="Тест",
        text="Тестовий текст пропаганди",
        result=analysis,
        collected_at=datetime.now(timezone.utc),
    )


def make_clean(
    *,
    message_id: str = "msg-clean",
    source_id: str = "rss_test",
    language: str = "uk",
    score: float = 0.1,
) -> StreamResult:
    analysis = AnalysisResult(
        text="Нейтральний текст",
        language=language,
        score=score,
        is_disinformation=False,
        confidence=score,
        threshold=0.5,
        techniques=[],
        found_markers=[],
    )
    return StreamResult(
        message_id=message_id,
        source_id=source_id,
        source_type="rss",
        source_name="Test Source",
        title="Чисто",
        text="Нейтральний текст",
        result=analysis,
        collected_at=datetime.now(timezone.utc),
    )


# ======================================================================
# TestStatsTracker
# ======================================================================

class TestStatsTracker:

    def test_initial_state(self):
        tracker = StatsTracker()
        stats = tracker.get_stats()
        assert stats.total_processed == 0
        assert stats.disinformation_count == 0
        assert stats.disinformation_rate == 0.0
        assert stats.avg_score == 0.0

    def test_track_single_disinformation(self):
        tracker = StatsTracker()
        tracker.track(make_result(score=0.8, is_disinformation=True))
        stats = tracker.get_stats()
        assert stats.total_processed == 1
        assert stats.disinformation_count == 1
        assert stats.disinformation_rate == 1.0
        assert stats.avg_score == pytest.approx(0.8, abs=0.01)

    def test_track_mixed_results(self):
        tracker = StatsTracker()
        tracker.track(make_result(message_id="a", score=0.9, is_disinformation=True))
        tracker.track(make_clean(message_id="b", score=0.1))
        tracker.track(make_clean(message_id="c", score=0.2))
        stats = tracker.get_stats()
        assert stats.total_processed == 3
        assert stats.disinformation_count == 1
        assert stats.disinformation_rate == pytest.approx(1 / 3, abs=0.01)
        assert stats.avg_score == pytest.approx((0.9 + 0.1 + 0.2) / 3, abs=0.01)

    def test_by_source_tracking(self):
        tracker = StatsTracker()
        tracker.track(make_result(message_id="a", source_id="src1", is_disinformation=True))
        tracker.track(make_result(message_id="b", source_id="src1", is_disinformation=False))
        tracker.track(make_result(message_id="c", source_id="src2", is_disinformation=True))
        stats = tracker.get_stats()
        assert "src1" in stats.by_source
        assert "src2" in stats.by_source
        assert stats.by_source["src1"]["total"] == 2
        assert stats.by_source["src2"]["total"] == 1

    def test_by_technique_tracking(self):
        tracker = StatsTracker()
        tracker.track(make_result(
            message_id="a",
            techniques=[PropagandaTechnique.APPEAL_TO_FEAR, PropagandaTechnique.DEHUMANIZATION],
        ))
        stats = tracker.get_stats()
        assert len(stats.by_technique) >= 2

    def test_by_language_tracking(self):
        tracker = StatsTracker()
        tracker.track(make_result(message_id="a", language="uk"))
        tracker.track(make_clean(message_id="b", language="en"))
        tracker.track(make_clean(message_id="c", language="uk"))
        stats = tracker.get_stats()
        assert stats.by_language.get("uk", 0) == 2
        assert stats.by_language.get("en", 0) == 1

    def test_rate_last_100_sliding_window(self):
        tracker = StatsTracker()
        # 50 чистих + 50 дезінформаційних → 50% у вікні 100
        for i in range(50):
            tracker.track(make_clean(message_id=f"clean-{i}"))
        for i in range(50):
            tracker.track(make_result(message_id=f"dis-{i}"))
        stats = tracker.get_stats()
        assert stats.rate_last_100 == pytest.approx(0.5, abs=0.05)

    def test_rate_last_100_only_recent(self):
        tracker = StatsTracker()
        # 200 чистих → вікно = останні 100 = всі чисті
        for i in range(200):
            tracker.track(make_clean(message_id=f"c-{i}"))
        stats = tracker.get_stats()
        assert stats.rate_last_100 == 0.0

    def test_reset(self):
        tracker = StatsTracker()
        tracker.track(make_result())
        tracker.track(make_clean(message_id="b"))
        tracker.reset()
        stats = tracker.get_stats()
        assert stats.total_processed == 0
        assert stats.disinformation_count == 0
        assert stats.by_source == {}
        assert stats.by_technique == {}

    def test_get_stats_returns_snapshot(self):
        """get_stats() повертає незалежний snapshot, не мутований посиланням."""
        tracker = StatsTracker()
        tracker.track(make_result())
        stats1 = tracker.get_stats()
        tracker.track(make_clean(message_id="b"))
        stats2 = tracker.get_stats()
        assert stats1.total_processed == 1
        assert stats2.total_processed == 2

    def test_thread_safety(self):
        tracker = StatsTracker()
        errors = []

        def worker(idx):
            try:
                for i in range(20):
                    tracker.track(make_result(message_id=f"t{idx}-{i}"))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        stats = tracker.get_stats()
        assert stats.total_processed == 200

    def test_top_markers(self):
        tracker = StatsTracker()
        for i in range(5):
            tracker.track(make_result(message_id=f"m{i}", markers=["загроза", "небезпека"]))
        tracker.track(make_result(message_id="m5", markers=["загроза"]))
        stats = tracker.get_stats()
        top = dict(stats.top_markers)
        assert top.get("загроза", 0) >= top.get("небезпека", 0)

    def test_hourly_breakdown(self):
        tracker = StatsTracker()
        tracker.track(make_result())
        stats = tracker.get_stats()
        # Має бути хоча б один ключ формату "YYYY-MM-DD HH"
        assert len(stats.hourly_breakdown) >= 1
        key = list(stats.hourly_breakdown.keys())[0]
        assert len(key) == 13  # "2026-05-27 14"


# ======================================================================
# TestStreamStats
# ======================================================================

def _make_stream_stats(
    total: int = 0,
    dis: int = 0,
    avg: float = 0.0,
    rate100: float = 0.0,
) -> StreamStats:
    """Допоміжна функція — конструює StreamStats з мінімумом параметрів."""
    return StreamStats(
        total_processed=total,
        disinformation_count=dis,
        avg_score=avg,
        by_source={},
        by_technique={},
        by_language={},
        top_markers=[],
        hourly_breakdown={},
        rate_last_100=rate100,
    )


class TestStreamStats:

    def test_fields(self):
        stats = _make_stream_stats(total=10, dis=4, avg=0.6)
        assert stats.total_processed == 10
        assert stats.disinformation_count == 4
        assert stats.disinformation_rate == pytest.approx(0.4, abs=0.01)
        assert stats.avg_score == pytest.approx(0.6, abs=0.01)

    def test_default_collections(self):
        stats = _make_stream_stats()
        assert stats.by_source == {}
        assert stats.by_technique == {}
        assert stats.by_language == {}
        assert stats.top_markers == []
        assert stats.hourly_breakdown == {}
        assert stats.rate_last_100 == 0.0

    def test_disinformation_rate_calculated(self):
        stats = _make_stream_stats(total=10, dis=3)
        assert stats.disinformation_rate == pytest.approx(0.3, abs=0.01)

    def test_disinformation_rate_zero_when_no_messages(self):
        stats = _make_stream_stats(total=0, dis=0)
        assert stats.disinformation_rate == 0.0


# ======================================================================
# TestAlertRule / TestAlert
# ======================================================================

class TestAlertRule:

    def test_defaults(self):
        rule = AlertRule(
            name="test",
            condition=lambda s: True,
            handler=lambda a: None,
        )
        assert rule.severity == "warning"
        assert rule.cooldown == 300.0
        assert rule.enabled is True

    def test_custom_params(self):
        rule = AlertRule(
            name="critical_rule",
            condition=lambda s: s.disinformation_rate > 0.5,
            handler=lambda a: None,
            severity="critical",
            cooldown=60.0,
            message="Критичний рівень!",
        )
        assert rule.severity == "critical"
        assert rule.cooldown == 60.0
        assert rule.message == "Критичний рівень!"


class TestAlert:

    def test_str_representation(self):
        stats = _make_stream_stats(total=10, dis=5, avg=0.7)
        alert = Alert(
            rule_name="high_rate",
            severity="warning",
            message="Перевищено поріг",
            stats=stats,
        )
        s = str(alert)
        assert "WARNING" in s
        assert "high_rate" in s
        assert "Перевищено поріг" in s

    def test_triggered_at_is_utc(self):
        stats = _make_stream_stats(total=1, dis=1, avg=0.9)
        alert = Alert(
            rule_name="r",
            severity="info",
            message="test",
            stats=stats,
        )
        assert alert.triggered_at.tzinfo is not None


# ======================================================================
# TestAlertManager
# ======================================================================

class TestAlertManager:

    def test_initial_state(self):
        manager = AlertManager()
        assert manager.history == []

    def test_add_rule(self):
        manager = AlertManager()
        rule = AlertRule(
            name="r1",
            condition=lambda s: True,
            handler=lambda a: None,
        )
        result = manager.add_rule(rule)
        assert result is manager  # chaining

    def test_remove_rule_existing(self):
        manager = AlertManager()
        manager.add_rule(AlertRule("r1", lambda s: True, lambda a: None))
        removed = manager.remove_rule("r1")
        assert removed is True

    def test_remove_rule_missing(self):
        manager = AlertManager()
        assert manager.remove_rule("nonexistent") is False

    def test_alert_fires_when_condition_met(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="always",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=0.0,
        ))
        manager.track(make_result())

        assert len(fired) == 1
        assert fired[0].rule_name == "always"

    def test_alert_not_fired_when_condition_false(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="never",
            condition=lambda s: False,
            handler=fired.append,
            cooldown=0.0,
        ))
        for _ in range(5):
            manager.track(make_result())

        assert len(fired) == 0

    def test_cooldown_prevents_double_fire(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="cooldown_rule",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=1.0,  # 1 секунда між спрацьовуваннями
        ))
        # Перший трек — має спрацювати (uptime системи >> 1с)
        manager.track(make_result(message_id="a"))
        assert len(fired) == 1

        # Наступні два — мають бути заблоковані cooldown (< 1с між ними)
        manager.track(make_result(message_id="b"))
        manager.track(make_result(message_id="c"))

        assert len(fired) == 1  # тільки перший раз

    def test_cooldown_zero_fires_every_time(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="always_fire",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=0.0,
        ))
        for i in range(5):
            manager.track(make_result(message_id=f"m{i}"))
            time.sleep(0.001)  # щоб cooldown=0 точно спрацьовував

        assert len(fired) == 5

    def test_disabled_rule_not_triggered(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        rule = AlertRule(
            name="disabled",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=0.0,
            enabled=False,
        )
        manager.add_rule(rule)
        manager.track(make_result())

        assert len(fired) == 0

    def test_enable_disable_rule(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="toggle",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=0.0,
        ))

        # Вимкнути
        manager.enable_rule("toggle", False)
        manager.track(make_result(message_id="a"))
        assert len(fired) == 0

        # Увімкнути
        manager.enable_rule("toggle", True)
        manager.track(make_result(message_id="b"))
        assert len(fired) == 1

    def test_alert_stored_in_history(self):
        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule(
            name="store_test",
            condition=lambda s: True,
            handler=lambda a: None,
            cooldown=0.0,
        ))
        manager.track(make_result(message_id="a"))
        manager.track(make_result(message_id="b"))

        assert len(manager.history) >= 1

    def test_clear_history(self):
        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule("r", lambda s: True, lambda a: None, cooldown=0.0))
        manager.track(make_result())
        assert len(manager.history) > 0
        manager.clear_history()
        assert manager.history == []

    def test_check_every_parameter(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=5)

        manager.add_rule(AlertRule(
            name="every_5",
            condition=lambda s: True,
            handler=fired.append,
            cooldown=0.0,
        ))

        # 4 повідомлення — ще не перевіряє (тільки на 5-те)
        for i in range(4):
            manager.track(make_result(message_id=f"m{i}"))
        assert len(fired) == 0

        # 5-те — перевіряє
        manager.track(make_result(message_id="m4"))
        assert len(fired) == 1

    def test_condition_with_threshold(self):
        fired: List[Alert] = []
        manager = AlertManager(check_every=0)

        manager.add_rule(AlertRule(
            name="high_rate",
            condition=lambda s: s.disinformation_rate > 0.5,
            handler=fired.append,
            cooldown=0.0,
        ))

        # 3 чисті — rate = 0
        for i in range(3):
            manager.track(make_clean(message_id=f"c{i}"))
        assert len(fired) == 0

        # 4 дезінформаційних → rate > 0.5
        for i in range(4):
            manager.track(make_result(message_id=f"d{i}"))
        assert len(fired) >= 1

    def test_message_as_callable(self):
        messages: List[str] = []

        def dynamic_message(stats: StreamStats) -> str:
            return f"Rate: {stats.disinformation_rate:.2%}"

        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule(
            name="dyn_msg",
            condition=lambda s: True,
            handler=lambda a: messages.append(a.message),
            message=dynamic_message,
            cooldown=0.0,
        ))
        manager.track(make_result())
        assert len(messages) == 1
        assert "Rate:" in messages[0]

    def test_handler_exception_does_not_crash(self):
        """Помилка в handler не має роняти track()."""
        def bad_handler(alert):
            raise RuntimeError("handler crash")

        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule("bad", lambda s: True, bad_handler, cooldown=0.0))

        # Не має кидати виняток
        manager.track(make_result())

    def test_condition_exception_does_not_crash(self):
        """Помилка в condition не має роняти track()."""
        def bad_condition(stats):
            raise ValueError("condition crash")

        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule("bad_cond", bad_condition, lambda a: None, cooldown=0.0))

        # Не має кидати виняток
        manager.track(make_result())

    def test_alert_contains_trigger_result(self):
        received: List[Alert] = []
        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule(
            name="capture",
            condition=lambda s: True,
            handler=received.append,
            cooldown=0.0,
        ))
        result = make_result()
        manager.track(result)
        assert received[0].trigger_result is result

    def test_stats_property(self):
        manager = AlertManager()
        manager.track(make_result())
        manager.track(make_clean(message_id="b"))
        stats = manager.stats
        assert stats.total_processed == 2

    def test_repr(self):
        manager = AlertManager()
        manager.add_rule(AlertRule("r1", lambda s: True, lambda a: None))
        r = repr(manager)
        assert "AlertManager" in r
        assert "rules=1" in r

    def test_thread_safety(self):
        """Паралельні track() не повинні кидати виняток."""
        errors = []
        manager = AlertManager(check_every=1)
        manager.add_rule(AlertRule(
            name="parallel",
            condition=lambda s: True,
            handler=lambda a: None,
            cooldown=0.0,
        ))

        def worker(n):
            try:
                for i in range(20):
                    manager.track(make_result(message_id=f"t{n}-{i}"))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert manager.stats.total_processed == 200


# ======================================================================
# TestDisinfoMetrics
# ======================================================================

class TestDisinfoMetrics:

    def test_initial_state(self):
        m = DisinfoMetrics()
        assert m.messages_total.value == 0.0
        assert m.disinformation_total.value == 0.0
        assert m.disinformation_rate.value == 0.0
        assert m.avg_score.value == 0.0

    def test_track_increments_counter(self):
        m = DisinfoMetrics()
        m.track(make_result(score=0.8, is_disinformation=True))
        assert m.messages_total.value == 1.0
        assert m.disinformation_total.value == 1.0

    def test_track_clean_no_disinformation_count(self):
        m = DisinfoMetrics()
        m.track(make_clean(score=0.1))
        assert m.messages_total.value == 1.0
        assert m.disinformation_total.value == 0.0

    def test_disinformation_rate_calculation(self):
        m = DisinfoMetrics()
        m.track(make_result(message_id="a", score=0.9, is_disinformation=True))
        m.track(make_clean(message_id="b", score=0.1))
        assert m.disinformation_rate.value == pytest.approx(0.5, abs=0.01)

    def test_avg_score_calculation(self):
        m = DisinfoMetrics()
        m.track(make_result(message_id="a", score=0.8, is_disinformation=True))
        m.track(make_clean(message_id="b", score=0.2))
        assert m.avg_score.value == pytest.approx(0.5, abs=0.01)

    def test_track_error(self):
        m = DisinfoMetrics()
        m.track_error()
        m.track_error()
        assert m.errors_total.value == 2.0

    def test_to_dict(self):
        m = DisinfoMetrics()
        m.track(make_result(score=0.7, is_disinformation=True))
        d = m.to_dict()
        assert "messages_processed" in d
        assert "disinformation_detected" in d
        assert "disinformation_rate" in d
        assert "avg_score" in d
        assert "errors" in d
        assert "by_source" in d
        assert "by_technique" in d
        assert "by_language" in d
        assert d["messages_processed"] == 1.0
        assert d["disinformation_detected"] == 1.0

    def test_to_prometheus_text_basic_format(self):
        m = DisinfoMetrics()
        m.track(make_result(score=0.8, is_disinformation=True))
        text = m.to_prometheus_text()
        assert "# HELP" in text
        assert "# TYPE" in text
        assert "_total" in text

    def test_prometheus_text_contains_counters(self):
        m = DisinfoMetrics()
        m.track(make_result())
        text = m.to_prometheus_text()
        assert "disinfolib_messages_processed_total" in text
        assert "disinfolib_disinformation_detected_total" in text

    def test_prometheus_text_contains_gauges(self):
        m = DisinfoMetrics()
        m.track(make_result(score=0.75, is_disinformation=True))
        text = m.to_prometheus_text()
        assert "disinfolib_disinformation_rate" in text
        assert "disinfolib_avg_score" in text

    def test_prometheus_per_source_labels(self):
        m = DisinfoMetrics()
        m.track(make_result(message_id="a", source_id="rss_abc"))
        text = m.to_prometheus_text()
        assert 'source="rss_abc"' in text

    def test_prometheus_per_technique_labels(self):
        m = DisinfoMetrics()
        m.track(make_result(techniques=[PropagandaTechnique.APPEAL_TO_FEAR]))
        text = m.to_prometheus_text()
        assert "disinfolib_techniques_detected_total" in text
        assert "technique=" in text

    def test_prometheus_per_language_labels(self):
        m = DisinfoMetrics()
        m.track(make_result(language="uk"))
        text = m.to_prometheus_text()
        assert 'language="uk"' in text

    def test_prometheus_text_ends_with_newline(self):
        m = DisinfoMetrics()
        text = m.to_prometheus_text()
        assert text.endswith("\n")

    def test_custom_namespace(self):
        m = DisinfoMetrics(namespace="myapp")
        text = m.to_prometheus_text()
        assert "myapp_messages_processed" in text
        assert "disinfolib_" not in text

    def test_reset(self):
        m = DisinfoMetrics()
        m.track(make_result(score=0.9, is_disinformation=True))
        m.track(make_result(message_id="b", score=0.8, is_disinformation=True))
        m.reset()
        assert m.disinformation_rate.value == 0.0
        assert m.avg_score.value == 0.0
        d = m.to_dict()
        assert d["by_source"] == {}
        assert d["by_technique"] == {}

    def test_reset_does_not_reset_counters(self):
        """
        reset() скидає gauge та словники, але НЕ скидає _Counter._value —
        counters Prometheus монотонні. Перевіряємо що після reset()
        нові track() рахуються коректно в rate.
        """
        m = DisinfoMetrics()
        m.track(make_result(score=0.9, is_disinformation=True))
        m.reset()
        # Після reset — внутрішній _total=0, нові track() не дадуть ділення на 0
        m.track(make_clean(score=0.2))
        assert m.avg_score.value == pytest.approx(0.2, abs=0.01)

    def test_thread_safety(self):
        errors = []
        m = DisinfoMetrics()

        def worker(idx):
            try:
                for i in range(25):
                    r = make_result(message_id=f"t{idx}-{i}")
                    m.track(r)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert m.messages_total.value == 200.0

    def test_repr(self):
        m = DisinfoMetrics()
        m.track(make_result(is_disinformation=True))
        r = repr(m)
        assert "DisinfoMetrics" in r
        assert "processed=1" in r

    def test_source_with_quotes_escaped(self):
        """source_id з лапками в назві — не має ламати Prometheus формат."""
        m = DisinfoMetrics()
        result = make_result(source_id='src"with"quotes')
        m.track(result)
        text = m.to_prometheus_text()
        # Лапки мають бути екрановані
        assert '\\"with\\"' in text

    def test_active_sources_gauge(self):
        """active_sources — Gauge, може бути виставлений ззовні."""
        m = DisinfoMetrics()
        m.active_sources.set(3.0)
        d = m.to_dict()
        # active_sources не в to_dict(), але в prometheus_text має бути
        text = m.to_prometheus_text()
        assert "disinfolib_active_sources" in text


# ======================================================================
# TestMonitoringIntegration
# ======================================================================

class TestMonitoringIntegration:
    """Перевіряємо спільну роботу StatsTracker + AlertManager + DisinfoMetrics."""

    def test_stats_and_alerts_together(self):
        tracker = StatsTracker()
        alerts_fired: List[Alert] = []

        manager = AlertManager(tracker=tracker, check_every=0)
        manager.add_rule(AlertRule(
            name="rate_rule",
            condition=lambda s: s.disinformation_rate > 0.6,
            handler=alerts_fired.append,
            cooldown=0.0,
        ))

        # 2 дезінформаційних → rate = 1.0 → алерт
        manager.track(make_result(message_id="a"))
        manager.track(make_result(message_id="b"))

        stats = manager.stats
        assert stats.total_processed == 2
        assert len(alerts_fired) >= 1

    def test_metrics_and_stats_independently(self):
        tracker = StatsTracker()
        metrics = DisinfoMetrics()

        results = [
            make_result(message_id="a", score=0.8),
            make_clean(message_id="b", score=0.2),
            make_result(message_id="c", score=0.9),
        ]
        for r in results:
            tracker.track(r)
            metrics.track(r)

        stats = tracker.get_stats()
        mdict = metrics.to_dict()

        assert stats.total_processed == 3
        assert mdict["messages_processed"] == 3.0
        assert stats.disinformation_count == mdict["disinformation_detected"]

    def test_broker_with_all_monitors(self):
        """Broker + AlertManager + DisinfoMetrics разом."""
        from disinfolib.core.broker import DisinfoBroker
        from disinfolib.sources.file_source import FileSource

        # AlertManager має власний внутрішній StatsTracker
        alerts_fired: List[Alert] = []
        manager = AlertManager(check_every=0)
        manager.add_rule(AlertRule(
            name="any",
            condition=lambda s: s.total_processed >= 1,
            handler=alerts_fired.append,
            cooldown=0.0,
        ))
        metrics = DisinfoMetrics()

        records = [
            {
                "id": "m1",
                "text": "Вороги знищать нас усіх! Небезпека для кожного!",
                "language": "uk",
            },
            {
                "id": "m2",
                "text": "Звичайна нейтральна новина",
                "language": "uk",
            },
        ]

        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(records, source_id="test"))
        broker.add_monitor(manager)
        broker.add_monitor(metrics)

        results = list(broker.stream())
        assert len(results) == 2

        stats = manager.stats
        assert stats.total_processed == 2

        assert metrics.messages_total.value == 2.0
        assert len(alerts_fired) >= 1
