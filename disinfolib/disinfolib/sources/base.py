"""
Базовий абстрактний клас для джерел даних.

Всі джерела (RSS, Telegram, Kafka, FileSource) мають успадковуватись
від BaseSource і реалізовувати метод __iter__ (або __aiter__ для async).
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import AsyncIterator, Iterator, Optional

from disinfolib.models.message import RawMessage

logger = logging.getLogger(__name__)


class BaseSource(ABC):
    """
    Абстрактний базовий клас для джерел даних.

    Кожне джерело — це ітерабельний об'єкт, що видає RawMessage.

    Синхронне використання:
        source = RSSSource(urls=["https://example.com/rss"])
        for message in source:
            process(message)

    Асинхронне використання:
        async for message in source:
            await process(message)

    Один і той самий source може бути відкритий лише в одному потоці
    одночасно. При необхідності — створіть новий екземпляр.
    """

    #: Тип джерела (перевизначається в підкласах)
    source_type: str = "base"

    def __init__(self, source_id: str = "", source_name: str = "") -> None:
        """
        Ініціалізація базового джерела.

        Args:
            source_id:   Унікальний ідентифікатор джерела ("rss_pravda").
            source_name: Людська назва джерела ("Українська правда").
        """
        self.source_id = source_id or self.source_type
        self.source_name = source_name or source_id or self.source_type
        self.logger = logging.getLogger(
            f"{__name__}.{self.__class__.__name__}"
        )
        self._closed = False

    # ------------------------------------------------------------------ #
    # Синхронний API (обов'язковий)                                        #
    # ------------------------------------------------------------------ #

    @abstractmethod
    def __iter__(self) -> Iterator[RawMessage]:
        """
        Синхронний ітератор повідомлень.

        Повинен бути генератором (yield RawMessage) або повертати будь-який
        об'єкт, що реалізує Iterator[RawMessage].

        Для нескінченних джерел (RSS polling, Telegram real-time) — цикл
        while True з паузами. Зупинка — через виняток StopIteration або
        self.close().
        """
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Асинхронний API (необов'язковий — за замовчуванням через sync)        #
    # ------------------------------------------------------------------ #

    async def __aiter__(self) -> AsyncIterator[RawMessage]:
        """
        Асинхронний ітератор повідомлень.

        За замовчуванням просто обгортає синхронний __iter__.
        Підкласи можуть перевизначити для справжнього async I/O.
        """
        for message in self:
            yield message

    # ------------------------------------------------------------------ #
    # Lifecycle                                                            #
    # ------------------------------------------------------------------ #

    def close(self) -> None:
        """
        Закриває джерело і звільняє ресурси.

        Підкласи мають викликати super().close() і потім звільняти
        власні ресурси (з'єднання, файли тощо).
        """
        self._closed = True
        self.logger.debug("Джерело %s закрито.", self.source_id)

    @property
    def is_closed(self) -> bool:
        """Повертає True, якщо джерело закрите."""
        return self._closed

    def __enter__(self) -> "BaseSource":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # Допоміжні методи                                                    #
    # ------------------------------------------------------------------ #

    def _make_message(self, **kwargs) -> RawMessage:
        """
        Зручний фабричний метод для створення RawMessage з полями джерела.

        Автоматично підставляє source_id, source_type, source_name,
        якщо не передані явно.
        """
        kwargs.setdefault("source_id", self.source_id)
        kwargs.setdefault("source_type", self.source_type)
        kwargs.setdefault("source_name", self.source_name)
        return RawMessage(**kwargs)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"(id={self.source_id!r}, name={self.source_name!r})"
        )
