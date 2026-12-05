"""Точка входу консольного виконуваного файла (PyInstaller): ``mcunc.exe`` = ``python -m mcunc``."""

import multiprocessing

from mcunc.inbound.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
