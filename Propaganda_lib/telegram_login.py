#!/usr/bin/env python3
"""Одноразова авторизація Telegram для колектора каналів.

Створює файл сесії data/telegram.session. Після цього сервер (run.py)
читає канали без повторного входу. Запускати повторно потрібно лише
якщо сесію видалено або завершено в Telegram (Налаштування → Пристрої).

Два способи входу:
  1. QR-код (за замовчуванням) — скануєте QR телефоном, код не потрібен.
  2. Код підтвердження — приходить у чат «Telegram» у застосунку.
"""
import asyncio
import getpass
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
# Той самий шлях, що й SESSION_PATH у src/collectors/telegram_collector.py
SESSION_PATH = str(ROOT / "data" / "telegram")
QR_FILE = ROOT / "data" / "telegram_qr.svg"


def _show_qr(url: str) -> None:
    """Показує QR у консолі і відкриває його як SVG у браузері (консольний часто не сканується)."""
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(border=2)
    qr.add_data(url)
    qr.make(fit=True)
    try:
        qr.print_ascii(invert=True)
    except Exception:
        pass  # консоль без підтримки символів — лишається SVG

    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathFillImage).save(str(QR_FILE))
    print(f"QR також збережено у {QR_FILE} — відкриваю у браузері...")
    try:
        os.startfile(str(QR_FILE))  # Windows
    except Exception:
        print("Відкрийте цей файл вручну, якщо він не відкрився.")


async def _password_step(client) -> None:
    """Двоетапна перевірка: пароль хмарного сховища Telegram."""
    pwd = getpass.getpass("На акаунті увімкнено двоетапну перевірку. Введіть пароль (символи не відображаються): ")
    await client.sign_in(password=pwd)


async def _login_qr(client) -> None:
    from telethon.errors import SessionPasswordNeededError

    print("\nНа телефоні: Telegram → Налаштування → Пристрої → «Підключити пристрій»")
    print("і відскануйте QR-код. Код живе ~30 секунд, потім буде показано новий.\n")

    qr = await client.qr_login()
    while True:
        _show_qr(qr.url)
        try:
            await qr.wait(timeout=30)
            break
        except asyncio.TimeoutError:
            print("\nQR застарів, генерую новий...\n")
            await qr.recreate()
        except SessionPasswordNeededError:
            await _password_step(client)
            break

    try:
        QR_FILE.unlink()
    except OSError:
        pass


async def _login_code(client, phone) -> None:
    print("\nTelegram надішле код у чат «Telegram» у застосунку (не SMS).")
    print("Не пересилайте код нікому — інакше Telegram заблокує вхід.\n")
    # start() інтерактивно питає номер (якщо не задано), код і 2FA-пароль
    await client.start(phone=phone)


async def main() -> int:
    load_dotenv(ROOT / ".env")
    api_id = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    phone = os.getenv("TELEGRAM_PHONE", "").strip() or None

    if not api_id or not api_hash:
        print("[ПОМИЛКА] Заповніть TELEGRAM_API_ID і TELEGRAM_API_HASH у файлі .env")
        print("          Отримати: https://my.telegram.org -> API development tools")
        return 1

    from telethon import TelegramClient

    (ROOT / "data").mkdir(exist_ok=True)
    client = TelegramClient(SESSION_PATH, int(api_id), api_hash)

    print("Підключення до Telegram...")
    await client.connect()

    if await client.is_user_authorized():
        me = await client.get_me()
        print(f"[OK] Вже авторизовано як: {me.first_name or ''} (@{me.username or '-'})")
        await client.disconnect()
        return 0

    print("\nСпосіб входу:")
    print("  1 - QR-код (рекомендовано, код підтвердження не потрібен)")
    print("  2 - код підтвердження в застосунку Telegram")
    choice = input("Ваш вибір [1]: ").strip() or "1"

    if choice == "2":
        await _login_code(client, phone)
    else:
        await _login_qr(client)

    me = await client.get_me()
    print(f"\n[OK] Авторизовано як: {me.first_name or ''} (@{me.username or '-'})")
    print(f"     Сесію збережено: {SESSION_PATH}.session")
    print("     Тепер запустіть (або перезапустіть) start.bat")
    await client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
