"""
Алерти в Telegram-бот про статті з високим пріоритетом (за замовчуванням — critical).

Потрібні змінні в .env: TELEGRAM_BOT_TOKEN, TELEGRAM_ALERT_CHAT_ID.
Без них алерти мовчки вимкнені. Налаштування — config.yaml, розділ alerts.telegram.

Перевірка з командного рядка (з теки застосунку):
    venv\\Scripts\\python.exe -m src.alerts.telegram_alerts            # тестове повідомлення
    venv\\Scripts\\python.exe -m src.alerts.telegram_alerts --find-chat # показати chat id
"""

import asyncio
import html
import os
import sys
from typing import Optional, Set

import aiohttp

from ..storage.database import get_message_by_id
from ..utils.config_loader import config
from ..utils.logger import get_logger

logger = get_logger(__name__)

_API = "https://api.telegram.org/bot{token}/{method}"
_PRIORITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}

_sent: Set[str] = set()      # id статей, про які вже надіслано алерт (у межах процесу)
_send_lock: Optional[asyncio.Lock] = None


def _settings() -> Optional[dict]:
    """Налаштування або None, якщо алерти вимкнені / не налаштовані."""
    if not config.get("alerts.telegram.enabled", True):
        return None
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_ALERT_CHAT_ID", "").strip()
    if not token or not chat_id:
        return None
    return {
        "token": token,
        "chat_id": chat_id,
        "min_priority": config.get("alerts.telegram.min_priority", "critical"),
        "dashboard_url": config.get("alerts.telegram.dashboard_url", "http://localhost:8000").rstrip("/"),
    }


async def _call(token: str, method: str, payload: dict) -> dict:
    """Виклик Bot API. Токен є в URL, тому URL і текст винятків aiohttp ніколи не логуються."""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                _API.format(token=token, method=method),
                json=payload,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
                data = await r.json(content_type=None)
                if not data.get("ok"):
                    logger.error(f"Telegram-алерт: HTTP {r.status}: {data.get('description', '')}")
                return data
    except Exception as e:
        logger.error(f"Telegram-алерт: не вдалося надіслати ({type(e).__name__})")
        return {"ok": False}


def _format(msg: dict, dashboard_url: str) -> str:
    def e(v) -> str:
        return html.escape(str(v or ""))

    det = msg.get("detector_scores") or {}
    techniques = ", ".join((msg.get("detected_techniques") or [])[:6]) or "—"
    lines = [
        f"🚨 <b>{e(msg.get('priority', '')).upper()}</b> · score {float(msg.get('ensemble_score') or 0):.2f}",
        f"<b>{e(msg.get('title'))}</b>",
        f"Джерело: {e(msg.get('source_name'))}",
        f"Детектори: rule {float(det.get('rule_based', 0)):.2f} · ML {float(det.get('ml', 0)):.2f}"
        f" · AI {float(msg.get('ai_score') or 0):.2f}",
        f"Техніки: {e(techniques)}",
    ]
    explanation = (msg.get("ai_explanation") or "").strip()
    if explanation:
        if len(explanation) > 600:
            explanation = explanation[:600].rsplit(" ", 1)[0] + "…"
        lines.append(f"\n<i>{e(explanation)}</i>")
    lines.append(f"\n<a href=\"{e(dashboard_url)}/article/{e(msg.get('id'))}\">Картка статті</a>")
    if msg.get("url"):
        lines.append(f"<a href=\"{e(msg['url'])}\">Оригінал</a>")
    return "\n".join(lines)


async def maybe_alert(msg_id: str) -> None:
    """Надсилає алерт, якщо поточний пріоритет статті не нижчий за min_priority. Не кидає винятків."""
    global _send_lock
    try:
        s = _settings()
        if not s or msg_id in _sent:
            return
        msg = get_message_by_id(msg_id)
        if not msg:
            return
        if _PRIORITY_RANK.get(msg.get("priority"), 0) < _PRIORITY_RANK.get(s["min_priority"], 3):
            return

        _sent.add(msg_id)
        if _send_lock is None:
            _send_lock = asyncio.Lock()
        async with _send_lock:  # Bot API: не частіше ~1 повідомлення/с в один чат
            data = await _call(s["token"], "sendMessage", {
                "chat_id": s["chat_id"],
                "text": _format(msg, s["dashboard_url"]),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
            await asyncio.sleep(1.1)
        if data.get("ok"):
            logger.info(f"Telegram-алерт надіслано: {msg_id} ({msg.get('priority')})")
    except Exception as e:
        logger.error(f"Telegram-алерт {msg_id}: {type(e).__name__}")


# ─── Перевірка з командного рядка ─────────────────────────────────────────────

async def _cli(find_chat: bool) -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_ALERT_CHAT_ID", "").strip()
    if not token:
        print("[ПОМИЛКА] TELEGRAM_BOT_TOKEN не задано в .env (створіть бота через @BotFather)")
        return 1

    if find_chat or not chat_id:
        data = await _call(token, "getUpdates", {})
        chats = {}
        for upd in data.get("result", []):
            m = upd.get("message") or upd.get("channel_post") or {}
            c = m.get("chat") or {}
            if c.get("id") is not None:
                chats[c["id"]] = c.get("title") or c.get("username") or c.get("first_name") or ""
        if not chats:
            print("Чатів не знайдено. Напишіть боту будь-яке повідомлення (або додайте його в групу) і повторіть.")
            return 1
        print("Знайдені чати — скопіюйте потрібний id у TELEGRAM_ALERT_CHAT_ID:")
        for cid, name in chats.items():
            print(f"  {cid}  {name}")
        return 0

    data = await _call(token, "sendMessage", {
        "chat_id": chat_id,
        "text": "✅ Тестове повідомлення: алерти Propaganda Detection System налаштовано.",
    })
    print("[OK] Тестове повідомлення надіслано" if data.get("ok") else "[ПОМИЛКА] Не вдалося — див. лог вище")
    return 0 if data.get("ok") else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(_cli("--find-chat" in sys.argv)))
