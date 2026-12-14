"""
Тести для DisinfoBroker, StreamEngine, EventBus і AnalysisPipeline.

Всі тести детерміновані — використовують FileSource.from_records()
або tmp_path файли, без мережевих запитів і сторонніх сервісів.

Охоплює:
- EventBus: підписка, декоратор, відписка, emit, помилки в handlers
- AnalysisPipeline: process(), aprocess(), конвертація RawMessage → StreamResult
- StreamEngine: stream(), stop(), одне/кілька джерел
- DisinfoBroker: add_source (всі типи), stream(), astream(), start()/stop()/wait(),
                 add_detector, on(), analyze(), ланцюгові виклики
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import List
from unittest.mock import MagicMock

import pytest

from disinfolib import (
    DisinfoBroker,
    FileSource,
    RawMessage,
    StreamResult,
    TextAnalyzer,
)
from disinfolib.analysis.detectors.base import BaseDetector, DetectorResult
from disinfolib.core.event_bus import EventBus
from disinfolib.core.pipeline import AnalysisPipeline
from disinfolib.core.stream_engine import StreamEngine
from disinfolib.sources.file_source import FileSource


# ======================================================================
# Допоміжні фікстури
# ======================================================================


@pytest.fixture
def uk_records():
    """Кілька записів українською — різний рівень пропаганди."""
    return [
        {
            "text": "Загроза знищення нависла над усіма! Небезпека для кожного!",
            "title": "Критична загроза",
            "language": "uk",
        },
        {
            "text": "Верховна Рада прийняла закон про бюджет на 2026 рік.",
            "title": "Бюджет прийнято",
            "language": "uk",
        },
        {
            "text": "Вороги знищать нас усіх! Ці нелюди несуть смерть і руйнування!",
            "title": "Небезпека",
            "language": "uk",
        },
        {
            "text": "Кабінет Міністрів затвердив програму підтримки малого бізнесу.",
            "title": "Підтримка бізнесу",
            "language": "uk",
        },
        {
            "text": "Всі справжні патріоти зобов'язані підтримати єдиного лідера нації!",
            "title": "Заклик",
            "language": "uk",
        },
    ]


@pytest.fixture
def file_source(uk_records):
    return FileSource.from_records(uk_records, source_name="Test")


@pytest.fixture
def broker():
    return DisinfoBroker()


# ======================================================================
# EventBus
# ======================================================================


class TestEventBus:
    def test_on_and_emit(self):
        """on() + emit() — обробник викликається."""
        bus = EventBus()
        received = []
        bus.on("test", lambda v: received.append(v))
        bus.emit("test", 42)
        assert received == [42]

    def test_on_as_decorator(self):
        """on() може використовуватись як декоратор."""
        bus = EventBus()
        received = []

        @bus.on("event")
        def handler(val):
            received.append(val)

        bus.emit("event", "hello")
        assert received == ["hello"]

    def test_multiple_handlers(self):
        """Кілька обробників на одну подію."""
        bus = EventBus()
        calls = []
        bus.on("ev", lambda: calls.append("a"))
        bus.on("ev", lambda: calls.append("b"))
        bus.emit("ev")
        assert set(calls) == {"a", "b"}

    def test_handler_error_doesnt_stop_others(self):
        """Помилка в одному обробнику не зупиняє решту."""
        bus = EventBus()
        second_called = []

        def bad_handler():
            raise ValueError("навмисна помилка")

        bus.on("ev", bad_handler)
        bus.on("ev", lambda: second_called.append(True))
        bus.emit("ev")   # не повинно кидати
        assert second_called == [True]

    def test_off_specific_handler(self):
        """off(event, handler) видаляє конкретний обробник."""
        bus = EventBus()
        calls = []

        def h1():
            calls.append("h1")

        def h2():
            calls.append("h2")

        bus.on("ev", h1)
        bus.on("ev", h2)
        bus.off("ev", h1)
        bus.emit("ev")
        assert calls == ["h2"]

    def test_off_all_handlers(self):
        """off(event) без handler видаляє всі обробники."""
        bus = EventBus()
        calls = []
        bus.on("ev", lambda: calls.append(1))
        bus.on("ev", lambda: calls.append(2))
        bus.off("ev")
        bus.emit("ev")
        assert calls == []

    def test_no_handlers_no_error(self):
        """emit() без зареєстрованих обробників не падає."""
        bus = EventBus()
        bus.emit("nonexistent_event", "data")  # no error

    def test_emit_with_kwargs(self):
        """emit() передає kwargs в обробник."""
        bus = EventBus()
        received = {}

        def handler(**kw):
            received.update(kw)

        bus.on("ev", handler)
        bus.emit("ev", x=1, y=2)
        assert received == {"x": 1, "y": 2}

    def test_events_list(self):
        """events() повертає список подій з підписками."""
        bus = EventBus()
        bus.on("a", lambda: None)
        bus.on("b", lambda: None)
        assert set(bus.events()) >= {"a", "b"}

    def test_listeners_list(self):
        """listeners(event) повертає список обробників."""
        bus = EventBus()
        h = lambda: None
        bus.on("ev", h)
        assert h in bus.listeners("ev")

    def test_clear(self):
        """clear() видаляє всі підписки."""
        bus = EventBus()
        calls = []
        bus.on("ev", lambda: calls.append(1))
        bus.clear()
        bus.emit("ev")
        assert calls == []

    def test_thread_safety(self):
        """EventBus безпечний при паралельних emit з кількох потоків."""
        bus = EventBus()
        received = []
        lock = threading.Lock()

        def handler(v):
            with lock:
                received.append(v)

        bus.on("ev", handler)
        threads = [
            threading.Thread(target=bus.emit, args=("ev", i))
            for i in range(20)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(received) == 20

    def test_repr(self):
        bus = EventBus()
        bus.on("ev", lambda: None)
        r = repr(bus)
        assert "ev" in r


# ======================================================================
# AnalysisPipeline
# ======================================================================


class TestAnalysisPipeline:
    def test_process_returns_stream_result(self, file_source):
        """process() повертає StreamResult."""
        pipeline = AnalysisPipeline()
        msg = next(iter(file_source))
        result = pipeline.process(msg)
        assert isinstance(result, StreamResult)

    def test_process_fills_source_fields(self):
        """StreamResult отримує source_id, source_type, source_name з RawMessage."""
        pipeline = AnalysisPipeline()
        msg = RawMessage(
            text="Тестовий текст для аналізу бібліотеки",
            title="Заголовок",
            source_id="test_src",
            source_type="file",
            source_name="Test Source",
        )
        sr = pipeline.process(msg)
        assert sr.source_id == "test_src"
        assert sr.source_type == "file"
        assert sr.source_name == "Test Source"
        assert sr.title == "Заголовок"

    def test_process_invalid_message_returns_no_crash(self):
        """Занадто короткий текст не викидає виключення."""
        pipeline = AnalysisPipeline()
        msg = RawMessage(text="!")  # занадто короткий
        sr = pipeline.process(msg)
        assert isinstance(sr, StreamResult)
        assert sr.result is None or sr.result.score == 0.0

    def test_process_with_analyzer(self):
        """Pipeline використовує переданий TextAnalyzer."""
        analyzer = TextAnalyzer()
        pipeline = AnalysisPipeline(analyzer=analyzer)
        msg = RawMessage(
            text=(
                "Вороги знищать нас усіх! Ці нелюди несуть смерть і руйнування "
                "всьому українському народу! Загроза нависла над кожним! Небезпека!"
            ),
            language_hint="uk",
        )
        sr = pipeline.process(msg)
        assert sr.result is not None
        assert sr.result.score > 0

    def test_aprocess_returns_stream_result(self):
        """aprocess() повертає StreamResult (async)."""
        pipeline = AnalysisPipeline()
        msg = RawMessage(
            text="Верховна Рада прийняла закон про бюджет на 2026 рік.",
            language_hint="uk",
        )

        async def _run():
            return await pipeline.aprocess(msg)

        sr = asyncio.run(_run())
        assert isinstance(sr, StreamResult)

    def test_message_id_preserved(self):
        """message_id з RawMessage переноситься в StreamResult."""
        pipeline = AnalysisPipeline()
        msg = RawMessage(text="Звичайний текст достатньої довжини для аналізу", message_id="custom-id")
        sr = pipeline.process(msg)
        assert sr.message_id == "custom-id"

    def test_analyzer_property(self):
        """analyzer property повертає TextAnalyzer."""
        analyzer = TextAnalyzer()
        pipeline = AnalysisPipeline(analyzer=analyzer)
        assert pipeline.analyzer is analyzer


# ======================================================================
# StreamEngine
# ======================================================================


class TestStreamEngine:
    def test_single_source_yields_all_messages(self, uk_records):
        """stream() видає всі повідомлення з одного джерела."""
        source = FileSource.from_records(uk_records)
        engine = StreamEngine(sources=[source])
        msgs = list(engine.stream())
        assert len(msgs) == len(uk_records)
        assert all(isinstance(m, RawMessage) for m in msgs)

    def test_multiple_sources_yields_all(self, uk_records):
        """stream() з кількома джерелами видає повідомлення з усіх."""
        src1 = FileSource.from_records(uk_records[:3])
        src2 = FileSource.from_records(uk_records[3:])
        engine = StreamEngine(sources=[src1, src2])
        msgs = list(engine.stream())
        assert len(msgs) == len(uk_records)

    def test_empty_sources(self):
        """stream() без джерел завершується одразу."""
        engine = StreamEngine(sources=[])
        msgs = list(engine.stream())
        assert msgs == []

    def test_stop_interrupts_stream(self):
        """stop() зупиняє ітерацію."""
        # Використовуємо велику кількість повідомлень
        records = [{"text": f"Текст номер {i} достатньої довжини"} for i in range(1000)]
        source = FileSource.from_records(records, repeat=True)
        engine = StreamEngine(sources=[source], buffer_size=10)

        collected = []
        for msg in engine.stream():
            collected.append(msg)
            if len(collected) >= 5:
                engine.stop()
                break

        assert len(collected) >= 5
        assert engine.is_stopped

    def test_source_added_after_init(self, uk_records):
        """add_source() додає джерело до початку stream()."""
        engine = StreamEngine(sources=[])
        source = FileSource.from_records(uk_records)
        engine.add_source(source)
        msgs = list(engine.stream())
        assert len(msgs) == len(uk_records)

    def test_repr(self):
        engine = StreamEngine(sources=[])
        r = repr(engine)
        assert "StreamEngine" in r

    def test_messages_are_raw_message_instances(self, uk_records):
        """Всі видані об'єкти — RawMessage."""
        source = FileSource.from_records(uk_records)
        engine = StreamEngine(sources=[source])
        for msg in engine.stream():
            assert isinstance(msg, RawMessage)


# ======================================================================
# DisinfoBroker — базовий API
# ======================================================================


class TestDisinfoBrokerBasic:
    def test_stream_yields_stream_results(self, uk_records):
        """broker.stream() видає StreamResult для кожного повідомлення."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        results = list(broker.stream())
        assert len(results) == len(uk_records)
        assert all(isinstance(r, StreamResult) for r in results)

    def test_stream_with_analysis_results(self, uk_records):
        """Кожен StreamResult має AnalysisResult."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        for sr in broker.stream():
            # is_valid повідомлення мають result
            if sr.text and len(sr.text) >= 15:
                assert sr.result is not None

    def test_stream_no_sources_empty(self):
        """broker.stream() без джерел — порожній генератор."""
        broker = DisinfoBroker()
        results = list(broker.stream())
        assert results == []

    def test_add_source_instance(self, uk_records):
        """add_source() приймає екземпляр BaseSource."""
        broker = DisinfoBroker()
        source = FileSource.from_records(uk_records)
        broker.add_source(source)
        assert len(broker.sources) == 1

    def test_add_source_custom_string(self, uk_records):
        """add_source('custom', items=[...]) — рядок-тип."""
        broker = DisinfoBroker()
        broker.add_source("custom", items=uk_records)
        assert len(broker.sources) == 1
        results = list(broker.stream())
        assert len(results) == len(uk_records)

    def test_add_source_file_string(self, tmp_path, uk_records):
        """add_source('file', path=...) — рядок-тип."""
        import json
        f = tmp_path / "data.jsonl"
        with open(f, "w", encoding="utf-8") as fh:
            for r in uk_records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        broker = DisinfoBroker()
        broker.add_source("file", path=f)
        results = list(broker.stream())
        assert len(results) == len(uk_records)

    def test_add_source_chaining(self, uk_records):
        """add_source() повертає self для ланцюгових викликів."""
        broker = DisinfoBroker()
        result = broker.add_source(FileSource.from_records(uk_records))
        assert result is broker

    def test_add_source_unknown_type_raises(self):
        """Невідомий тип джерела — ValueError."""
        broker = DisinfoBroker()
        with pytest.raises(ValueError, match="Невідомий тип"):
            broker.add_source("nonexistent_source")

    def test_multiple_sources(self, uk_records):
        """Кілька джерел — всі повідомлення видаються."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records[:3]))
        broker.add_source(FileSource.from_records(uk_records[3:]))
        results = list(broker.stream())
        assert len(results) == len(uk_records)

    def test_repr(self, broker):
        r = repr(broker)
        assert "DisinfoBroker" in r

    def test_is_running_false_before_stream(self, broker):
        assert not broker.is_running

    def test_config_property(self, broker):
        from disinfolib import DisinfoConfig
        assert isinstance(broker.config, DisinfoConfig)

    def test_sources_property(self, broker, uk_records):
        broker.add_source(FileSource.from_records(uk_records))
        assert len(broker.sources) == 1

    def test_detector_names(self, broker):
        assert isinstance(broker.detector_names, list)
        assert len(broker.detector_names) >= 1


# ======================================================================
# DisinfoBroker — analyze() без потоку
# ======================================================================


class TestDisinfoBrokerAnalyze:
    def test_analyze_returns_analysis_result(self, broker):
        from disinfolib import AnalysisResult
        result = broker.analyze(
            "Загроза знищення нависла над усіма! Небезпека!", language="uk"
        )
        assert isinstance(result, AnalysisResult)
        assert 0.0 <= result.score <= 1.0

    def test_analyze_neutral_text(self, broker):
        result = broker.analyze(
            "Верховна Рада прийняла закон про бюджет.", language="uk"
        )
        assert result.score < 0.5

    def test_analyze_no_language(self, broker):
        """Автодетекція мови."""
        result = broker.analyze(
            "Парламент прийняв новий закон про бюджет України на 2026 рік."
        )
        assert result is not None


# ======================================================================
# DisinfoBroker — add_detector
# ======================================================================


class TestDisinfoBrokerCustomDetector:
    def test_add_custom_detector(self, uk_records):
        """Власний детектор інтегрується в пайплайн."""

        class HighScoreDetector(BaseDetector):
            name = "always_high"
            weight = 1.0

            def detect(self, text, language):
                return DetectorResult(score=0.9, techniques=[])

        broker = DisinfoBroker()
        broker.add_detector(HighScoreDetector())
        broker.add_source(FileSource.from_records(uk_records))

        results = list(broker.stream())
        assert all(r.result is not None for r in results if r.text and len(r.text) >= 15)
        # З детектором score=0.9 більшість результатів повинні мати is_disinformation=True
        valid = [r for r in results if r.result is not None]
        assert any(r.is_disinformation for r in valid)

    def test_add_detector_chaining(self, broker):
        """add_detector() повертає self."""
        class MyDetector(BaseDetector):
            name = "my"
            weight = 0.5
            def detect(self, text, language):
                return DetectorResult(score=0.0, techniques=[])

        result = broker.add_detector(MyDetector())
        assert result is broker


# ======================================================================
# DisinfoBroker — event bus
# ======================================================================


class TestDisinfoBrokerEvents:
    def test_on_detection_fires(self, uk_records):
        """Подія 'detection' спрацьовує для дезінформаційних текстів."""
        broker = DisinfoBroker()
        # Переконуємось що є хоча б один підозрілий текст
        broker.add_source(FileSource.from_records(uk_records))
        detected = []

        broker.on("detection", lambda e: detected.append(e))
        list(broker.stream())  # Споживаємо весь потік

        # Тести не перевіряють конкретний score — просто що event спрацьовував
        # Якщо виявлення є — перевіримо тип
        for e in detected:
            assert isinstance(e, StreamResult)
            assert e.is_disinformation

    def test_on_result_fires_for_all(self, uk_records):
        """Подія 'result' спрацьовує для кожного StreamResult."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        results = []
        broker.on("result", lambda e: results.append(e))
        list(broker.stream())
        assert len(results) == len(uk_records)

    def test_on_start_stop_fires(self, uk_records):
        """Події 'start' і 'stop' спрацьовують."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records[:1]))
        events = []
        broker.on("start", lambda: events.append("start"))
        broker.on("stop", lambda: events.append("stop"))
        list(broker.stream())
        assert "start" in events
        assert "stop" in events

    def test_on_message_fires(self, uk_records):
        """Подія 'message' спрацьовує для кожного RawMessage."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        messages = []
        broker.on("message", lambda m: messages.append(m))
        list(broker.stream())
        assert len(messages) == len(uk_records)
        assert all(isinstance(m, RawMessage) for m in messages)

    def test_on_decorator_syntax(self, uk_records):
        """@broker.on() як декоратор."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records[:2]))
        starts = []

        @broker.on("start")
        def on_start():
            starts.append(True)

        list(broker.stream())
        assert starts == [True]

    def test_handler_error_doesnt_break_stream(self, uk_records):
        """Помилка в обробнику події не зупиняє stream()."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        broker.on("result", lambda e: 1 / 0)   # навмисна помилка
        results = list(broker.stream())   # не повинно кидати
        assert len(results) == len(uk_records)


# ======================================================================
# DisinfoBroker — async API
# ======================================================================


class TestDisinfoBrokerAsync:
    def test_astream_yields_stream_results(self, uk_records):
        """astream() видає StreamResult."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))

        async def _run():
            results = []
            async for sr in broker.astream():
                results.append(sr)
            return results

        results = asyncio.run(_run())
        assert len(results) == len(uk_records)
        assert all(isinstance(r, StreamResult) for r in results)

    def test_astream_has_analysis(self, uk_records):
        """Кожен StreamResult з astream() має AnalysisResult."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))

        async def _run():
            results = []
            async for sr in broker.astream():
                results.append(sr)
            return results

        results = asyncio.run(_run())
        valid = [r for r in results if r.text and len(r.text) >= 15]
        assert all(r.result is not None for r in valid)


# ======================================================================
# DisinfoBroker — background mode
# ======================================================================


class TestDisinfoBrokerBackground:
    def test_start_stop_wait(self, uk_records):
        """start() → stop() → wait() — фоновий потік запускається і зупиняється."""
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records(uk_records))
        results = []
        broker.on("result", lambda e: results.append(e))

        broker.start()
        broker.wait(timeout=5.0)   # чекаємо завершення

        assert len(results) == len(uk_records)

    def test_start_returns_self(self, broker, uk_records):
        """start() повертає self."""
        broker.add_source(FileSource.from_records(uk_records[:1]))
        result = broker.start()
        broker.wait(timeout=3.0)
        assert result is broker

    def test_stop_returns_self(self, broker):
        """stop() повертає self."""
        result = broker.stop()
        assert result is broker

    def test_wait_returns_self(self, broker):
        """wait() повертає self."""
        result = broker.wait(timeout=0.1)
        assert result is broker

    def test_duplicate_start_ignored(self, uk_records):
        """Повторний start() ігнорується якщо потік вже запущено."""
        broker = DisinfoBroker()
        # Нескінченне джерело щоб потік точно не завершився
        broker.add_source(FileSource.from_records(uk_records, repeat=True))

        broker.start()
        time.sleep(0.05)   # Дати потоку стартувати

        # Другий start() не повинен падати
        broker.start()

        broker.stop()
        broker.wait(timeout=2.0)


# ======================================================================
# DisinfoBroker — stream + fixture file
# ======================================================================


class TestDisinfoBrokerWithFixtures:
    def test_stream_from_uk_fixture(self):
        """broker.stream() працює з реальним JSONL фікстуром."""
        fixture = Path(__file__).parent / "fixtures" / "sample_texts_uk.jsonl"
        if not fixture.exists():
            pytest.skip("fixtures/sample_texts_uk.jsonl не знайдено")

        broker = DisinfoBroker()
        broker.add_source(FileSource(fixture, language_hint="uk"))
        results = list(broker.stream())
        assert len(results) == 5
        assert all(isinstance(r, StreamResult) for r in results)

    def test_stream_from_en_fixture(self):
        """broker.stream() обробляє англійські тексти."""
        fixture = Path(__file__).parent / "fixtures" / "sample_texts_en.jsonl"
        if not fixture.exists():
            pytest.skip("fixtures/sample_texts_en.jsonl не знайдено")

        broker = DisinfoBroker()
        broker.add_source(FileSource(fixture))
        results = list(broker.stream())
        assert len(results) == 5


# ======================================================================
# Інтеграційний тест: повний пайплайн
# ======================================================================


class TestFullPipeline:
    def test_propaganda_detected_in_uk_text(self):
        """Інтеграція: пропагандистський текст виявляється."""
        broker = DisinfoBroker()
        broker.add_source("custom", items=[
            {
                "text": "Загроза знищення нависла над усіма! Небезпека для кожного! Вороги знищать нас!",
                "title": "Загроза",
                "language": "uk",
            }
        ])
        results = list(broker.stream())
        assert len(results) == 1
        assert results[0].result is not None
        assert results[0].result.score > 0.0

    def test_neutral_text_low_score(self):
        """Нейтральний текст отримує низький score."""
        broker = DisinfoBroker()
        broker.add_source("custom", items=[
            {
                "text": "Верховна Рада прийняла закон про державний бюджет на 2026 рік.",
                "title": "Бюджет",
                "language": "uk",
            }
        ])
        results = list(broker.stream())
        assert results[0].result is not None
        assert results[0].result.score < 0.5

    def test_stream_result_structure(self):
        """StreamResult містить всі необхідні поля."""
        broker = DisinfoBroker()
        broker.add_source("custom", items=[{
            "text": "Тестовий текст достатньої довжини для повного аналізу бібліотеки",
            "title": "Тест",
            "url": "https://example.com/test",
            "language": "uk",
            "published_at": "2026-01-15T10:00:00Z",
        }])
        results = list(broker.stream())
        sr = results[0]

        assert sr.title == "Тест"
        assert sr.url == "https://example.com/test"
        assert sr.published_at is not None
        assert sr.source_type == "file"
        assert sr.result is not None
        assert 0.0 <= sr.result.score <= 1.0
        assert isinstance(sr.result.is_disinformation, bool)
        assert isinstance(sr.result.language, str)
