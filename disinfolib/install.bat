@echo off
chcp 65001 >nul
echo ============================================================
echo  disinfolib - Встановлення
echo ============================================================
echo.
python --version >nul 2>&1
if errorlevel 1 (
    echo [ПОМИЛКА] Python не знайдено. Завантажте з https://python.org
    pause & exit /b 1
)
python --version
echo.
echo Встановлення disinfolib з ML-детектором...
echo (Перший запуск завантажить ML-модель ~280 MB)
echo.
cd /d "%~dp0"
pip install -e ".[ml]"
if errorlevel 1 ( echo [ПОМИЛКА] Встановлення не вдалося & pause & exit /b 1 )
echo.
echo ============================================================
echo  Готово! Перевiрка:
echo  python -c "from disinfolib import TextAnalyzer; print(TextAnalyzer().detector_names)"
echo ============================================================
pause
