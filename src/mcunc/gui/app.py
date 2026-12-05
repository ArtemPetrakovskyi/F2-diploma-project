"""Desktop GUI (PySide6): клієнт Compute Engine (SRS-IF-01; SRS-FUN-50…54).

GUI запускає Compute Engine дочірнім процесом (``mcunc serve``) і спілкується з ним JSON-RPC 2.0
через stdio (QProcess, анонімні pipe). Обчислення не виконуються в потоці Qt, тож event loop
лишається вільним (SRS-NFR-UI-01). Вибірки для гістограм GUI читає напряму з БД через
``mcunc.readmodel`` (``mode=ro``).

У зібраному виконуваному файлі (PyInstaller) той самий exe запускає і ядро: аргумент ``--engine``
перемикає його в режим CLI (``MCUncertainty.exe --engine serve``), а ``--smoke-test звіт.json``
виконує димовий тест зібраного застосунку (``mcunc.gui.smoke``).
"""

from __future__ import annotations

import multiprocessing
import os
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtCore import QSettings


def engine_options(args: list[str], settings: QSettings | None) -> tuple[str, str, str | None]:
    """Режим доступу, профіль і каталог плагінів: аргументи --user/--guest мають пріоритет над QSettings."""
    if "--user" in args or "--guest" in args:
        mode = "user" if "--user" in args else "guest"
    else:
        mode = str(settings.value("mode", "guest")) if settings is not None else "guest"
    if settings is None:
        return mode, "default", None
    return mode, str(settings.value("profile", "default")), str(settings.value("plugins", "")) or None


def _ensure_std_streams() -> None:
    """Застосунок без консолі (PyInstaller windowed, pythonw) не має stdout / stderr у процесах, запущених
    без перенаправлення, зокрема в робочих процесах пулу (spawn). Запис у None-потік завершував робочий
    процес винятком ще до ініціалізатора, і пул ядра чекав на нього безкінечно. Порожні потоки
    замінюються на os.devnull; з MCUNC_TRACE_HANG — на файл logs/stderr-<pid>.txt для діагностики."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    target = os.devnull
    home = os.environ.get("MCUNC_HOME")
    if os.environ.get("MCUNC_TRACE_HANG") and home:
        os.makedirs(os.path.join(home, "logs"), exist_ok=True)
        target = os.path.join(home, "logs", f"stderr-{os.getpid()}.txt")
    stream = open(target, "w", encoding="utf-8")  # noqa: SIM115 - живе до завершення процесу
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def main(argv: list[str] | None = None) -> int:
    _ensure_std_streams()
    multiprocessing.freeze_support()
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--engine":
        from mcunc.inbound.cli import main as cli_main

        return cli_main(args[1:])

    smoke = args[args.index("--smoke-test") + 1] if "--smoke-test" in args[:-1] else ""
    if smoke:  # перший запис ще до імпорту Qt: якщо звіту немає взагалі, процес не стартував
        from pathlib import Path

        Path(smoke).write_text('{"ok": false, "stages": [{"stage": "process started"}]}', encoding="utf-8")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from mcunc.gui import theme
    from mcunc.gui.client import EngineClient
    from mcunc.gui.main_window import MainWindow

    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    app.setApplicationName("MC Uncertainty")
    app.setOrganizationName("mcunc")
    settings = None if smoke else QSettings("mcunc", "gui")
    mode, profile, plugins = engine_options(args, settings)
    theme.apply(app, theme.LIGHT)  # type: ignore[arg-type]
    client = EngineClient(mode, profile=profile, plugins_dir=plugins)
    window = MainWindow(client, settings)
    window.show()
    if smoke:
        from mcunc.gui.smoke import SmokeTest

        window._smoke = SmokeTest(app, window, Path(smoke))  # type: ignore[attr-defined]
    client.start()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
