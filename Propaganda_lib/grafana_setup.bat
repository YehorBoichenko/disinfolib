@echo off
chcp 65001 >nul
echo ============================================================
echo  Disinformation Detection System - налаштування Grafana
echo ============================================================
echo.
net session >nul 2>&1
if errorlevel 1 (
    echo [ПОМИЛКА] Потрібні права адміністратора.
    echo Клацнiть правою кнопкою на grafana_setup.bat - "Запуск вiд iменi адмiнiстратора"
    pause
    exit /b 1
)
cd /d "%~dp0"
set "GF=C:\Program Files\GrafanaLabs\grafana"
if not exist "%GF%\bin\grafana.exe" (
    echo [ПОМИЛКА] Grafana не встановлена. Виконайте: winget install GrafanaLabs.Grafana.OSS
    pause
    exit /b 1
)

echo [1/3] Плагiн SQLite для Grafana (у теку проєкту grafana\plugins)...
if exist "grafana\plugins\frser-sqlite-datasource\plugin.json" (
    echo [OK] плагiн уже встановлено
) else (
    "%GF%\bin\grafana.exe" cli --homepath "%GF%" --pluginsDir "%~dp0grafana\plugins" plugins install frser-sqlite-datasource
)
if not exist "grafana\plugins\frser-sqlite-datasource\plugin.json" ( echo [ПОМИЛКА] плагiн не встановився & pause & exit /b 1 )

echo.
echo [2/3] Провiжнiнг джерела даних i дашборду...
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" grafana\setup_grafana.py
) else (
    python grafana\setup_grafana.py
)
if errorlevel 1 ( echo [ПОМИЛКА] провiжнiнг & pause & exit /b 1 )

echo.
echo [3/3] Перезапуск служби Grafana...
net stop Grafana >nul 2>&1
net start Grafana
if errorlevel 1 ( echo [ПОМИЛКА] служба Grafana & pause & exit /b 1 )

echo.
echo ============================================================
echo  Готово! Вiдкрийте http://localhost:3000
echo  Дашборд: Dashboards - Disinformation Detection - огляд
echo  (перегляд без входу; редагування - логiн admin / admin)
echo ============================================================
pause
