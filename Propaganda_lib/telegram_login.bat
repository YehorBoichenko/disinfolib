@echo off
chcp 65001 >nul
echo ============================================================
echo  Propaganda Detection System - Авторизацiя Telegram
echo ============================================================
echo.
cd /d "%~dp0"
if not exist ".env" (
    echo [ПОМИЛКА] Файл .env не знайдено. Спочатку запустiть install.bat
    pause
    exit /b 1
)
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" telegram_login.py
) else (
    echo [!] venv не знайдено, запуск через системний python
    python telegram_login.py
)
pause
