import asyncio
import hashlib
import os
from pathlib import Path
from typing import Callable, List, Optional

from ..storage.database import save_message, message_exists
from ..utils.config_loader import config
from ..utils.logger import get_logger
from .google_news_collector import score_text_async, _analyze_ai_background

logger = get_logger(__name__)

# Файл сесії Telethon (data/telegram.session). Створюється скриптом telegram_login.py
SESSION_PATH = str(Path(__file__).resolve().parents[2] / "data" / "telegram")


def telegram_credentials() -> Optional[tuple]:
    """(api_id, api_hash, phone) з .env або None, якщо не заповнено."""
    api_id = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    phone = os.getenv("TELEGRAM_PHONE", "").strip() or None
    if not api_id or not api_hash:
        return None
    try:
        return int(api_id), api_hash, phone
    except ValueError:
        logger.error("TELEGRAM_API_ID має бути числом")
        return None


class TelegramCollector:
    """Збирач постів з публічних Telegram-каналів через disinfolib.TelegramSource.

    Працює як RSS-колектор: кожні poll_interval секунд читає останні
    messages_per_channel постів кожного каналу і аналізує лише нові
    (дедуплікація по БД — безпечно для перезапусків).
    """

    def __init__(self, on_message: Optional[Callable] = None):
        self._channels: List[str] = config.get("data_sources.telegram.channels", []) or []
        self._poll_interval = config.get("data_sources.telegram.poll_interval_seconds", 120)
        self._per_channel = config.get("data_sources.telegram.messages_per_channel", 20)
        self._running = False
        self._on_message = on_message

    async def _is_authorized(self, api_id: int, api_hash: str) -> bool:
        """Перевіряє сесію без інтерактивного входу.

        TelegramSource викликає client.start(), який на неавторизованій сесії
        чекає введення коду з клавіатури — сервер би завис. Тому перевіряємо заздалегідь.
        """
        from telethon import TelegramClient

        client = TelegramClient(SESSION_PATH, api_id, api_hash)
        try:
            await client.connect()
            return await client.is_user_authorized()
        finally:
            await client.disconnect()

    async def collect(self, api_id: int, api_hash: str, phone: Optional[str]) -> int:
        from disinfolib import TelegramSource

        source = TelegramSource(
            api_id=api_id,
            api_hash=api_hash,
            channels=self._channels,
            phone=phone,
            session_name=SESSION_PATH,
            mode="history",
            history_limit=self._per_channel,
        )

        new_count = 0
        async for raw in source:
            try:
                uid = hashlib.sha256(raw.url.encode()).hexdigest()[:16]
                if message_exists(uid) or not raw.is_valid():
                    continue

                result, analysis = await score_text_async(raw.text, lane="telegram")
                channel = raw.extra.get("channel", "")

                msg = {
                    "id": uid,
                    "source_type": "telegram",
                    "source_name": channel,
                    "title": raw.title,
                    "content": raw.text,
                    "url": raw.url,
                    "published_at": raw.published_at.isoformat() if raw.published_at else None,
                    "views_count": raw.extra.get("views") or 0,
                    "forwards_count": raw.extra.get("forwards") or 0,
                    **analysis,
                }

                save_message(msg)
                new_count += 1

                # url=None — AI аналізує сам текст поста, без завантаження сторінки t.me
                asyncio.create_task(_analyze_ai_background(uid, raw.text, None, result.language, lane="telegram"))

                if self._on_message:
                    await self._on_message(msg)

            except Exception as e:
                logger.error(f"Telegram: помилка обробки поста {raw.url}: {e}")

        if new_count:
            logger.info(f"Telegram: зібрано {new_count} нових постів")
        return new_count

    async def start(self) -> None:
        creds = telegram_credentials()
        if not creds:
            logger.warning("Telegram: TELEGRAM_API_ID / TELEGRAM_API_HASH не задані в .env — колектор вимкнено")
            return
        if not self._channels:
            logger.warning("Telegram: список каналів порожній (data_sources.telegram.channels) — колектор вимкнено")
            return

        api_id, api_hash, phone = creds
        try:
            authorized = await self._is_authorized(api_id, api_hash)
        except Exception as e:
            logger.error(f"Telegram: не вдалося підключитися: {type(e).__name__}: {e}")
            return
        if not authorized:
            logger.warning("Telegram: сесія не авторизована — запустіть telegram_login.bat і перезапустіть сервер")
            return

        self._running = True
        logger.info(f"Telegram збирач запущено (інтервал: {self._poll_interval}с, каналів: {len(self._channels)})")
        while self._running:
            try:
                await self.collect(api_id, api_hash, phone)
                await asyncio.sleep(self._poll_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Telegram: помилка в циклі збору: {type(e).__name__}: {e}")
                await asyncio.sleep(self._poll_interval)

    async def stop(self) -> None:
        self._running = False
        logger.info("Telegram збирач зупинено")
