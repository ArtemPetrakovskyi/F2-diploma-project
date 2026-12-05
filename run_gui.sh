#!/usr/bin/env sh
# Запуск GUI з вихідного коду (Linux / macOS): перший запуск створює .venv і встановлює залежності.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install --require-hashes -r requirements-dev.lock
    .venv/bin/python -m pip install --no-deps -e .
fi
exec .venv/bin/python -m mcunc.gui.app "$@"
