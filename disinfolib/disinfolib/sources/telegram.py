"""
TelegramSource — джерело даних з Telegram каналів.

Потребує: pip install disinfolib[telegram]   (telethon>=1.34)

Два режими роботи:
  - history:   Збирає останні N повідомлень з каналу і зупиняється.
  - realtime:  Нескінченний цикл — слухає нові повідомлення через
               polling (iter_messages з min_id).

ВАЖЛИВО: TelegramSource є async-only джерелом. Для синхронного
використання застосовується asyncio.run() або event loop поточного потоку.
Синхронний __iter__ буде запускати asyncio event loop автоматично.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import AsyncIterator, Iterator, List, Optional, Set

from disinfolib.models.message import RawMessage
from disinfolib.sources.base import BaseSource

logger = logging.getLogger(__name__)


class TelegramSource(BaseSource):
    """
    Джерело повідомлень з Telegram каналів через Telethon.

    Приклад:
        source = TelegramSource(
            api_id=12345678,
            api_hash="abc123...",
            channels=["@unian", "@ukrpravda_news"],
            mode="history",
            history_limit=100,
        )
        for msg in source:           # синхронне використання
            print(msg.text)

        async for msg in source:     # асинхронне
            print(msg.text)

    Сесія telethon зберігається у файлі {session_name}.session.
    При першому запуску потребує авторизації (введення номера телефону
    та коду підтвердження).
    """

    source_type = "telegram"

    def __init__(
        self,
        api_id: int,
        api_hash: str,
        channels: List[str],
        *,
        phone: Optional[str] = None,
        session_name: str = "disinfolib_telegram",
        source_id: str = "telegram",
        source_name: str = "Telegram",
        mode: str = "history",
        history_limit: int = 100,
        poll_interval: int = 60,
        language_hint: Optional[str] = None,
    ) -> None:
        """
        Ініціалізація TelegramSource.

        Args:
            api_id:        Telegram API ID (з my.telegram.org).
            api_hash:      Telegram API Hash.
            channels:      Список username каналів (з @ або без).
            phone:         Номер телефону для авторизації (+380XXXXXXXXX).
            session_name:  Ім'я файлу сесії Telethon (без .session).
            source_id:     Ідентифікатор джерела.
            source_name:   Назва джерела.
            mode:          "history" — зібрати і зупинитись;
                           "realtime" — нескінченний polling.
            history_limit: Максимум повідомлень на канал (mode="history").
            poll_interval: Інтервал між перевірками нових повідомлень
                           (mode="realtime"), секунди.
            language_hint: Підказка мови ISO 639-1.
        """
        super().__init__(source_id=source_id, source_name=source_name)

        self.api_id = api_id
        self.api_hash = api_hash
        self.channels = [_normalize_channel(c) for c in channels]
        self.phone = phone
        self.session_name = session_name
        self.mode = mode
        self.history_limit = history_limit
        self.poll_interval = poll_interval
        self.language_hint = language_hint

        self._client = None
        self._max_ids: dict[str, int] = {}   # channel → last seen id

    # ------------------------------------------------------------------ #
    # Синхронний API                                                       #
    # ------------------------------------------------------------------ #

    def __iter__(self) -> Iterator[RawMessage]:
        """
        Синхронна обгортка над async ітератором.

        Запускає нову asyncio event loop (або використовує вже наявну).
        """
        _require_telethon()

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # Ми всередині running event loop (наприклад, Jupyter)
                # Не можна використовувати run_until_complete — краще
                # попередити і використати asyncio.ensure_future
                raise RuntimeError(
                    "TelegramSource.__iter__ не можна використовувати всередині "
                    "async контексту. Використовуйте 'async for msg in source:'"
                )
        except RuntimeError as e:
            if "no current event loop" in str(e):
                loop = asyncio.new_event_loop()
            else:
                raise

        queue: asyncio.Queue[Optional[RawMessage]] = asyncio.Queue()

        async def _producer():
            async for msg in self._aiter_messages():
                await queue.put(msg)
            await queue.put(None)  # sentinel

        async def _run():
            task = asyncio.ensure_future(_producer())
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
            await task

        # Запускаємо generator через loop.run_until_complete
        gen = _run()
        try:
            while True:
                try:
                    msg = loop.run_until_complete(gen.__anext__())
                    yield msg
                except StopAsyncIteration:
                    break
        finally:
            loop.close()

    # ------------------------------------------------------------------ #
    # Асинхронний API                                                      #
    # ------------------------------------------------------------------ #

    async def __aiter__(self) -> AsyncIterator[RawMessage]:
        """Асинхронний ітератор повідомлень."""
        _require_telethon()
        async for msg in self._aiter_messages():
            yield msg

    async def _aiter_messages(self) -> AsyncIterator[RawMessage]:
        """Внутрішній async генератор."""
        from telethon import TelegramClient
        from telethon.tl.types import Message as TgMessage

        async with TelegramClient(
            self.session_name, self.api_id, self.api_hash
        ) as client:
            if self.phone:
                await client.start(phone=self.phone)
            else:
                await client.start()

            self._client = client
            self.logger.info(
                "Telegram: підключено (%d каналів, mode=%s)",
                len(self.channels),
                self.mode,
            )

            if self.mode == "history":
                async for msg in self._collect_history(client, TgMessage):
                    yield msg
            else:
                async for msg in self._collect_realtime(client, TgMessage):
                    yield msg

    async def _collect_history(self, client, TgMessage) -> AsyncIterator[RawMessage]:
        """Режим: зібрати N останніх повідомлень з кожного каналу."""
        for channel in self.channels:
            self.logger.debug("Telegram: history з %s", channel)
            try:
                async for tg_msg in client.iter_messages(
                    channel, limit=self.history_limit
                ):
                    if not isinstance(tg_msg, TgMessage):
                        continue
                    raw = self._convert(channel, tg_msg)
                    if raw:
                        yield raw
            except Exception as exc:
                self.logger.error("Telegram %s: %s", channel, exc)

    async def _collect_realtime(self, client, TgMessage) -> AsyncIterator[RawMessage]:
        """Режим: постійне polling нових повідомлень."""
        # Спочатку ініціалізуємо max_ids — щоб не повторювати старі
        for channel in self.channels:
            try:
                msgs = await client.get_messages(channel, limit=1)
                if msgs:
                    self._max_ids[channel] = msgs[0].id
                else:
                    self._max_ids[channel] = 0
            except Exception as exc:
                self.logger.warning("Telegram %s: init max_id — %s", channel, exc)
                self._max_ids[channel] = 0

        self.logger.info("Telegram realtime: слухаємо %d каналів", len(self.channels))

        while not self._closed:
            for channel in self.channels:
                try:
                    min_id = self._max_ids.get(channel, 0)
                    new_max = min_id
                    async for tg_msg in client.iter_messages(
                        channel, min_id=min_id, limit=100
                    ):
                        if not isinstance(tg_msg, TgMessage):
                            continue
                        raw = self._convert(channel, tg_msg)
                        if raw:
                            yield raw
                        if tg_msg.id > new_max:
                            new_max = tg_msg.id
                    self._max_ids[channel] = new_max
                except Exception as exc:
                    self.logger.error("Telegram %s: polling — %s", channel, exc)

            await asyncio.sleep(self.poll_interval)

    # ------------------------------------------------------------------ #
    # Конвертація повідомлення                                             #
    # ------------------------------------------------------------------ #

    def _convert(self, channel: str, tg_msg) -> Optional[RawMessage]:
        """Конвертує Telegram повідомлення в RawMessage."""
        text = (tg_msg.message or "").strip()
        if not text:
            return None

        title = text[:100] if len(text) > 100 else text
        url = f"https://t.me/{channel.lstrip('@')}/{tg_msg.id}"

        published_at: Optional[datetime] = None
        if tg_msg.date:
            try:
                published_at = tg_msg.date.replace(tzinfo=timezone.utc)
            except Exception:
                pass

        forwarded_from: Optional[str] = None
        if tg_msg.forward:
            if getattr(tg_msg.forward, "from_name", None):
                forwarded_from = tg_msg.forward.from_name
            elif getattr(tg_msg.forward, "chat", None):
                forwarded_from = getattr(tg_msg.forward.chat, "username", None)

        extra: dict = {
            "tg_id": tg_msg.id,
            "channel": channel,
            "views": getattr(tg_msg, "views", None),
            "forwards": getattr(tg_msg, "forwards", None),
            "has_media": tg_msg.media is not None,
            "is_reply": tg_msg.reply_to is not None,
        }
        if forwarded_from:
            extra["forwarded_from"] = forwarded_from

        return self._make_message(
            text=text,
            title=title,
            url=url,
            published_at=published_at,
            language_hint=self.language_hint,
            extra=extra,
        )

    def close(self) -> None:
        """Закриває Telegram клієнт і зупиняє ітератор."""
        super().close()
        if self._client and self._client.is_connected():
            try:
                asyncio.get_event_loop().run_until_complete(
                    self._client.disconnect()
                )
            except Exception:
                pass


# ------------------------------------------------------------------ #
# Утиліти                                                              #
# ------------------------------------------------------------------ #


def _normalize_channel(name: str) -> str:
    """Нормалізує username каналу: з @ або без — обидва варіанти."""
    name = name.strip()
    if not name.startswith("@"):
        return "@" + name
    return name


def _require_telethon() -> None:
    """Перевіряє наявність telethon."""
    try:
        import telethon  # noqa: F401
    except ImportError as e:
        raise ImportError(
            "telethon не встановлено. Виконайте: pip install disinfolib[telegram]"
        ) from e
