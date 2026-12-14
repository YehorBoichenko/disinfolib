"""
BaseStorage — абстрактний базовий клас для сховищ результатів.

Всі сховища (SQLite, CSV, InMemory) успадковуються від BaseStorage
і реалізують метод save().
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from disinfolib.models.result import StreamResult

logger = logging.getLogger(__name__)


class BaseStorage(ABC):
    """
    Абстрактний базовий клас для сховищ результатів аналізу.

    Кожне сховище реалізує save() і, опціонально, query() та stats().

    Використання:
        storage = SQLiteStorage("results.db")
        broker.add_storage(storage)

        # або напряму:
        storage.save(stream_result)
    """

    def __init__(self) -> None:
        self.logger = logging.getLogger(
            f"{__name__}.{self.__class__.__name__}"
        )
        self._closed = False

    # ------------------------------------------------------------------ #
    # Обов'язковий API                                                     #
    # ------------------------------------------------------------------ #

    @abstractmethod
    def save(self, result: StreamResult) -> None:
        """
        Зберігає StreamResult.

        Реалізація повинна бути потокобезпечною.
        Виключення в save() логуються broker'ом і не зупиняють потік.

        Args:
            result: Результат аналізу для збереження.
        """
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Необов'язковий API (базові реалізації)                               #
    # ------------------------------------------------------------------ #

    def query(
        self,
        limit: int = 100,
        offset: int = 0,
        only_disinformation: bool = False,
        source_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Повертає збережені результати.

        За замовчуванням повертає порожній список.
        Підкласи можуть перевизначити для підтримки запитів.

        Args:
            limit:               Максимальна кількість записів.
            offset:              Зміщення (для пагінації).
            only_disinformation: Тільки виявлена дезінформація.
            source_id:           Фільтр по джерелу.

        Returns:
            Список словників з даними записів.
        """
        return []

    def count(self) -> int:
        """Кількість збережених записів. За замовчуванням -1 (невідомо)."""
        return -1

    def flush(self) -> None:
        """Примусово скидає буфер на диск (якщо є)."""
        pass

    def close(self) -> None:
        """Закриває з'єднання та звільняє ресурси."""
        self._closed = True
        self.logger.debug("Storage %s закрито.", self.__class__.__name__)

    @property
    def is_closed(self) -> bool:
        return self._closed

    # ------------------------------------------------------------------ #
    # Context manager                                                      #
    # ------------------------------------------------------------------ #

    def __enter__(self) -> "BaseStorage":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(closed={self._closed})"
