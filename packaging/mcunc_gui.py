"""Точка входу виконуваного файла GUI (PyInstaller): ``mcunc-gui.exe``; з ``--engine`` — ядро."""

from mcunc.gui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
