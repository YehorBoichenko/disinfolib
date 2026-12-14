@echo off
chcp 65001 >nul
echo ============================================================
echo  Propaganda Detection System ^— Встановлення
echo ============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ПОМИЛКА] Python не знайдено.
    echo Завантажте Python 3.11+ з https://python.org
    echo При встановленні поставте галочку "Add Python to PATH"
    pause & exit /b 1
)
python --version
echo.

cd /d "%~dp0"
echo [1/4] Віртуальне середовище venv...
if not exist "venv\Scripts\python.exe" (
    python -m venv venv
    if errorlevel 1 ( echo [ПОМИЛКА] не вдалося створити venv & pause & exit /b 1 )
    echo [OK] venv створено
) else (
    echo [OK] venv знайдено
)
set "PY=venv\Scripts\python.exe"

echo.
echo [2/4] Встановлення disinfolib...
if exist "..\disinfolib\pyproject.toml" (
    "%PY%" -m pip install -e "..\disinfolib[ml,telegram]"
) else (
    echo [!] disinfolib не знайдено поруч, встановлюємо з PyPI...
    "%PY%" -m pip install "disinfolib[ml,telegram]"
)
if errorlevel 1 ( echo [ПОМИЛКА] disinfolib & pause & exit /b 1 )

echo.
echo [3/4] Встановлення залежностей застосунку...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 ( echo [ПОМИЛКА] requirements.txt & pause & exit /b 1 )

echo.
echo [4/4] Налаштування конфігурації...
if not exist ".env" (
    copy .env.example .env
    echo [!] Створено .env з шаблону. Заповніть API ключі у файлі .env
    echo     Обов'язково: KIMI_API_KEY
    echo     Резерв:      GEMINI_API_KEY, OPENROUTER_API_KEY
) else (
    echo [OK] .env знайдено
)

echo.
echo ============================================================
echo  Готово! Запустіть: start.bat
echo ============================================================
pause
