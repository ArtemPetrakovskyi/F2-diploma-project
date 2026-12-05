@echo off
rem Запуск GUI з вихідного коду у Windows: перший запуск створює .venv і встановлює залежності з lock-файлу.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Створення віртуального середовища .venv ...
    py -3.13 -m venv .venv 2>nul || python -m venv .venv || goto :error
    ".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :error
    ".venv\Scripts\python.exe" -m pip install --require-hashes -r requirements-dev.lock || goto :error
    ".venv\Scripts\python.exe" -m pip install --no-deps -e . || goto :error
)
start "" ".venv\Scripts\pythonw.exe" -m mcunc.gui.app %*
exit /b 0
:error
echo Не вдалося підготувати середовище. Потрібен Python 3.13 x64 (https://www.python.org/downloads/).
pause
exit /b 1
