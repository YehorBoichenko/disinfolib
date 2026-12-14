@echo off
chcp 65001 >nul
echo ============================================================
echo  Disinformation Detection System - Запуск
echo ============================================================
echo.
cd /d "%~dp0"
if not exist ".env" (
    echo [ПОМИЛКА] Файл .env не знайдено. Спочатку запустiть install.bat
    pause
    exit /b 1
)
echo Сервер: http://localhost:8000
echo Довiдка: http://localhost:8000/help
echo Зупинка: Ctrl+C
echo.
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" run.py
) else (
    echo [!] venv не знайдено, запуск через системний python
    python run.py
)
pause
