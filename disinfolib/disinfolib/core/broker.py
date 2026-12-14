"""
DisinfoBroker — головний клас бібліотеки disinfolib.

Зв'язує джерела, аналіз та події в єдиний потоковий пайплайн.

Основні патерни використання:
─────────────────────────────

1. Синхронний ітератор:

    broker = DisinfoBroker()
    broker.add_source("rss", urls=["https://example.com/rss"])

    for event in broker.stream():
        if event.is_disinformation:
            print(f"{event.title}: {event.score:.2f}")

2. Асинхронний ітератор:

    async for event in broker.astream():
        await send_alert(event)

3. Event-driven (фоновий потік):

    broker = DisinfoBroker()
    broker.add_source("rss", urls=["https://example.com/rss"])

    @broker.on("detection")
    def on_detect(event):
        print(f"Виявлено: {event.title}")

    broker.start()
    broker.wait()

4. З конфігурацією:

    config = DisinfoConfig(threshold=0.40, detectors=["rule_based", "ml"])
    broker = DisinfoBroker(config=config)
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List, Optional, Union

from typing import TYPE_CHECKING

from disinfolib.analysis.detectors.base import BaseDetector
from disinfolib.config.schema import DisinfoConfig

if TYPE_CHECKING:
    from disinfolib.analysis.text_analyzer import TextAnalyzer
from disinfolib.core.event_bus import EventBus
from disinfolib.core.pipeline import AnalysisPipeline
from disinfolib.core.stream_engine import StreamEngine
from disinfolib.models.message import RawMessage
from disinfolib.models.result import StreamResult
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)


class DisinfoBroker:
    """
    Головний клас для потокового моніторингу дезінформації.

    Приклад:
        broker = DisinfoBroker()
        broker.add_source("file", path="news.jsonl")

        for event in broker.stream():
            print(f"[{event.score:.2f}] {event.title}")
    """

    def __init__(
        self,
        config: Optional[DisinfoConfig] = None,
        analyzer: Optional["TextAnalyzer"] = None,
    ) -> None:
        """
        Ініціалізація брокера.

        Args:
            config:   Конфігурація бібліотеки. Якщо None — defaults.
            analyzer: Готовий TextAnalyzer. Якщо None — створюється
                      з config автоматично.
        """
        self._config = config or DisinfoConfig()
        self._pipeline = AnalysisPipeline(analyzer=analyzer, config=self._config)
        self._event_bus = EventBus()

        self._sources: List[BaseSource] = []
        self._storages: List[Any] = []    # BaseStorage — Phase 5
        self._monitors: List[Any] = []    # BaseMonitor — Phase 5

        self._bg_thread: Optional[threading.Thread] = None
        self._engine: Optional[StreamEngine] = None
        self._running = False

        logger.debug("DisinfoBroker ініціалізовано")

    # ------------------------------------------------------------------ #
    # Додавання джерел                                                     #
    # ------------------------------------------------------------------ #

    def add_source(
        self,
        source_or_type: Union[BaseSource, str],
        **kwargs: Any,
    ) -> "DisinfoBroker":
        """
        Додає джерело до брокера.

        Підтримує два способи:

        1. Екземпляр BaseSource:
            broker.add_source(RSSSource(urls=[...]))
            broker.add_source(FileSource("news.jsonl"))

        2. Рядок-тип + параметри:
            broker.add_source("rss", urls=["https://example.com/rss"])
            broker.add_source("file", path="data.jsonl")
            broker.add_source("telegram", api_id=..., api_hash=..., channels=[...])
            broker.add_source("kafka", bootstrap_servers=["localhost:9092"], topics=["t"])
            broker.add_source("custom", items=[{"text": "..."}, ...])

        Returns:
            self (для ланцюгових викликів)
        """
        if isinstance(source_or_type, BaseSource):
            self._sources.append(source_or_type)
            logger.debug("Додано джерело: %r", source_or_type)
            return self

        source_type = source_or_type.lower()
        source = self._create_source(source_type, kwargs)
        self._sources.append(source)
        logger.debug("Створено та додано джерело типу '%s': %r", source_type, source)
        return self

    def _create_source(self, source_type: str, kwargs: dict) -> BaseSource:
        """Фабрика джерел за типом."""
        if source_type == "rss":
            from disinfolib.sources.rss import RSSSource
            return RSSSource(**kwargs)

        if source_type in ("file", "jsonl", "csv", "txt"):
            from disinfolib.sources.file_source import FileSource
            return FileSource(**kwargs)

        if source_type == "custom":
            from disinfolib.sources.file_source import FileSource
            items = kwargs.pop("items", [])
            return FileSource.from_records(items, **kwargs)

        if source_type == "telegram":
            from disinfolib.sources.telegram import TelegramSource
            return TelegramSource(**kwargs)

        if source_type == "kafka":
            from disinfolib.sources.kafka import KafkaSource
            return KafkaSource(**kwargs)

        raise ValueError(
            f"Невідомий тип джерела: {source_type!r}. "
            "Доступні: 'rss', 'file', 'custom', 'telegram', 'kafka'."
        )

    # ------------------------------------------------------------------ #
    # Додавання детекторів / storage / monitors                            #
    # ------------------------------------------------------------------ #

    def add_detector(self, detector: BaseDetector) -> "DisinfoBroker":
        """
        Додає власний детектор до TextAnalyzer.

        Args:
            detector: Екземпляр BaseDetector.

        Returns:
            self (для ланцюгових викликів)
        """
        self._pipeline.analyzer.add_detector(detector)
        logger.debug("Додано детектор: %r", detector.name)
        return self

    def add_storage(self, storage: Any) -> "DisinfoBroker":
        """
        Додає storage для збереження результатів (Phase 5).

        Args:
            storage: Екземпляр BaseStorage.

        Returns:
            self
        """
        self._storages.append(storage)
        return self

    def add_monitor(self, monitor: Any) -> "DisinfoBroker":
        """
        Додає монітор статистики/алертів (Phase 5).

        Args:
            monitor: Екземпляр StatsTracker або AlertManager.

        Returns:
            self
        """
        self._monitors.append(monitor)
        return self

    # ------------------------------------------------------------------ #
    # Підписки на події                                                    #
    # ------------------------------------------------------------------ #

    def on(
        self,
        event: str,
        handler: Optional[Callable] = None,
    ) -> Callable:
        """
        Підписатись на подію.

        Підтримуються стандартні події:
            "start"       — потік запущено
            "stop"        — потік зупинено
            "message"     — нове RawMessage (до аналізу)
            "result"      — новий StreamResult (після аналізу)
            "detection"   — виявлено дезінформацію
            "error"       — помилка в джерелі або аналізаторі

        Може використовуватись як декоратор:

            @broker.on("detection")
            def handler(event): ...

        Або напряму:

            broker.on("detection", my_handler)
        """
        return self._event_bus.on(event, handler)

    # ------------------------------------------------------------------ #
    # Синхронний потоковий API                                             #
    # ------------------------------------------------------------------ #

    def stream(self) -> Iterator[StreamResult]:
        """
        Синхронний генератор StreamResult з усіх джерел.

        Запускає кожне джерело в окремому потоці, аналізує повідомлення
        в поточному потоці і видає StreamResult по одному.

        Приклад:
            for event in broker.stream():
                if event.is_disinformation:
                    print(event.title, event.score)
        """
        if not self._sources:
            logger.warning("DisinfoBroker.stream(): немає жодного джерела")
            return

        self._running = True
        self._engine = StreamEngine(
            sources=self._sources,
            buffer_size=self._config.stream_buffer_size,
        )

        self._event_bus.emit("start")
        logger.info(
            "DisinfoBroker: стрімінг запущено (%d джерел)", len(self._sources)
        )

        try:
            for raw_msg in self._engine.stream():
                # Сповіщаємо про нове повідомлення
                self._event_bus.emit("message", raw_msg)

                # Аналіз
                try:
                    stream_result = self._pipeline.process(raw_msg)
                except Exception as exc:
                    logger.error("Broker: помилка аналізу — %s", exc)
                    self._event_bus.emit("error", exc)
                    continue

                # Збереження (Phase 5)
                self._save(stream_result)

                # Моніторинг (Phase 5)
                self._track(stream_result)

                # Сповіщення
                self._event_bus.emit("result", stream_result)
                if stream_result.is_disinformation:
                    self._event_bus.emit("detection", stream_result)

                yield stream_result

        except GeneratorExit:
            # Викликається при break або close() на генераторі
            logger.debug("DisinfoBroker: генератор закрито")
        except Exception as exc:
            logger.error("DisinfoBroker: критична помилка стрімінгу — %s", exc)
            self._event_bus.emit("error", exc)
            raise
        finally:
            self._running = False
            self._event_bus.emit("stop")
            logger.info("DisinfoBroker: стрімінг завершено")

    # ------------------------------------------------------------------ #
    # Асинхронний потоковий API                                            #
    # ------------------------------------------------------------------ #

    async def astream(self) -> AsyncIterator[StreamResult]:
        """
        Асинхронний генератор StreamResult.

        Запускає синхронний stream() у thread executor,
        щоб не блокувати event loop.

        Приклад:
            async for event in broker.astream():
                if event.is_disinformation:
                    await send_alert(event)
        """
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Optional[StreamResult]] = asyncio.Queue()

        def _producer() -> None:
            try:
                for result in self.stream():
                    asyncio.run_coroutine_threadsafe(q.put(result), loop).result(timeout=10)
            except Exception as exc:
                logger.error("astream producer error: %s", exc)
            finally:
                asyncio.run_coroutine_threadsafe(q.put(None), loop).result(timeout=10)

        producer_thread = threading.Thread(target=_producer, daemon=True)
        producer_thread.start()

        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                yield item
        finally:
            producer_thread.join(timeout=5)

    # ------------------------------------------------------------------ #
    # Фоновий режим                                                        #
    # ------------------------------------------------------------------ #

    def start(self) -> "DisinfoBroker":
        """
        Запускає stream() у фоновому потоці.

        Результати доставляються через EventBus ("result", "detection").
        Виклик start() повертає одразу — потік продовжує роботу у фоні.

        Returns:
            self (для ланцюгових викликів)
        """
        if self._bg_thread and self._bg_thread.is_alive():
            logger.warning("DisinfoBroker: фоновий потік вже запущено")
            return self

        def _run() -> None:
            for _ in self.stream():
                pass  # Результати доставляються через events

        self._bg_thread = threading.Thread(
            target=_run,
            daemon=True,
            name="disinfolib-broker",
        )
        self._bg_thread.start()
        logger.info("DisinfoBroker: фоновий потік запущено")
        return self

    def stop(self) -> "DisinfoBroker":
        """
        Зупиняє стрімінг (як фоновий, так і прямий).

        Поточне повідомлення завершить обробку, після чого ітератор
        зупиниться.

        Returns:
            self
        """
        if self._engine:
            self._engine.stop()
        self._running = False
        logger.info("DisinfoBroker: зупинка ініційована")
        return self

    def wait(self, timeout: Optional[float] = None) -> "DisinfoBroker":
        """
        Очікує завершення фонового потоку.

        Args:
            timeout: Максимальний час очікування в секундах.
                     None = чекати нескінченно.

        Returns:
            self
        """
        if self._bg_thread:
            self._bg_thread.join(timeout=timeout)
        return self

    @property
    def is_running(self) -> bool:
        """Чи активний потік стрімінгу."""
        return self._running

    # ------------------------------------------------------------------ #
    # Швидкий аналіз одного тексту (без джерел)                           #
    # ------------------------------------------------------------------ #

    def analyze(self, text: str, language: Optional[str] = None):
        """
        Аналізує один текст без потокового режиму.

        Зручна обгортка для швидкої перевірки:
            result = broker.analyze("Текст для аналізу")

        Returns:
            AnalysisResult
        """
        return self._pipeline.analyzer.analyze(text, language=language)

    # ------------------------------------------------------------------ #
    # Внутрішні методи (Phase 5)                                           #
    # ------------------------------------------------------------------ #

    def _save(self, result: StreamResult) -> None:
        """Зберігає результат у підключених storage."""
        for storage in self._storages:
            try:
                storage.save(result)
            except Exception as exc:
                logger.warning("Broker: помилка збереження — %s", exc)

    def _track(self, result: StreamResult) -> None:
        """Передає результат до моніторів."""
        for monitor in self._monitors:
            try:
                monitor.track(result)
            except Exception as exc:
                logger.warning("Broker: помилка моніторингу — %s", exc)

    # ------------------------------------------------------------------ #
    # Інтроспекція                                                         #
    # ------------------------------------------------------------------ #

    @property
    def sources(self) -> List[BaseSource]:
        """Список підключених джерел."""
        return list(self._sources)

    @property
    def detector_names(self) -> List[str]:
        """Список активних детекторів."""
        return self._pipeline.analyzer.detector_names

    @property
    def config(self) -> DisinfoConfig:
        """Поточна конфігурація."""
        return self._config

    def __repr__(self) -> str:
        return (
            f"DisinfoBroker("
            f"sources={len(self._sources)}, "
            f"detectors={self.detector_names}, "
            f"running={self._running})"
        )
