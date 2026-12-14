"""
StreamEngine — управляє потоком повідомлень з кількох джерел.

Відповідає за:
- Паралельне читання кількох джерел (кожне в окремому потоці)
- Буферизацію повідомлень через чергу
- Безпечну зупинку (stop_event)

StreamEngine не знає про аналіз — він просто доставляє RawMessage.
Аналіз відбувається в DisinfoBroker через AnalysisPipeline.
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Iterator, List, Optional

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)

# Sentinel для позначення кінця потоку від одного джерела
_SOURCE_DONE = object()


class StreamEngine:
    """
    Управляє потоком RawMessage з кількох джерел.

    Кожне джерело запускається в окремому daemon-потоці.
    Повідомлення надходять у спільну чергу.
    Метод stream() — генератор, що читає з черги.

    Використання:
        engine = StreamEngine(sources=[rss_source, file_source])
        for msg in engine.stream():
            result = analyzer.analyze(msg)
    """

    def __init__(
        self,
        sources: List[BaseSource],
        buffer_size: int = 100,
    ) -> None:
        """
        Ініціалізація рушія.

        Args:
            sources:     Список джерел (BaseSource).
            buffer_size: Максимальна кількість повідомлень у черзі
                         (блокує виробника якщо черга повна).
        """
        self._sources: List[BaseSource] = list(sources)
        self._buffer_size = buffer_size
        self._queue: queue.Queue = queue.Queue(maxsize=buffer_size)
        self._stop_event = threading.Event()
        self._threads: List[threading.Thread] = []
        self._active_sources = 0

    # ------------------------------------------------------------------ #
    # Синхронний API                                                       #
    # ------------------------------------------------------------------ #

    def stream(self) -> Iterator[RawMessage]:
        """
        Синхронний генератор RawMessage з усіх джерел.

        Запускає кожне джерело у власному daemon-потоці.
        Завершується коли всі джерела вичерпано або викликано stop().
        """
        if not self._sources:
            return

        self._stop_event.clear()
        self._active_sources = len(self._sources)
        self._threads = []

        for source in self._sources:
            t = threading.Thread(
                target=self._run_source,
                args=(source,),
                daemon=True,
                name=f"disinfolib-source-{source.source_id}",
            )
            t.start()
            self._threads.append(t)

        logger.debug(
            "StreamEngine: запущено %d потоків-джерел", len(self._sources)
        )

        # Читаємо з черги поки є активні джерела
        while self._active_sources > 0 or not self._queue.empty():
            if self._stop_event.is_set() and self._queue.empty():
                break

            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if item is _SOURCE_DONE:
                self._active_sources -= 1
                logger.debug(
                    "StreamEngine: джерело завершено (залишилось: %d)",
                    self._active_sources,
                )
                continue

            yield item

    def stop(self) -> None:
        """
        Сигналізує зупинку всім джерелам і потокам.

        Поточна ітерація завершується після останнього повідомлення
        у черзі або після таймауту.
        """
        self._stop_event.set()
        # Закрити всі джерела
        for source in self._sources:
            try:
                source.close()
            except Exception as exc:
                logger.debug(
                    "StreamEngine: помилка закриття джерела %s — %s",
                    source.source_id,
                    exc,
                )
        logger.debug("StreamEngine: отримано сигнал зупинки")

    def wait(self, timeout: Optional[float] = None) -> None:
        """
        Очікує завершення всіх потоків-джерел.

        Args:
            timeout: Максимальний час очікування в секундах.
                     None = чекати нескінченно.
        """
        for t in self._threads:
            t.join(timeout=timeout)

    @property
    def is_stopped(self) -> bool:
        """Чи отримано сигнал зупинки."""
        return self._stop_event.is_set()

    # ------------------------------------------------------------------ #
    # Внутрішні методи                                                     #
    # ------------------------------------------------------------------ #

    def _run_source(self, source: BaseSource) -> None:
        """
        Запускає джерело в потоці.

        Читає повідомлення і кладе у чергу.
        Після завершення кладе _SOURCE_DONE.
        """
        logger.debug("StreamEngine: потік '%s' стартував", source.source_id)
        try:
            for msg in source:
                if self._stop_event.is_set():
                    break
                # Якщо черга повна — блокуємо поки не звільниться
                # (але з перевіркою stop_event кожну секунду)
                while not self._stop_event.is_set():
                    try:
                        self._queue.put(msg, timeout=1.0)
                        break
                    except queue.Full:
                        continue

        except Exception as exc:
            logger.error(
                "StreamEngine: помилка в джерелі '%s' — %s",
                source.source_id,
                exc,
                exc_info=True,
            )
        finally:
            # Завжди повідомляємо про завершення
            try:
                self._queue.put(_SOURCE_DONE, timeout=5.0)
            except queue.Full:
                # Черга заповнена — просто зменшуємо лічильник напряму
                # (не ідеально, але рідкісна ситуація)
                self._active_sources -= 1
            logger.debug(
                "StreamEngine: потік '%s' завершено", source.source_id
            )

    def add_source(self, source: BaseSource) -> None:
        """
        Додає джерело. Можна викликати тільки до запуску stream().
        """
        self._sources.append(source)

    def __repr__(self) -> str:
        return (
            f"StreamEngine("
            f"sources={len(self._sources)}, "
            f"active={self._active_sources}, "
            f"stopped={self.is_stopped})"
        )
