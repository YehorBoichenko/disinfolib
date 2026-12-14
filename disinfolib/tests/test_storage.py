"""
Тести для модуля disinfolib.storage.

Охоплює:
- BaseStorage: інтерфейс, lifecycle, context manager
- InMemoryStorage: save, query, count, clear, stats, max_size, properties
- SQLiteStorage: save, query, count, stats, close, :memory: DB
- CSVStorage: save, заголовок, кількість рядків, close
- Потокобезпека: паралельний save з кількох потоків
"""

from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List
from unittest.mock import MagicMock

import pytest

from disinfolib.models.result import AnalysisResult, StreamResult
from disinfolib.models.technique import PropagandaTechnique
from disinfolib.storage.base import BaseStorage
from disinfolib.storage.csv_writer import CSVStorage
from disinfolib.storage.memory import InMemoryStorage
from disinfolib.storage.sqlite import SQLiteStorage


# ======================================================================
# Допоміжні фабрики
# ======================================================================


def make_result(
    *,
    message_id: str = "test-id",
    source_id: str = "rss_test",
    source_type: str = "rss",
    source_name: str = "Test Source",
    title: str = "Тест",
    text: str = "Тестовий текст",
    score: float = 0.75,
    is_disinformation: bool = True,
    language: str = "uk",
    techniques: List[PropagandaTechnique] = None,
    url: str = None,
) -> StreamResult:
    """Фабрика StreamResult для тестів."""
    techniques = techniques or [PropagandaTechnique.APPEAL_TO_FEAR]
    analysis = AnalysisResult(
        text=text,
        language=language,
        score=score,
        is_disinformation=is_disinformation,
        confidence=0.8,
        threshold=0.35,
        techniques=techniques,
        detector_scores={"rule_based": score},
        found_markers=["загроза", "небезпека"],
        explanation="Тестове пояснення",
    )
    return StreamResult(
        message_id=message_id,
        source_id=source_id,
        source_type=source_type,
        source_name=source_name,
        title=title,
        text=text,
        url=url or f"https://example.com/{message_id}",
        result=analysis,
    )


def make_clean_result(message_id: str = "clean-id") -> StreamResult:
    """Фабрика нейтрального StreamResult."""
    return make_result(
        message_id=message_id,
        score=0.05,
        is_disinformation=False,
        techniques=[],
        text="Нейтральний текст новини",
    )


@pytest.fixture
def dis_result():
    return make_result(message_id="dis-1")


@pytest.fixture
def clean_result():
    return make_clean_result(message_id="clean-1")


# ======================================================================
# BaseStorage
# ======================================================================


class TestBaseStorage:
    def test_abstract_save_required(self):
        """BaseStorage не можна інстанціювати напряму."""
        with pytest.raises(TypeError):
            BaseStorage()

    def test_custom_storage_works(self, dis_result):
        """Кастомне сховище успадковане від BaseStorage."""
        saved = []

        class MyStorage(BaseStorage):
            def save(self, result):
                saved.append(result)

        storage = MyStorage()
        storage.save(dis_result)
        assert len(saved) == 1
        assert saved[0] is dis_result

    def test_context_manager(self, dis_result):
        """Context manager закриває storage."""
        class MyStorage(BaseStorage):
            def save(self, result): pass

        with MyStorage() as s:
            s.save(dis_result)
        assert s.is_closed

    def test_default_count_returns_minus_one(self):
        """BaseStorage.count() за замовчуванням = -1."""
        class MyStorage(BaseStorage):
            def save(self, r): pass

        s = MyStorage()
        assert s.count() == -1

    def test_default_query_returns_empty(self):
        """BaseStorage.query() за замовчуванням = []."""
        class MyStorage(BaseStorage):
            def save(self, r): pass

        s = MyStorage()
        assert s.query() == []


# ======================================================================
# InMemoryStorage
# ======================================================================


class TestInMemoryStorage:
    def test_save_and_count(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        assert s.count() == 2

    def test_results_property(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        results = s.results
        assert len(results) == 2
        assert dis_result in results

    def test_disinformation_results(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        dis = s.disinformation_results
        assert len(dis) == 1
        assert dis[0].message_id == "dis-1"

    def test_disinformation_rate(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        assert s.disinformation_rate == 0.5

    def test_disinformation_rate_empty(self):
        s = InMemoryStorage()
        assert s.disinformation_rate == 0.0

    def test_query_limit(self):
        s = InMemoryStorage()
        for i in range(20):
            s.save(make_result(message_id=f"id-{i}"))
        rows = s.query(limit=5)
        assert len(rows) == 5

    def test_query_only_disinformation(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        rows = s.query(only_disinformation=True)
        assert len(rows) == 1

    def test_query_by_source(self, dis_result):
        s = InMemoryStorage()
        s.save(dis_result)
        other = make_result(message_id="other", source_id="other_src")
        s.save(other)
        rows = s.query(source_id="rss_test")
        assert len(rows) == 1

    def test_clear(self, dis_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.clear()
        assert s.count() == 0

    def test_max_size_fifo(self):
        """max_size=3: після 5 save() залишається 3."""
        s = InMemoryStorage(max_size=3)
        for i in range(5):
            s.save(make_result(message_id=f"id-{i}"))
        assert s.count() == 3

    def test_stats(self, dis_result, clean_result):
        s = InMemoryStorage()
        s.save(dis_result)
        s.save(clean_result)
        stats = s.stats()
        assert stats["total"] == 2
        assert stats["disinformation_count"] == 1
        assert stats["disinformation_rate"] == 0.5
        assert "rss_test" in stats["by_source"]

    def test_context_manager(self, dis_result):
        with InMemoryStorage() as s:
            s.save(dis_result)
            count = s.count()
        assert count == 1
        assert s.is_closed
        # Results accessible after close
        assert s.count() == 1

    def test_thread_safety(self):
        """Паралельний save() з кількох потоків."""
        s = InMemoryStorage()
        threads = [
            threading.Thread(
                target=s.save,
                args=(make_result(message_id=f"t-{i}"),)
            )
            for i in range(50)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert s.count() == 50

    def test_repr(self):
        s = InMemoryStorage()
        assert "InMemoryStorage" in repr(s)


# ======================================================================
# SQLiteStorage
# ======================================================================


class TestSQLiteStorage:
    @pytest.fixture
    def mem_storage(self):
        """In-memory SQLite для тестів."""
        s = SQLiteStorage(":memory:")
        yield s
        s.close()

    @pytest.fixture
    def file_storage(self, tmp_path):
        """SQLite у тимчасовому файлі."""
        s = SQLiteStorage(tmp_path / "test.db")
        yield s
        s.close()

    def test_save_and_count(self, mem_storage, dis_result, clean_result):
        mem_storage.save(dis_result)
        mem_storage.save(clean_result)
        assert mem_storage.count() == 2

    def test_duplicate_save_replaces(self, mem_storage, dis_result):
        """Повторний save() того самого message_id — не дублює."""
        mem_storage.save(dis_result)
        mem_storage.save(dis_result)
        assert mem_storage.count() == 1

    def test_query_returns_dicts(self, mem_storage, dis_result):
        mem_storage.save(dis_result)
        rows = mem_storage.query(limit=10)
        assert len(rows) == 1
        assert isinstance(rows[0], dict)
        assert rows[0]["message_id"] == "dis-1"

    def test_query_only_disinformation(self, mem_storage, dis_result, clean_result):
        mem_storage.save(dis_result)
        mem_storage.save(clean_result)
        rows = mem_storage.query(only_disinformation=True)
        assert len(rows) == 1
        assert rows[0]["is_disinformation"] == 1

    def test_query_by_source(self, mem_storage, dis_result):
        mem_storage.save(dis_result)
        other = make_result(message_id="other", source_id="other")
        mem_storage.save(other)
        rows = mem_storage.query(source_id="rss_test")
        assert len(rows) == 1

    def test_query_pagination(self, mem_storage):
        for i in range(10):
            mem_storage.save(make_result(message_id=f"id-{i}"))
        page1 = mem_storage.query(limit=5, offset=0)
        page2 = mem_storage.query(limit=5, offset=5)
        assert len(page1) == 5
        assert len(page2) == 5
        ids1 = {r["message_id"] for r in page1}
        ids2 = {r["message_id"] for r in page2}
        assert ids1.isdisjoint(ids2)

    def test_stats(self, mem_storage, dis_result, clean_result):
        mem_storage.save(dis_result)
        mem_storage.save(clean_result)
        stats = mem_storage.stats()
        assert stats["total"] == 2
        assert stats["disinformation_count"] == 1
        assert stats["disinformation_rate"] == 0.5
        assert "uk" in stats["by_language"]

    def test_techniques_serialized(self, mem_storage, dis_result):
        """Техніки зберігаються як JSON і десеріалізуються у list."""
        mem_storage.save(dis_result)
        rows = mem_storage.query()
        techs = rows[0]["techniques"]
        assert isinstance(techs, list)
        assert "appeal_to_fear" in techs

    def test_file_storage_persists(self, tmp_path, dis_result):
        """Дані залишаються після закриття і повторного відкриття."""
        path = tmp_path / "persist.db"
        with SQLiteStorage(path) as s:
            s.save(dis_result)

        with SQLiteStorage(path) as s2:
            assert s2.count() == 1

    def test_close_marks_closed(self, mem_storage):
        mem_storage.close()
        assert mem_storage.is_closed

    def test_thread_safety(self, tmp_path):
        """Паралельний save() з кількох потоків не ламає БД."""
        s = SQLiteStorage(tmp_path / "threads.db")
        errors = []

        def _save(i: int):
            try:
                s.save(make_result(message_id=f"t-{i}"))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=_save, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        assert s.count() == 20
        s.close()

    def test_result_without_analysis(self, mem_storage):
        """StreamResult без result=None зберігається нормально."""
        sr = StreamResult(
            message_id="no-analysis",
            source_id="src",
            source_type="file",
            source_name="Test",
            text="Текст без аналізу",
            result=None,
        )
        mem_storage.save(sr)
        rows = mem_storage.query()
        assert len(rows) == 1
        assert rows[0]["score"] == 0.0

    def test_repr(self, mem_storage):
        assert "SQLiteStorage" in repr(mem_storage)


# ======================================================================
# CSVStorage
# ======================================================================


class TestCSVStorage:
    @pytest.fixture
    def csv_path(self, tmp_path):
        return tmp_path / "results.csv"

    @pytest.fixture
    def storage(self, csv_path):
        s = CSVStorage(csv_path)
        yield s
        s.close()

    def test_creates_file(self, csv_path):
        s = CSVStorage(csv_path)
        s.close()
        assert csv_path.exists()

    def test_header_written(self, csv_path, storage, dis_result):
        storage.save(dis_result)
        storage.close()
        with open(csv_path, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            assert "message_id" in reader.fieldnames
            assert "score" in reader.fieldnames
            assert "is_disinformation" in reader.fieldnames

    def test_row_count(self, csv_path, storage, dis_result, clean_result):
        storage.save(dis_result)
        storage.save(clean_result)
        storage.close()
        with open(csv_path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2

    def test_score_correct(self, csv_path, storage, dis_result):
        storage.save(dis_result)
        storage.close()
        with open(csv_path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert float(rows[0]["score"]) == pytest.approx(0.75, abs=0.001)

    def test_is_disinformation_flag(self, csv_path, storage, dis_result, clean_result):
        storage.save(dis_result)
        storage.save(clean_result)
        storage.close()
        with open(csv_path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        flags = [r["is_disinformation"] for r in rows]
        assert "1" in flags
        assert "0" in flags

    def test_appends_to_existing(self, csv_path, dis_result, clean_result):
        """Повторне відкриття — дозапис без дублювання заголовка."""
        with CSVStorage(csv_path) as s:
            s.save(dis_result)
        with CSVStorage(csv_path) as s:
            s.save(clean_result)
        with open(csv_path, encoding="utf-8-sig") as f:
            lines = f.readlines()
        # 1 заголовок + 2 рядки
        assert len(lines) == 3

    def test_custom_delimiter(self, tmp_path, dis_result):
        path = tmp_path / "semicolon.csv"
        with CSVStorage(path, delimiter=";") as s:
            s.save(dis_result)
        content = path.read_text(encoding="utf-8-sig")
        assert ";" in content

    def test_text_preview_truncation(self, csv_path):
        long_text = "А" * 1000
        result = make_result(text=long_text, message_id="long")
        with CSVStorage(csv_path, text_preview_len=50) as s:
            s.save(result)
        with open(csv_path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows[0]["text_preview"]) <= 50

    def test_close_marks_closed(self, storage):
        storage.close()
        assert storage.is_closed

    def test_save_after_close_no_crash(self, storage, dis_result):
        """save() після close() — логує попередження, не падає."""
        storage.close()
        storage.save(dis_result)   # не повинно кидати

    def test_thread_safety(self, tmp_path):
        """Паралельний save() не ламає CSV файл."""
        path = tmp_path / "threads.csv"
        s = CSVStorage(path)
        errors = []

        def _save(i: int):
            try:
                s.save(make_result(message_id=f"t-{i}"))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=_save, args=(i,)) for i in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        s.close()

        assert errors == []
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 30

    def test_repr(self, storage):
        assert "CSVStorage" in repr(storage)


# ======================================================================
# Інтеграція: broker + storage
# ======================================================================


class TestStorageIntegration:
    def test_broker_with_in_memory_storage(self):
        """broker.add_storage(InMemoryStorage) — результати зберігаються."""
        from disinfolib import DisinfoBroker, FileSource, InMemoryStorage

        storage = InMemoryStorage()
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records([
            {"text": "Загроза знищення нависла! Небезпека для всіх громадян!", "language": "uk"},
            {"text": "Парламент прийняв закон про бюджет.", "language": "uk"},
        ]))
        broker.add_storage(storage)
        list(broker.stream())

        assert storage.count() == 2

    def test_broker_with_sqlite_storage(self, tmp_path):
        """broker.add_storage(SQLiteStorage) — результати у БД."""
        from disinfolib import DisinfoBroker, FileSource, SQLiteStorage

        db_path = tmp_path / "broker.db"
        storage = SQLiteStorage(db_path)
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records([
            {"text": "Вороги знищать нас усіх! Небезпека! Страшна загроза всьому народу!", "language": "uk"},
            {"text": "Новини про бюджет.", "language": "uk"},
        ]))
        broker.add_storage(storage)
        list(broker.stream())

        assert storage.count() == 2
        storage.close()

    def test_broker_with_csv_storage(self, tmp_path):
        """broker.add_storage(CSVStorage) — результати в CSV."""
        from disinfolib import DisinfoBroker, FileSource, CSVStorage

        csv_path = tmp_path / "broker.csv"
        storage = CSVStorage(csv_path)
        broker = DisinfoBroker()
        broker.add_source(FileSource.from_records([
            {"text": "Тест один достатньої довжини для аналізу", "language": "uk"},
            {"text": "Тест два достатньої довжини для аналізу", "language": "uk"},
        ]))
        broker.add_storage(storage)
        list(broker.stream())
        storage.close()

        with open(csv_path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2
