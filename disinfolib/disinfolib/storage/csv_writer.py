"""
CSVStorage — зберігає StreamResult у CSV файл.

Особливості:
- Append-mode: новий файл або дозапис у наявний
- Thread-safe через Lock
- Автоматичний запис заголовка якщо файл новий
- Налаштовуваний delimiter та encoding
"""

from __future__ import annotations

import csv
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Union

from disinfolib.models.result import StreamResult
from disinfolib.storage.base import BaseStorage

logger = logging.getLogger(__name__)

# Порядок і назви колонок у CSV
_COLUMNS: List[str] = [
    "message_id",
    "collected_at",
    "source_id",
    "source_type",
    "source_name",
    "title",
    "url",
    "author",
    "language",
    "score",
    "is_disinformation",
    "confidence",
    "techniques",
    "found_markers",
    "published_at",
    "text_preview",
]


class CSVStorage(BaseStorage):
    """
    Зберігає результати у CSV файл.

    Приклад:
        storage = CSVStorage("results.csv")
        broker.add_storage(storage)
    """

    def __init__(
        self,
        path: Union[str, Path] = "disinfolib_results.csv",
        *,
        delimiter: str = ",",
        encoding: str = "utf-8-sig",   # utf-8-sig = BOM для Excel
        text_preview_len: int = 200,
    ) -> None:
        """
        Ініціалізація CSVStorage.

        Args:
            path:             Шлях до CSV файлу (буде створено або дозаписано).
            delimiter:        Роздільник полів.
            encoding:         Кодування файлу. utf-8-sig відкривається
                              коректно в Microsoft Excel.
            text_preview_len: Кількість символів тексту у колонці text_preview.
        """
        super().__init__()
        self.path = Path(path)
        self.delimiter = delimiter
        self.encoding = encoding
        self.text_preview_len = text_preview_len

        self._lock = threading.Lock()
        self._file = None
        self._writer = None

        self._open()

    # ------------------------------------------------------------------ #
    # Відкриття файлу                                                      #
    # ------------------------------------------------------------------ #

    def _open(self) -> None:
        """Відкриває файл і ініціалізує csv.writer."""
        is_new = not self.path.exists() or self.path.stat().st_size == 0

        self._file = open(
            self.path,
            mode="a",
            newline="",
            encoding=self.encoding,
        )
        self._writer = csv.DictWriter(
            self._file,
            fieldnames=_COLUMNS,
            delimiter=self.delimiter,
            extrasaction="ignore",
        )

        if is_new:
            self._writer.writeheader()
            self._file.flush()

        self.logger.info("CSVStorage: відкрито '%s' (новий=%s)", self.path, is_new)

    # ------------------------------------------------------------------ #
    # BaseStorage API                                                      #
    # ------------------------------------------------------------------ #

    def save(self, result: StreamResult) -> None:
        """Зберігає StreamResult як рядок у CSV."""
        if self._closed:
            self.logger.warning("CSVStorage: спроба save() після close()")
            return

        row = self._to_row(result)

        with self._lock:
            try:
                self._writer.writerow(row)
                self._file.flush()
            except Exception as exc:
                self.logger.error("CSVStorage.save(): %s", exc)
                raise

    def flush(self) -> None:
        """Примусово записує буфер на диск."""
        with self._lock:
            if self._file and not self._file.closed:
                self._file.flush()

    def close(self) -> None:
        """Закриває файловий дескриптор."""
        super().close()
        with self._lock:
            if self._file and not self._file.closed:
                try:
                    self._file.flush()
                    self._file.close()
                except Exception as exc:
                    self.logger.warning("CSVStorage.close(): %s", exc)
                self._file = None
                self._writer = None

    # ------------------------------------------------------------------ #
    # Конвертація                                                          #
    # ------------------------------------------------------------------ #

    def _to_row(self, result: StreamResult) -> dict:
        """StreamResult → dict для csv.DictWriter."""
        r = result.result

        techniques = ""
        found_markers = ""
        language = ""
        confidence = 0.0

        if r is not None:
            techniques = "; ".join(r.technique_names)
            found_markers = "; ".join(r.found_markers[:5])
            language = r.language
            confidence = r.confidence

        text_preview = (result.text or "")[:self.text_preview_len].replace("\n", " ").replace("\r", " ")

        return {
            "message_id": result.message_id,
            "collected_at": result.collected_at.isoformat(),
            "source_id": result.source_id,
            "source_type": result.source_type,
            "source_name": result.source_name,
            "title": result.title or "",
            "url": result.url or "",
            "author": result.author or "",
            "language": language,
            "score": round(result.score, 4),
            "is_disinformation": "1" if result.is_disinformation else "0",
            "confidence": round(confidence, 4),
            "techniques": techniques,
            "found_markers": found_markers,
            "published_at": result.published_at.isoformat() if result.published_at else "",
            "text_preview": text_preview,
        }

    def __repr__(self) -> str:
        return f"CSVStorage(path={str(self.path)!r}, closed={self._closed})"
