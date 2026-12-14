"""
Сховища результатів аналізу disinfolib.

Доступні сховища:
    InMemoryStorage  — у пам'яті (тести, debug)
    SQLiteStorage    — SQLite файл (продакшн, аудит)
    CSVStorage       — CSV файл (Excel, аналітика)

Кастомне сховище:
    class MyStorage(BaseStorage):
        def save(self, result: StreamResult) -> None:
            my_db.insert(result.to_dict())

    broker.add_storage(MyStorage())
"""

from disinfolib.storage.base import BaseStorage
from disinfolib.storage.memory import InMemoryStorage
from disinfolib.storage.sqlite import SQLiteStorage
from disinfolib.storage.csv_writer import CSVStorage

__all__ = [
    "BaseStorage",
    "InMemoryStorage",
    "SQLiteStorage",
    "CSVStorage",
]
