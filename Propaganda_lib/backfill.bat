@echo off
chcp 65001 >nul
echo Запуск дозаповнення AI-аналiзу для ранiших статей...
echo.
cd /d "%~dp0"
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" backfill_gemini.py
) else (
    echo [!] venv не знайдено, запуск через системний python
    python backfill_gemini.py
)
pause
