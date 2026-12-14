"""
Тести для модуля disinfolib.sources.

Охоплює:
- BaseSource: інтерфейс, lifecycle, _make_message
- FileSource: JSONL, JSON, CSV, TXT, from_records, repeat, ZIP
- RSSSource: парсинг, дедублікація, one_shot режим (mock feedparser)
- KafkaSource: парсинг JSON повідомлень (mock consumer)
- TelegramSource: перевірка відсутності залежностей без telethon
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from unittest.mock import MagicMock, patch

import pytest

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource
from disinfolib.sources.file_source import FileSource, _parse_datetime
from disinfolib.sources.rss import RSSSource, _clean_html, _url_to_id


# ======================================================================
# Допоміжні класи
# ======================================================================


class SimpleSource(BaseSource):
    """Мінімальна реалізація BaseSource для тестування базового класу."""

    source_type = "test"

    def __init__(self, items: list, **kwargs):
        super().__init__(**kwargs)
        self.items = items

    def __iter__(self) -> Iterator[RawMessage]:
        for item in self.items:
            if self._closed:
                return
            yield self._make_message(text=item)


# ======================================================================
# BaseSource
# ======================================================================


class TestBaseSource:
    def test_iter_yields_raw_messages(self):
        source = SimpleSource(["text 1", "text 2", "text 3"])
        messages = list(source)
        assert len(messages) == 3
        assert all(isinstance(m, RawMessage) for m in messages)

    def test_source_id_and_name(self):
        source = SimpleSource([], source_id="test_id", source_name="Test Source")
        assert source.source_id == "test_id"
        assert source.source_name == "Test Source"

    def test_default_source_id(self):
        source = SimpleSource([])
        assert source.source_id == "test"   # source_type використовується

    def test_make_message_fills_source_fields(self):
        source = SimpleSource(
            [], source_id="my_src", source_name="My Source"
        )
        msg = source._make_message(text="hello")
        assert msg.source_id == "my_src"
        assert msg.source_type == "test"
        assert msg.source_name == "My Source"
        assert msg.text == "hello"

    def test_close_stops_iteration(self):
        """Закриття джерела під час ітерації зупиняє її."""
        source = SimpleSource(["a", "b", "c", "d", "e"])
        results = []
        for i, msg in enumerate(source):
            results.append(msg)
            if i == 1:
                source.close()
        # Після close() SimpleSource зупиняється
        assert len(results) <= 3   # може видати поточний + дочекатись перевірки

    def test_context_manager(self):
        source = SimpleSource(["x"])
        with source as s:
            msgs = list(s)
        assert source.is_closed
        assert len(msgs) == 1

    def test_repr(self):
        source = SimpleSource([], source_id="sid", source_name="sname")
        r = repr(source)
        assert "sid" in r
        assert "sname" in r

    def test_async_iter_wraps_sync(self):
        """async for повинен видавати ті самі повідомлення що й sync for."""
        import asyncio
        source = SimpleSource(["alpha", "beta"])

        async def collect():
            result = []
            async for msg in source:
                result.append(msg)
            return result

        msgs = asyncio.run(collect())
        assert len(msgs) == 2
        assert msgs[0].text == "alpha"


# ======================================================================
# FileSource — from_records
# ======================================================================


class TestFileSourceFromRecords:
    def test_basic_records(self):
        records = [
            {"text": "Перший текст", "title": "Заголовок 1"},
            {"text": "Другий текст"},
        ]
        source = FileSource.from_records(records)
        msgs = list(source)
        assert len(msgs) == 2
        assert msgs[0].text == "Перший текст"
        assert msgs[0].title == "Заголовок 1"
        assert msgs[1].text == "Другий текст"
        assert msgs[1].title is None

    def test_language_hint(self):
        source = FileSource.from_records(
            [{"text": "test"}], language_hint="en"
        )
        msgs = list(source)
        assert msgs[0].language_hint == "en"

    def test_language_in_record_overrides_hint(self):
        source = FileSource.from_records(
            [{"text": "test", "language": "uk"}], language_hint="en"
        )
        msgs = list(source)
        assert msgs[0].language_hint == "uk"

    def test_skips_records_without_text(self):
        records = [
            {"title": "Тільки заголовок"},
            {"text": "Текст є"},
            {},
        ]
        source = FileSource.from_records(records)
        msgs = list(source)
        assert len(msgs) == 1
        assert msgs[0].text == "Текст є"

    def test_string_items(self):
        records = ["рядок 1", "рядок 2", "рядок 3"]
        source = FileSource.from_records(records)
        msgs = list(source)
        assert len(msgs) == 3
        assert msgs[0].text == "рядок 1"

    def test_source_fields(self):
        source = FileSource.from_records(
            [{"text": "x"}],
            source_id="test_src",
            source_name="Test",
        )
        msgs = list(source)
        assert msgs[0].source_id == "test_src"
        assert msgs[0].source_name == "Test"
        assert msgs[0].source_type == "file"

    def test_url_author_parsed(self):
        records = [{"text": "t", "url": "https://example.com", "author": "Іван"}]
        msgs = list(FileSource.from_records(records))
        assert msgs[0].url == "https://example.com"
        assert msgs[0].author == "Іван"

    def test_published_at_parsed(self):
        records = [{"text": "t", "published_at": "2026-01-15T10:00:00Z"}]
        msgs = list(FileSource.from_records(records))
        assert msgs[0].published_at is not None
        assert msgs[0].published_at.year == 2026

    def test_message_id_preserved(self):
        records = [{"text": "t", "message_id": "custom-id-123"}]
        msgs = list(FileSource.from_records(records))
        assert msgs[0].message_id == "custom-id-123"

    def test_extra_fields(self):
        records = [{"text": "t", "views": 1000, "category": "news"}]
        msgs = list(FileSource.from_records(records))
        assert msgs[0].extra["views"] == 1000
        assert msgs[0].extra["category"] == "news"


# ======================================================================
# FileSource — файли
# ======================================================================


class TestFileSourceFiles:
    def test_jsonl_file(self, tmp_path):
        f = tmp_path / "test.jsonl"
        f.write_text(
            '{"text": "перший"}\n'
            '{"text": "другий", "title": "Заголовок"}\n'
            '# коментар\n'
            '\n',
            encoding="utf-8",
        )
        msgs = list(FileSource(f))
        assert len(msgs) == 2
        assert msgs[0].text == "перший"
        assert msgs[1].title == "Заголовок"

    def test_json_array_file(self, tmp_path):
        f = tmp_path / "test.json"
        data = [{"text": "a"}, {"text": "b"}, {"title": "only title"}]
        f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        msgs = list(FileSource(f))
        assert len(msgs) == 2   # third has no text

    def test_json_single_object(self, tmp_path):
        f = tmp_path / "test.json"
        f.write_text(json.dumps({"text": "один об'єкт"}), encoding="utf-8")
        msgs = list(FileSource(f))
        assert len(msgs) == 1

    def test_csv_file(self, tmp_path):
        f = tmp_path / "test.csv"
        content = "text,title,language\n"
        content += '"Перший текст","Заголовок 1",uk\n'
        content += '"Другий текст","Заголовок 2",en\n'
        f.write_text(content, encoding="utf-8")
        msgs = list(FileSource(f))
        assert len(msgs) == 2
        assert msgs[0].language_hint == "uk"
        assert msgs[1].language_hint == "en"

    def test_txt_file(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text(
            "рядок один\n"
            "рядок два\n"
            "# коментар\n"
            "\n"
            "рядок три\n",
            encoding="utf-8",
        )
        msgs = list(FileSource(f))
        assert len(msgs) == 3

    def test_fixture_uk_jsonl(self):
        """Перевірка реального фікстурного файлу."""
        fixture = Path(__file__).parent / "fixtures" / "sample_texts_uk.jsonl"
        if not fixture.exists():
            pytest.skip("fixtures/sample_texts_uk.jsonl не знайдено")
        msgs = list(FileSource(fixture))
        assert len(msgs) == 5
        assert all(isinstance(m, RawMessage) for m in msgs)

    def test_fixture_csv(self):
        """Перевірка реального CSV фікстуру."""
        fixture = Path(__file__).parent / "fixtures" / "sample_news.csv"
        if not fixture.exists():
            pytest.skip("fixtures/sample_news.csv не знайдено")
        msgs = list(FileSource(fixture))
        assert len(msgs) == 4

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            list(FileSource(tmp_path / "nonexistent.jsonl"))

    def test_repeat_mode(self, tmp_path):
        f = tmp_path / "test.jsonl"
        f.write_text('{"text": "один"}\n', encoding="utf-8")
        source = FileSource(f, repeat=True)
        gen = iter(source)
        # Перший прохід
        msg1 = next(gen)
        # Другий прохід
        msg2 = next(gen)
        assert msg1.text == msg2.text == "один"
        source.close()

    def test_zip_file(self, tmp_path):
        """ZIP з JSONL всередині."""
        jsonl_content = b'{"text": "zip text 1"}\n{"text": "zip text 2"}\n'
        zip_path = tmp_path / "test.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("data.jsonl", jsonl_content)
        msgs = list(FileSource(zip_path))
        assert len(msgs) == 2
        assert msgs[0].text == "zip text 1"

    def test_language_hint_applied(self, tmp_path):
        f = tmp_path / "test.jsonl"
        f.write_text('{"text": "тест"}\n', encoding="utf-8")
        msgs = list(FileSource(f, language_hint="uk"))
        assert msgs[0].language_hint == "uk"


# ======================================================================
# FileSource — утиліта _parse_datetime
# ======================================================================


class TestParseDatetime:
    def test_iso_z(self):
        dt = _parse_datetime("2026-01-15T10:00:00Z")
        assert dt is not None
        assert dt.year == 2026
        assert dt.month == 1
        assert dt.day == 15

    def test_iso_offset(self):
        dt = _parse_datetime("2026-05-27T12:00:00+03:00")
        assert dt is not None

    def test_date_only(self):
        dt = _parse_datetime("2026-01-15")
        assert dt is not None
        assert dt.year == 2026

    def test_unix_timestamp(self):
        dt = _parse_datetime(1704067200)   # 2024-01-01T00:00:00Z
        assert dt is not None
        assert dt.year == 2024

    def test_datetime_passthrough(self):
        now = datetime.now(tz=timezone.utc)
        assert _parse_datetime(now) is now

    def test_invalid_returns_none(self):
        assert _parse_datetime("not a date") is None
        assert _parse_datetime(None) is None
        assert _parse_datetime({}) is None


# ======================================================================
# RSSSource
# ======================================================================


class TestRSSSource:
    def _make_mock_feedparser(self, entries: list):
        """Створює mock feedparser з заданими entries."""
        mock_fp = MagicMock()
        mock_feed = MagicMock()
        mock_feed.bozo = False
        mock_feed.entries = entries
        mock_fp.parse.return_value = mock_feed
        return mock_fp

    def _make_entry(self, title="Test Title", summary="Test summary text", link="https://example.com/1", published_parsed=None):
        entry = MagicMock()
        entry.get.side_effect = lambda key, default="": {
            "title": title,
            "summary": summary,
            "link": link,
            "author": "",
            "tags": [],
            "content": [],
        }.get(key, default)
        entry.published_parsed = published_parsed
        entry.updated_parsed = None
        return entry

    def test_one_shot_yields_messages(self):
        """one_shot=True: ітератор проходить фід і зупиняється."""
        entry = self._make_entry(
            title="Заголовок",
            summary="Текст статті тут",
            link="https://example.com/1"
        )
        mock_fp = self._make_mock_feedparser([entry])

        with patch.dict("sys.modules", {"feedparser": mock_fp}):
            source = RSSSource(
                urls=["https://example.com/rss"],
                one_shot=True,
            )
            with patch.object(source, "_fetch_feed", wraps=None) as mock_fetch:
                # Патчимо _fetch_feed щоб перехопити виклик feedparser
                def fake_fetch(url, fp):
                    yield source._make_message(
                        text="Текст статті тут",
                        title="Заголовок",
                        url="https://example.com/1",
                    )
                mock_fetch.side_effect = fake_fetch
                msgs = list(source)

        assert len(msgs) == 1
        assert msgs[0].title == "Заголовок"

    def test_deduplication(self):
        """Одне і те саме повідомлення не видається двічі."""
        source = RSSSource(urls=["https://example.com/rss"], one_shot=True)

        hash1 = source._entry_hash({"link": "https://example.com/1"})
        source._seen_hashes.add(hash1)

        entry = MagicMock()
        entry.get.side_effect = lambda key, default="": {
            "title": "Duplicate",
            "summary": "Text",
            "link": "https://example.com/1",
            "author": "",
            "tags": [],
            "content": [],
        }.get(key, default)
        entry.published_parsed = None
        entry.updated_parsed = None

        # Емулюємо _fetch_feed — дедублікація відбувається всередині
        # Перевіряємо логіку через _parse_entry + seen_hashes
        msg = source._parse_entry(entry, "https://example.com/rss")
        h = source._entry_hash(entry)
        assert h in source._seen_hashes   # вже є → не видаватиметься

    def test_parse_entry_extracts_fields(self):
        """_parse_entry коректно витягує заголовок, текст, URL, дату."""
        source = RSSSource(urls=["https://example.com/rss"], one_shot=True)

        entry = MagicMock()
        entry.get.side_effect = lambda key, default="": {
            "title": "Test Title",
            "summary": "Test text content",
            "link": "https://example.com/article/1",
            "author": "Іван Петренко",
            "tags": [],
            "content": [],
        }.get(key, default)
        entry.published_parsed = (2026, 1, 15, 10, 30, 0, 0, 0, 0)
        entry.updated_parsed = None

        msg = source._parse_entry(entry, "https://example.com/rss")
        assert msg is not None
        assert msg.title == "Test Title"
        assert msg.text == "Test text content"
        assert msg.url == "https://example.com/article/1"
        assert msg.author == "Іван Петренко"
        assert msg.published_at is not None
        assert msg.published_at.year == 2026

    def test_parse_entry_no_text_returns_none(self):
        """Запис без тексту і заголовку → None."""
        source = RSSSource(urls=["https://example.com/rss"], one_shot=True)
        entry = MagicMock()
        entry.get.side_effect = lambda key, default="": {
            "title": "",
            "summary": "",
            "link": "https://example.com/1",
            "author": "",
            "tags": [],
            "content": [],
        }.get(key, default)
        entry.published_parsed = None
        entry.updated_parsed = None
        msg = source._parse_entry(entry, "https://example.com/rss")
        assert msg is None

    def test_language_hint_applied(self):
        source = RSSSource(
            urls=["https://example.com/rss"],
            one_shot=True,
            language_hint="uk",
        )
        entry = MagicMock()
        entry.get.side_effect = lambda key, default="": {
            "title": "Новина",
            "summary": "Текст новини",
            "link": "https://example.com/1",
            "author": "",
            "tags": [],
            "content": [],
        }.get(key, default)
        entry.published_parsed = None
        entry.updated_parsed = None
        msg = source._parse_entry(entry, "https://example.com/rss")
        assert msg is not None
        assert msg.language_hint == "uk"

    def test_source_type(self):
        source = RSSSource(urls=["https://example.com/rss"], one_shot=True)
        assert source.source_type == "rss"

    def test_feedparser_not_installed(self):
        """Якщо feedparser не встановлено — ImportError з підказкою."""
        with patch.dict("sys.modules", {"feedparser": None}):
            source = RSSSource(urls=["https://example.com/rss"], one_shot=True)
            with pytest.raises(ImportError, match="feedparser"):
                list(source)


# ======================================================================
# RSSSource — утиліти
# ======================================================================


class TestRSSUtils:
    def test_clean_html_basic(self):
        assert _clean_html("<p>Hello <b>World</b></p>") == "Hello World"

    def test_clean_html_empty(self):
        assert _clean_html("") == ""
        assert _clean_html(None) == ""  # type: ignore

    def test_clean_html_entities(self):
        result = _clean_html("&lt;p&gt;Test&lt;/p&gt;")
        assert "Test" in result

    def test_url_to_id_simple(self):
        assert _url_to_id("https://www.pravda.com.ua/rss/") == "rss_pravda_com_ua"

    def test_url_to_id_fallback(self):
        result = _url_to_id("not-a-url")
        assert result.startswith("rss_")


# ======================================================================
# KafkaSource — юніт тести (без справжньої Kafka)
# ======================================================================


class TestKafkaSource:
    def test_kafka_not_installed_raises(self):
        """Якщо kafka-python не встановлено — ImportError з підказкою."""
        from disinfolib.sources.kafka import KafkaSource
        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["test"],
        )
        with patch.dict("sys.modules", {"kafka": None}):
            # Скидаємо _consumer щоб форсити ініціалізацію
            source._consumer = None
            with pytest.raises(ImportError, match="kafka"):
                source._get_consumer()

    def test_parse_json_dict_message(self):
        """_parse_kafka_message коректно витягує поля з JSON dict."""
        from disinfolib.sources.kafka import KafkaSource

        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["test"],
            source_id="kafka_test",
            source_name="Test Kafka",
        )

        kafka_msg = MagicMock()
        kafka_msg.value = {
            "text": "Тестовий текст новини",
            "title": "Заголовок",
            "url": "https://example.com/kafka/1",
            "author": "Редакція",
            "language": "uk",
        }
        kafka_msg.offset = 42
        kafka_msg.partition = 0

        msg = source._parse_kafka_message(kafka_msg, "test_topic")
        assert msg is not None
        assert msg.text == "Тестовий текст новини"
        assert msg.title == "Заголовок"
        assert msg.url == "https://example.com/kafka/1"
        assert msg.author == "Редакція"
        assert msg.language_hint == "uk"
        assert msg.extra["kafka_topic"] == "test_topic"
        assert msg.extra["kafka_offset"] == 42

    def test_parse_string_message(self):
        """_parse_kafka_message обробляє plain string."""
        from disinfolib.sources.kafka import KafkaSource

        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["test"],
        )
        kafka_msg = MagicMock()
        kafka_msg.value = "Простий текст повідомлення"
        kafka_msg.offset = 1
        kafka_msg.partition = 0

        msg = source._parse_kafka_message(kafka_msg, "test")
        assert msg is not None
        assert msg.text == "Простий текст повідомлення"

    def test_parse_message_without_text_returns_none(self):
        """Повідомлення без тексту → None."""
        from disinfolib.sources.kafka import KafkaSource

        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["test"],
        )
        kafka_msg = MagicMock()
        kafka_msg.value = {"title": "Тільки заголовок", "url": "https://example.com"}
        kafka_msg.offset = 1
        kafka_msg.partition = 0

        msg = source._parse_kafka_message(kafka_msg, "test")
        assert msg is None

    def test_custom_text_field(self):
        """text_field дозволяє вказати довільне поле з текстом."""
        from disinfolib.sources.kafka import KafkaSource

        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["test"],
            text_field="body",
        )
        kafka_msg = MagicMock()
        kafka_msg.value = {"body": "Тіло повідомлення", "title": "Заголовок"}
        kafka_msg.offset = 1
        kafka_msg.partition = 0

        msg = source._parse_kafka_message(kafka_msg, "test")
        assert msg is not None
        assert msg.text == "Тіло повідомлення"

    def test_source_type(self):
        from disinfolib.sources.kafka import KafkaSource
        source = KafkaSource(bootstrap_servers=["localhost:9092"], topics=["t"])
        assert source.source_type == "kafka"


# ======================================================================
# TelegramSource — без telethon
# ======================================================================


class TestTelegramSource:
    def test_telegram_not_installed_raises(self):
        """Якщо telethon не встановлено — ImportError з підказкою."""
        from disinfolib.sources.telegram import TelegramSource, _require_telethon

        with patch.dict("sys.modules", {"telethon": None}):
            with pytest.raises(ImportError, match="telethon"):
                _require_telethon()

    def test_normalize_channel(self):
        from disinfolib.sources.telegram import _normalize_channel

        assert _normalize_channel("@unian") == "@unian"
        assert _normalize_channel("unian") == "@unian"
        assert _normalize_channel("  ukrpravda  ") == "@ukrpravda"

    def test_source_type(self):
        from disinfolib.sources.telegram import TelegramSource

        source = TelegramSource(
            api_id=12345,
            api_hash="abc",
            channels=["@test"],
        )
        assert source.source_type == "telegram"

    def test_channels_normalized(self):
        from disinfolib.sources.telegram import TelegramSource

        source = TelegramSource(
            api_id=12345,
            api_hash="abc",
            channels=["unian", "@ukrpravda"],
        )
        assert source.channels == ["@unian", "@ukrpravda"]


# ======================================================================
# sources/__init__.py — lazy imports
# ======================================================================


class TestSourcesInit:
    def test_base_source_importable(self):
        from disinfolib.sources import BaseSource
        assert BaseSource is not None

    def test_rss_source_importable(self):
        from disinfolib.sources import RSSSource
        assert RSSSource is not None

    def test_file_source_importable(self):
        from disinfolib.sources import FileSource
        assert FileSource is not None

    def test_telegram_source_lazy(self):
        """TelegramSource доступний через lazy import."""
        from disinfolib import sources
        # Не повинно упасти ImportError навіть якщо telethon не встановлено
        # (lazy import — клас завантажується лише при звертанні)
        assert "TelegramSource" in sources.__all__

    def test_kafka_source_lazy(self):
        """KafkaSource доступний через lazy import."""
        from disinfolib import sources
        assert "KafkaSource" in sources.__all__

    def test_unknown_attribute_raises(self):
        from disinfolib import sources
        with pytest.raises(AttributeError):
            _ = sources.NonExistentSource
