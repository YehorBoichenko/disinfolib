"""
SQLiteStorage — зберігає StreamResult у SQLite базі даних.

Особливості:
- Thread-safe: WAL-режим + thread-local connections
- Схема з індексами по score, source_id, collected_at
- Методи query() та stats() для отримання даних
- Автоматичне створення схеми при першому виклику
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Union

from disinfolib.models.result import StreamResult
from disinfolib.storage.base import BaseStorage

logger = logging.getLogger(__name__)

# -----------------------------------------------------------------------
# DDL схема
# -----------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS results (
    message_id      TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL DEFAULT '',
    source_type     TEXT NOT NULL DEFAULT '',
    source_name     TEXT NOT NULL DEFAULT '',
    title           TEXT,
    text            TEXT NOT NULL DEFAULT '',
    url             TEXT,
    author          TEXT,
    score           REAL NOT NULL DEFAULT 0.0,
    is_disinformation INTEGER NOT NULL DEFAULT 0,
    confidence      REAL NOT NULL DEFAULT 0.0,
    language        TEXT NOT NULL DEFAULT '',
    techniques      TEXT NOT NULL DEFAULT '[]',
    detector_scores TEXT NOT NULL DEFAULT '{}',
    found_markers   TEXT NOT NULL DEFAULT '[]',
    explanation     TEXT,
    published_at    TEXT,
    collected_at    TEXT NOT NULL,
    extra           TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_results_score
    ON results (score DESC);
CREATE INDEX IF NOT EXISTS idx_results_source
    ON results (source_id);
CREATE INDEX IF NOT EXISTS idx_results_collected
    ON results (collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_results_disinformation
    ON results (is_disinformation, score DESC);
"""


class SQLiteStorage(BaseStorage):
    """
    Зберігає результати у SQLite файл.

    Приклад:
        storage = SQLiteStorage("results.db")
        broker.add_storage(storage)

        # Запит:
        records = storage.query(only_disinformation=True, limit=50)
        stats = storage.stats()
    """

    def __init__(
        self,
        path: Union[str, Path] = "disinfolib_results.db",
        *,
        auto_flush: bool = True,
    ) -> None:
        """
        Ініціалізація SQLiteStorage.

        Args:
            path:       Шлях до файлу .db. ":memory:" для in-memory БД.
            auto_flush: True = commit після кожного save().
        """
        super().__init__()
        self.path = str(path)
        self.auto_flush = auto_flush
        self._local = threading.local()
        self._lock = threading.Lock()

        # Ініціалізуємо схему одразу
        self._init_schema()
        self.logger.info("SQLiteStorage: відкрито '%s'", self.path)

    # ------------------------------------------------------------------ #
    # З'єднання                                                            #
    # ------------------------------------------------------------------ #

    def _get_conn(self) -> sqlite3.Connection:
        """Thread-local з'єднання."""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(
                self.path,
                check_same_thread=False,
                detect_types=sqlite3.PARSE_DECLTYPES,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return self._local.conn

    @contextmanager
    def _db(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager з авто-commit/rollback."""
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def _init_schema(self) -> None:
        """Створює таблиці та індекси якщо їх немає."""
        with self._db() as conn:
            conn.executescript(_DDL)

    # ------------------------------------------------------------------ #
    # BaseStorage API                                                      #
    # ------------------------------------------------------------------ #

    def save(self, result: StreamResult) -> None:
        """Зберігає StreamResult у таблицю results."""
        if self._closed:
            self.logger.warning("SQLiteStorage: спроба save() після close()")
            return

        row = self._to_row(result)
        sql = """
            INSERT OR REPLACE INTO results (
                message_id, source_id, source_type, source_name,
                title, text, url, author,
                score, is_disinformation, confidence, language,
                techniques, detector_scores, found_markers, explanation,
                published_at, collected_at, extra
            ) VALUES (
                :message_id, :source_id, :source_type, :source_name,
                :title, :text, :url, :author,
                :score, :is_disinformation, :confidence, :language,
                :techniques, :detector_scores, :found_markers, :explanation,
                :published_at, :collected_at, :extra
            )
        """
        try:
            with self._db() as conn:
                conn.execute(sql, row)
        except Exception as exc:
            self.logger.error("SQLiteStorage.save(): %s", exc)
            raise

    def query(
        self,
        limit: int = 100,
        offset: int = 0,
        only_disinformation: bool = False,
        source_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Повертає записи у вигляді списку словників.

        Args:
            limit:               Максимум записів.
            offset:              Зміщення для пагінації.
            only_disinformation: True = тільки виявлена дезінформація.
            source_id:           Фільтр по source_id.

        Returns:
            Список dict з полями StreamResult.
        """
        conditions = []
        params: List[Any] = []

        if only_disinformation:
            conditions.append("is_disinformation = 1")
        if source_id:
            conditions.append("source_id = ?")
            params.append(source_id)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT * FROM results
            {where}
            ORDER BY collected_at DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        try:
            conn = self._get_conn()
            cursor = conn.execute(sql, params)
            rows = cursor.fetchall()
            return [self._row_to_dict(row) for row in rows]
        except Exception as exc:
            self.logger.error("SQLiteStorage.query(): %s", exc)
            return []

    def count(self) -> int:
        """Повертає кількість збережених записів."""
        try:
            conn = self._get_conn()
            cursor = conn.execute("SELECT COUNT(*) FROM results")
            return cursor.fetchone()[0]
        except Exception:
            return -1

    def stats(self) -> Dict[str, Any]:
        """
        Повертає агреговану статистику зі збережених даних.

        Returns:
            dict з:
            - total: загальна кількість
            - disinformation_count: кількість виявлень
            - disinformation_rate: відсоток (0.0–1.0)
            - avg_score: середній score
            - by_source: dict {source_id: count}
            - by_language: dict {lang: count}
        """
        try:
            conn = self._get_conn()

            # Загальна статистика
            row = conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    SUM(is_disinformation) AS dis_count,
                    AVG(score) AS avg_score
                FROM results
            """).fetchone()

            total = row["total"] or 0
            dis_count = row["dis_count"] or 0
            avg_score = row["avg_score"] or 0.0

            # По джерелах
            by_source = {}
            for r in conn.execute(
                "SELECT source_id, COUNT(*) AS cnt FROM results GROUP BY source_id"
            ):
                by_source[r["source_id"]] = r["cnt"]

            # По мовах
            by_language = {}
            for r in conn.execute(
                "SELECT language, COUNT(*) AS cnt FROM results GROUP BY language"
            ):
                by_language[r["language"]] = r["cnt"]

            return {
                "total": total,
                "disinformation_count": dis_count,
                "disinformation_rate": round(dis_count / total, 4) if total > 0 else 0.0,
                "avg_score": round(avg_score, 4),
                "by_source": by_source,
                "by_language": by_language,
            }
        except Exception as exc:
            self.logger.error("SQLiteStorage.stats(): %s", exc)
            return {}

    def flush(self) -> None:
        """Явний commit (якщо auto_flush=False)."""
        try:
            self._get_conn().commit()
        except Exception as exc:
            self.logger.warning("SQLiteStorage.flush(): %s", exc)

    def close(self) -> None:
        """Закриває thread-local з'єднання."""
        super().close()
        if hasattr(self._local, "conn") and self._local.conn:
            try:
                self._local.conn.close()
                self._local.conn = None
            except Exception as exc:
                self.logger.warning("SQLiteStorage.close(): %s", exc)

    # ------------------------------------------------------------------ #
    # Конвертація                                                          #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _to_row(result: StreamResult) -> Dict[str, Any]:
        """StreamResult → dict для INSERT."""
        r = result.result

        techniques = []
        detector_scores: Dict[str, float] = {}
        found_markers: List[str] = []
        explanation: Optional[str] = None
        confidence = 0.0
        language = ""

        if r is not None:
            techniques = r.technique_names
            detector_scores = r.detector_scores
            found_markers = r.found_markers
            explanation = r.explanation
            confidence = r.confidence
            language = r.language

        return {
            "message_id": result.message_id,
            "source_id": result.source_id,
            "source_type": result.source_type,
            "source_name": result.source_name,
            "title": result.title,
            "text": result.text[:4000] if result.text else "",
            "url": result.url,
            "author": result.author,
            "score": result.score,
            "is_disinformation": 1 if result.is_disinformation else 0,
            "confidence": confidence,
            "language": language,
            "techniques": json.dumps(techniques, ensure_ascii=False),
            "detector_scores": json.dumps(detector_scores, ensure_ascii=False),
            "found_markers": json.dumps(found_markers, ensure_ascii=False),
            "explanation": explanation,
            "published_at": result.published_at.isoformat() if result.published_at else None,
            "collected_at": result.collected_at.isoformat(),
            "extra": json.dumps(result.extra, ensure_ascii=False, default=str),
        }

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        """sqlite3.Row → dict з десеріалізацією JSON-полів."""
        d = dict(row)
        for field in ("techniques", "detector_scores", "found_markers", "extra"):
            if d.get(field):
                try:
                    d[field] = json.loads(d[field])
                except (json.JSONDecodeError, TypeError):
                    pass
        return d

    def __repr__(self) -> str:
        return f"SQLiteStorage(path={self.path!r}, closed={self._closed})"
