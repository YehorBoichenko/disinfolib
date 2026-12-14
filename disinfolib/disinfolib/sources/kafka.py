"""
KafkaSource — джерело даних з Apache Kafka топіків.

Потребує: pip install disinfolib[kafka]   (kafka-python>=2.0)

Підтримує:
- Один або кілька топіків
- Автоматичне десеріалізування JSON повідомлень
- Налаштовуваний consumer group
- Підтримку SSL/SASL через kafka-python
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Union

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)

# Очікувані поля JSON в повідомленні Kafka
_TEXT_FIELDS = ("text", "content", "body", "message", "summary")
_TITLE_FIELDS = ("title", "headline", "subject")
_URL_FIELDS = ("url", "link", "permalink")
_AUTHOR_FIELDS = ("author", "source", "publisher")
_DATE_FIELDS = ("published_at", "published", "date", "timestamp", "created_at")


class KafkaSource(BaseSource):
    """
    Джерело повідомлень з Apache Kafka.

    Приклад:
        source = KafkaSource(
            bootstrap_servers=["localhost:9092"],
            topics=["news.raw", "telegram.messages"],
            group_id="disinfolib_consumer",
        )
        for msg in source:
            print(msg.text)
    """

    source_type = "kafka"

    def __init__(
        self,
        bootstrap_servers: Union[str, List[str]],
        topics: Union[str, List[str]],
        *,
        group_id: str = "disinfolib",
        source_id: str = "kafka",
        source_name: str = "Kafka",
        auto_offset_reset: str = "latest",
        max_poll_records: int = 100,
        poll_timeout_ms: int = 5000,
        consumer_kwargs: Optional[Dict[str, Any]] = None,
        language_hint: Optional[str] = None,
        text_field: Optional[str] = None,
    ) -> None:
        """
        Ініціалізація KafkaSource.

        Args:
            bootstrap_servers:  Адреса брокера або список адрес.
            topics:             Топік або список топіків.
            group_id:           Consumer group ID.
            source_id:          Ідентифікатор джерела.
            source_name:        Назва джерела.
            auto_offset_reset:  "latest" (тільки нові) або "earliest"
                                (з початку).
            max_poll_records:   Максимум записів за один poll.
            poll_timeout_ms:    Таймаут очікування нових записів (мс).
            consumer_kwargs:    Додаткові параметри для KafkaConsumer
                                (ssl_cafile, sasl_mechanism тощо).
            language_hint:      Підказка мови ISO 639-1.
            text_field:         Назва поля з текстом у JSON (якщо None —
                                автовизначення за списком _TEXT_FIELDS).
        """
        super().__init__(source_id=source_id, source_name=source_name)

        if isinstance(bootstrap_servers, str):
            bootstrap_servers = [bootstrap_servers]
        if isinstance(topics, str):
            topics = [topics]

        self.bootstrap_servers = bootstrap_servers
        self.topics = topics
        self.group_id = group_id
        self.auto_offset_reset = auto_offset_reset
        self.max_poll_records = max_poll_records
        self.poll_timeout_ms = poll_timeout_ms
        self.consumer_kwargs = consumer_kwargs or {}
        self.language_hint = language_hint
        self.text_field = text_field

        self._consumer = None

    # ------------------------------------------------------------------ #
    # Ітератор                                                             #
    # ------------------------------------------------------------------ #

    def __iter__(self) -> Iterator[RawMessage]:
        """
        Нескінченний ітератор повідомлень з Kafka.

        Зупиняється тільки при self.close() або помилці.
        """
        consumer = self._get_consumer()

        self.logger.info(
            "Kafka: читаємо топіки %s (servers=%s)",
            self.topics,
            self.bootstrap_servers,
        )

        try:
            while not self._closed:
                records = consumer.poll(
                    timeout_ms=self.poll_timeout_ms,
                    max_records=self.max_poll_records,
                )
                for tp, messages in records.items():
                    for kafka_msg in messages:
                        raw = self._parse_kafka_message(kafka_msg, tp.topic)
                        if raw:
                            yield raw
        except Exception as exc:
            self.logger.error("Kafka: помилка читання — %s", exc)
            raise
        finally:
            self.close()

    # ------------------------------------------------------------------ #
    # Внутрішні методи                                                     #
    # ------------------------------------------------------------------ #

    def _get_consumer(self):
        """Ініціалізує та повертає KafkaConsumer."""
        if self._consumer is not None:
            return self._consumer

        _require_kafka()
        from kafka import KafkaConsumer

        self._consumer = KafkaConsumer(
            *self.topics,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            auto_offset_reset=self.auto_offset_reset,
            enable_auto_commit=True,
            value_deserializer=lambda v: _safe_json(v),
            **self.consumer_kwargs,
        )
        return self._consumer

    def _parse_kafka_message(self, kafka_msg, topic: str) -> Optional[RawMessage]:
        """
        Конвертує Kafka record в RawMessage.

        Очікує JSON-значення з полями text/content/body тощо.
        Якщо значення — строка, вважається текстом напряму.
        """
        value = kafka_msg.value

        if isinstance(value, str):
            # Просто рядок
            if not value.strip():
                return None
            return self._make_message(
                text=value,
                extra={"kafka_topic": topic, "kafka_offset": kafka_msg.offset},
                language_hint=self.language_hint,
            )

        if not isinstance(value, dict):
            self.logger.debug("Kafka: пропускаємо не-dict значення: %s", type(value))
            return None

        # Знаходимо поле з текстом
        text = ""
        if self.text_field:
            text = str(value.get(self.text_field, "")).strip()
        else:
            for field in _TEXT_FIELDS:
                candidate = value.get(field, "")
                if candidate:
                    text = str(candidate).strip()
                    break

        if not text:
            self.logger.debug("Kafka: пропускаємо повідомлення без тексту (offset=%d)", kafka_msg.offset)
            return None

        # Заголовок
        title: Optional[str] = None
        for field in _TITLE_FIELDS:
            candidate = value.get(field, "")
            if candidate:
                title = str(candidate).strip()
                break

        # URL
        url: Optional[str] = None
        for field in _URL_FIELDS:
            candidate = value.get(field, "")
            if candidate:
                url = str(candidate).strip()
                break

        # Автор
        author: Optional[str] = None
        for field in _AUTHOR_FIELDS:
            candidate = value.get(field, "")
            if candidate:
                author = str(candidate).strip()
                break

        # Дата
        published_at: Optional[datetime] = None
        for field in _DATE_FIELDS:
            candidate = value.get(field)
            if candidate:
                published_at = _parse_datetime(candidate)
                break

        # Підказка мови
        lang_hint = value.get("language") or value.get("lang") or self.language_hint

        extra: Dict[str, Any] = {
            "kafka_topic": topic,
            "kafka_partition": kafka_msg.partition,
            "kafka_offset": kafka_msg.offset,
        }
        # Зберігаємо решту полів у extra
        known_fields = set(_TEXT_FIELDS + _TITLE_FIELDS + _URL_FIELDS + _AUTHOR_FIELDS + _DATE_FIELDS + ("language", "lang"))
        for k, v in value.items():
            if k not in known_fields:
                extra[k] = v

        return self._make_message(
            text=text,
            title=title,
            url=url,
            author=author,
            published_at=published_at,
            language_hint=lang_hint,
            extra=extra,
        )

    # ------------------------------------------------------------------ #
    # Lifecycle                                                            #
    # ------------------------------------------------------------------ #

    def close(self) -> None:
        """Закриває Kafka consumer."""
        super().close()
        if self._consumer is not None:
            try:
                self._consumer.close()
                self.logger.debug("Kafka consumer закрито.")
            except Exception as exc:
                self.logger.warning("Kafka: помилка закриття consumer — %s", exc)
            self._consumer = None


# ------------------------------------------------------------------ #
# Утиліти                                                              #
# ------------------------------------------------------------------ #


def _require_kafka() -> None:
    """Перевіряє наявність kafka-python."""
    try:
        import kafka  # noqa: F401
    except ImportError as e:
        raise ImportError(
            "kafka-python не встановлено. Виконайте: pip install disinfolib[kafka]"
        ) from e


def _safe_json(raw: bytes) -> Any:
    """Десеріалізує JSON або повертає рядок якщо не вдалося."""
    try:
        return json.loads(raw.decode("utf-8", errors="ignore"))
    except (json.JSONDecodeError, AttributeError):
        return raw.decode("utf-8", errors="ignore") if isinstance(raw, bytes) else raw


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
        for fmt in (
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%SZ",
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
