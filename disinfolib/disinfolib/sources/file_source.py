"""
FileSource — джерело даних з файлів для replay і тестування.

Підтримувані формати:
- JSONL  (.jsonl, .ndjson) — один JSON-об'єкт на рядок
- JSON   (.json)           — масив об'єктів або один об'єкт
- CSV    (.csv)            — таблиця, обов'язкове поле "text" або "content"
- TXT    (.txt)            — кожен рядок = одне повідомлення
- ZIP    (.zip)            — архів з будь-яким з вищезазначених форматів

FileSource є одноразовим джерелом: __iter__ проходить файл один раз
і зупиняється. Для повторного проходу — створіть новий екземпляр або
встановіть repeat=True.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Union

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)

# Поля для пошуку тексту (за пріоритетом)
_TEXT_FIELDS = ("text", "content", "body", "message", "summary", "description")
_TITLE_FIELDS = ("title", "headline", "subject")
_URL_FIELDS = ("url", "link", "permalink")
_AUTHOR_FIELDS = ("author", "source", "publisher")
_DATE_FIELDS = ("published_at", "published", "date", "timestamp", "created_at")
_LANG_FIELDS = ("language", "lang")


class FileSource(BaseSource):
    """
    Джерело повідомлень з файлу (для тестів та replay).

    Приклад:
        # З JSONL файлу
        source = FileSource("tests/fixtures/sample_texts_uk.jsonl")
        for msg in source:
            print(msg.text)

        # Зі списку словників (без файлу)
        source = FileSource.from_records([
            {"text": "Текст 1", "title": "Заголовок 1"},
            {"text": "Текст 2"},
        ])

        # З CSV файлу
        source = FileSource("data/news.csv", language_hint="uk")
    """

    source_type = "file"

    def __init__(
        self,
        path: Union[str, Path],
        *,
        source_id: str = "",
        source_name: str = "",
        language_hint: Optional[str] = None,
        encoding: str = "utf-8",
        repeat: bool = False,
        delimiter: str = ",",
    ) -> None:
        """
        Ініціалізація FileSource.

        Args:
            path:          Шлях до файлу (.jsonl, .json, .csv, .txt, .zip).
            source_id:     Ідентифікатор джерела (за замовчуванням — ім'я файлу).
            source_name:   Назва джерела.
            language_hint: Підказка мови ISO 639-1 для всіх повідомлень.
            encoding:      Кодування файлу.
            repeat:        True = перечитувати файл нескінченно.
            delimiter:     Роздільник для CSV файлів.
        """
        self.path = Path(path)
        _sid = source_id or f"file_{self.path.stem[:30]}"
        _sname = source_name or self.path.name
        super().__init__(source_id=_sid, source_name=_sname)

        self.language_hint = language_hint
        self.encoding = encoding
        self.repeat = repeat
        self.delimiter = delimiter

        self._records: Optional[List[Dict[str, Any]]] = None   # для from_records()

    @classmethod
    def from_records(
        cls,
        records: List[Dict[str, Any]],
        *,
        source_id: str = "memory",
        source_name: str = "in-memory",
        language_hint: Optional[str] = None,
        repeat: bool = False,
    ) -> "FileSource":
        """
        Створює FileSource зі списку словників (без файлу).

        Зручно для тестів:
            source = FileSource.from_records([{"text": "Тест"}])
        """
        # Використовуємо фіктивний шлях
        instance = cls.__new__(cls)
        BaseSource.__init__(instance, source_id=source_id, source_name=source_name)
        instance.path = Path("memory://")
        instance.language_hint = language_hint
        instance.encoding = "utf-8"
        instance.repeat = repeat
        instance.delimiter = ","
        instance._records = list(records)
        return instance

    # ------------------------------------------------------------------ #
    # Ітератор                                                             #
    # ------------------------------------------------------------------ #

    def __iter__(self) -> Iterator[RawMessage]:
        """
        Ітератор повідомлень з файлу.

        Проходить файл один раз (або нескінченно якщо repeat=True).
        """
        while not self._closed:
            yield from self._read_once()
            if not self.repeat:
                break

    def _read_once(self) -> Iterator[RawMessage]:
        """Один прохід по файлу або записам у пам'яті."""
        if self._records is not None:
            yield from self._iter_records(self._records)
            return

        if not self.path.exists():
            raise FileNotFoundError(f"FileSource: файл не знайдено — {self.path}")

        suffix = self.path.suffix.lower()

        if suffix == ".zip":
            yield from self._read_zip()
        elif suffix in (".jsonl", ".ndjson"):
            yield from self._read_jsonl()
        elif suffix == ".json":
            yield from self._read_json()
        elif suffix == ".csv":
            yield from self._read_csv()
        elif suffix == ".txt":
            yield from self._read_txt()
        else:
            # Спробуємо як JSONL за замовчуванням
            self.logger.warning(
                "FileSource: невідоме розширення '%s', спробуємо як JSONL", suffix
            )
            yield from self._read_jsonl()

    # ------------------------------------------------------------------ #
    # Читачі по форматах                                                   #
    # ------------------------------------------------------------------ #

    def _read_jsonl(self) -> Iterator[RawMessage]:
        """JSONL: один JSON-об'єкт на рядок."""
        with open(self.path, encoding=self.encoding, errors="replace") as f:
            for lineno, line in enumerate(f, start=1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as e:
                    self.logger.warning(
                        "FileSource JSONL рядок %d: некоректний JSON — %s", lineno, e
                    )
                    continue
                if isinstance(obj, dict):
                    msg = self._dict_to_message(obj)
                    if msg:
                        yield msg
                elif isinstance(obj, str):
                    if obj.strip():
                        yield self._make_message(
                            text=obj, language_hint=self.language_hint
                        )

    def _read_json(self) -> Iterator[RawMessage]:
        """JSON: масив об'єктів або один об'єкт."""
        with open(self.path, encoding=self.encoding, errors="replace") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                self.logger.error("FileSource JSON: некоректний файл — %s", e)
                return

        if isinstance(data, list):
            yield from self._iter_records(data)
        elif isinstance(data, dict):
            msg = self._dict_to_message(data)
            if msg:
                yield msg
        else:
            self.logger.warning("FileSource JSON: невідомий формат root — %s", type(data))

    def _read_csv(self) -> Iterator[RawMessage]:
        """CSV: таблиця з полями text/content тощо."""
        with open(self.path, newline="", encoding=self.encoding, errors="replace") as f:
            reader = csv.DictReader(f, delimiter=self.delimiter)
            for rowno, row in enumerate(reader, start=2):
                msg = self._dict_to_message(dict(row))
                if msg:
                    yield msg
                else:
                    self.logger.debug("FileSource CSV рядок %d: немає тексту", rowno)

    def _read_txt(self) -> Iterator[RawMessage]:
        """TXT: кожен непорожній рядок = одне повідомлення."""
        with open(self.path, encoding=self.encoding, errors="replace") as f:
            for lineno, line in enumerate(f, start=1):
                text = line.strip()
                if text and not text.startswith("#"):
                    yield self._make_message(
                        text=text,
                        language_hint=self.language_hint,
                    )

    def _read_zip(self) -> Iterator[RawMessage]:
        """ZIP: розпаковує і читає вкладені файли."""
        import zipfile

        with zipfile.ZipFile(self.path, "r") as zf:
            for name in zf.namelist():
                suffix = Path(name).suffix.lower()
                if suffix not in (".jsonl", ".ndjson", ".json", ".csv", ".txt"):
                    continue
                self.logger.debug("FileSource ZIP: читаю %s", name)
                with zf.open(name) as raw_f:
                    text_f = io.TextIOWrapper(raw_f, encoding=self.encoding, errors="replace")
                    if suffix in (".jsonl", ".ndjson"):
                        yield from self._parse_jsonl_stream(text_f)
                    elif suffix == ".json":
                        yield from self._parse_json_stream(text_f)
                    elif suffix == ".csv":
                        yield from self._parse_csv_stream(text_f)
                    elif suffix == ".txt":
                        for line in text_f:
                            text = line.strip()
                            if text and not text.startswith("#"):
                                yield self._make_message(
                                    text=text,
                                    language_hint=self.language_hint,
                                )

    def _parse_jsonl_stream(self, stream) -> Iterator[RawMessage]:
        for line in stream:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                msg = self._dict_to_message(obj)
                if msg:
                    yield msg

    def _parse_json_stream(self, stream) -> Iterator[RawMessage]:
        try:
            data = json.load(stream)
        except json.JSONDecodeError:
            return
        if isinstance(data, list):
            yield from self._iter_records(data)
        elif isinstance(data, dict):
            msg = self._dict_to_message(data)
            if msg:
                yield msg

    def _parse_csv_stream(self, stream) -> Iterator[RawMessage]:
        reader = csv.DictReader(stream, delimiter=self.delimiter)
        for row in reader:
            msg = self._dict_to_message(dict(row))
            if msg:
                yield msg

    # ------------------------------------------------------------------ #
    # Конвертація словника в RawMessage                                    #
    # ------------------------------------------------------------------ #

    def _iter_records(self, records: List[Any]) -> Iterator[RawMessage]:
        """Обробляє список записів (dict або str)."""
        for item in records:
            if isinstance(item, dict):
                msg = self._dict_to_message(item)
                if msg:
                    yield msg
            elif isinstance(item, str) and item.strip():
                yield self._make_message(
                    text=item.strip(),
                    language_hint=self.language_hint,
                )

    def _dict_to_message(self, obj: Dict[str, Any]) -> Optional[RawMessage]:
        """Конвертує словник у RawMessage."""
        # Знаходимо текст
        text = ""
        for field in _TEXT_FIELDS:
            candidate = obj.get(field, "")
            if candidate:
                text = str(candidate).strip()
                break

        if not text:
            return None

        # Заголовок
        title: Optional[str] = None
        for field in _TITLE_FIELDS:
            candidate = obj.get(field, "")
            if candidate:
                title = str(candidate).strip()
                break

        # URL
        url: Optional[str] = None
        for field in _URL_FIELDS:
            candidate = obj.get(field, "")
            if candidate:
                url = str(candidate).strip()
                break

        # Автор
        author: Optional[str] = None
        for field in _AUTHOR_FIELDS:
            candidate = obj.get(field, "")
            if candidate:
                author = str(candidate).strip()
                break

        # Дата
        published_at: Optional[datetime] = None
        for field in _DATE_FIELDS:
            candidate = obj.get(field)
            if candidate:
                published_at = _parse_datetime(candidate)
                break

        # Мова
        lang_hint = self.language_hint
        for field in _LANG_FIELDS:
            candidate = obj.get(field, "")
            if candidate:
                lang_hint = str(candidate).strip()
                break

        # Всі незнані поля — в extra
        known = set(
            _TEXT_FIELDS + _TITLE_FIELDS + _URL_FIELDS
            + _AUTHOR_FIELDS + _DATE_FIELDS + _LANG_FIELDS
            + ("message_id", "id", "source_id", "source_name")
        )
        extra = {k: v for k, v in obj.items() if k not in known}

        # Зберігаємо оригінальний ID якщо є
        msg_id = str(obj.get("message_id") or obj.get("id") or "")

        msg = self._make_message(
            text=text,
            title=title,
            url=url,
            author=author,
            published_at=published_at,
            language_hint=lang_hint,
            extra=extra,
        )
        if msg_id:
            msg.message_id = msg_id
        return msg


# ------------------------------------------------------------------ #
# Утиліти                                                              #
# ------------------------------------------------------------------ #


def _parse_datetime(value: Any) -> Optional[datetime]:
    """Парсить datetime з рядка або Unix timestamp."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str):
        value = value.strip()
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
        ):
            try:
                dt = datetime.strptime(value, fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except ValueError:
                continue
    return None
