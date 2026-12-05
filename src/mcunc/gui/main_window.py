"""Головне вікно Desktop GUI: бокова навігація, сторінки, керування ядром і темою."""

from __future__ import annotations

from typing import Any

from google.protobuf import json_format
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import mcunc
from mcunc.gui import icons, theme
from mcunc.gui.client import EngineClient
from mcunc.gui.page_analysis import ComparePage, HistoryPage, SensitivityPage, TrajectoriesPage
from mcunc.gui.page_experiment import ExperimentPage
from mcunc.gui.page_results import ResultsPage
from mcunc.gui.page_run import RunPage
from mcunc.gui.state import AppContext, RunRef
from mcunc.gui.widgets import Badge

NAV = [
    ("experiment", "Експеримент", "experiment"),
    ("run", "Запуск", "run"),
    ("results", "Результати", "results"),
    ("sensitivity", "Чутливість", "sensitivity"),
    ("trajectories", "Траєкторії", "trajectory"),
    ("history", "Історія", "history"),
    ("compare", "Порівняння", "compare"),
]
MAX_RESTARTS = 3


def input_uncertainties(experiment: dict[str, Any]) -> dict[str, float]:
    """u_i вхідних величин експерименту (ProtoJSON) для внеску c_i·u_i у GUM."""
    from mcunc.application.mapping import experiment_from_proto
    from mcunc.domain.distributions import input_moments
    from mcunc.v1 import compute_engine_pb2 as pb

    try:
        cfg = experiment_from_proto(json_format.ParseDict(experiment, pb.Experiment(), ignore_unknown_fields=True))
        return {q.code: input_moments(q)[1] for q in cfg.inputs}
    except Exception:  # модель-плагін з власним розподілом тощо
        return {}


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget, mode: str, profile: str, plugins: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Налаштування ядра")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.guest = QRadioButton("Гість — тимчасова БД сеансу, видаляється при виході")
        self.user = QRadioButton("Користувач — профіль із збереженням і відтворенням експериментів")
        (self.user if mode == "user" else self.guest).setChecked(True)
        self.profile = QLineEdit(profile)
        plug_row = QHBoxLayout()
        self.plugins = QLineEdit(plugins)
        self.plugins.setPlaceholderText("каталог із plugins.allow (необов'язково)")
        browse = QPushButton("…")
        browse.clicked.connect(self._browse)
        plug_row.addWidget(self.plugins, 1)
        plug_row.addWidget(browse)
        form.addRow("Режим доступу", self.guest)
        form.addRow("", self.user)
        form.addRow("Профіль", self.profile)
        form.addRow("Плагіни", plug_row)
        lay.addLayout(form)
        note = QLabel("Після збереження обчислювальне ядро перезапуститься з новими параметрами.")
        note.setObjectName("Muted")
        lay.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Каталог плагінів")
        if d:
            self.plugins.setText(d)

    def values(self) -> tuple[str, str, str]:
        return ("user" if self.user.isChecked() else "guest", self.profile.text().strip() or "default",
                self.plugins.text().strip())


class MainWindow(QMainWindow):
    def __init__(self, client: EngineClient, settings: QSettings | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.client = client
        self.ctx = AppContext(client)
        self._restarts = 0
        self.setWindowTitle("Monte Carlo Uncertainty System")
        self.resize(1360, 860)
        self.setMinimumSize(1100, 700)

        self.experiment = ExperimentPage(self.ctx)
        self.run_page = RunPage(self.ctx, self.experiment.build, lambda: len(self.experiment.random_codes()))
        self.results = ResultsPage(self.ctx)
        self.sensitivity = SensitivityPage(self.ctx)
        self.trajectories = TrajectoriesPage(self.ctx)
        self.history = HistoryPage(self.ctx)
        self.compare = ComparePage(self.ctx)
        self.pages: dict[str, QWidget] = {
            "experiment": self.experiment, "run": self.run_page, "results": self.results,
            "sensitivity": self.sensitivity, "trajectories": self.trajectories, "history": self.history,
            "compare": self.compare,
        }
        self.experiment.loaded_run.connect(self.run_page.load)
        self.experiment.run_provider = self._run_or_none
        self.history.reproduce_handler = self.reproduce
        self.results.reproduce_btn.clicked.connect(self._reproduce_current)

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        for page in self.pages.values():
            self.stack.addWidget(page)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Запуск обчислювального ядра…")

        client.ready.connect(self._on_ready)
        client.failed.connect(lambda m: self.statusBar().showMessage(f"Помилка: {m}", 8000))
        client.crashed.connect(self._on_crashed)
        self.ctx.run_selected.connect(self._on_run_selected)
        self.ctx.run_finished.connect(self._on_run_finished)
        self.ctx.compare_added.connect(lambda r: self.statusBar().showMessage(
            f"Запуск {r.short} додано до порівняння", 4000))
        self.ctx.navigate.connect(self.go)
        self.results.result_loaded.connect(self._on_result_loaded)
        dark = settings is not None and settings.value("theme", "light") == "dark"
        self.apply_theme(theme.DARK if dark else theme.LIGHT)
        self.go("experiment")

    # ------------------------------------------------------------------ побудова

    def _sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(236)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(4)
        self.logo = QLabel()
        title = QLabel("MC Uncertainty")
        title.setObjectName("AppTitle")
        sub = QLabel("Невизначеність і розсіювання\nтраєкторій методом Монте-Карло")
        sub.setObjectName("AppSubtitle")
        head = QHBoxLayout()
        head.addWidget(self.logo)
        head.addWidget(title, 1)
        lay.addLayout(head)
        lay.addWidget(sub)
        lay.addSpacing(14)
        self.nav_group = QButtonGroup(self)
        self.nav: dict[str, QPushButton] = {}
        for key, label, _ in NAV:
            b = QPushButton(label)
            b.setObjectName("NavButton")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav_group.addButton(b)
            self.nav[key] = b
            lay.addWidget(b)
        lay.addStretch(1)
        self.mode_badge = Badge("Ядро запускається")
        lay.addWidget(self.mode_badge)
        lay.addSpacing(6)
        tools = QHBoxLayout()
        self.settings_btn = QPushButton()
        self.theme_btn = QPushButton()
        self.about_btn = QPushButton()
        for b, tip in ((self.settings_btn, "Налаштування ядра"), (self.theme_btn, "Світла / темна тема"),
                       (self.about_btn, "Про програму")):
            b.setObjectName("IconButton")
            b.setToolTip(tip)
            tools.addWidget(b)
        tools.addStretch(1)
        self.settings_btn.clicked.connect(self.open_settings)
        self.theme_btn.clicked.connect(self.toggle_theme)
        self.about_btn.clicked.connect(self.about)
        lay.addLayout(tools)
        return side

    def _on_result_loaded(self, result: dict[str, Any]) -> None:
        """Результат запуску → сторінка чутливості; u_i входів беруться з опису експерименту."""
        self.sensitivity.set_result(result)
        run = self.results.run
        if run is None:
            return
        parent = run.name.split("/runs/")[0]
        cached = self.ctx.experiments.get(parent)
        if cached is not None:
            self._set_uncertainties(cached)
        else:
            self.client.call("GetExperiment", {"name": parent}, self._on_experiment_meta, lambda _e: None)

    def _on_experiment_meta(self, exp: dict[str, Any]) -> None:
        self.ctx.experiments[exp.get("name", "")] = exp
        self._set_uncertainties(exp)

    def _set_uncertainties(self, exp: dict[str, Any]) -> None:
        self.sensitivity.uncertainties = input_uncertainties(exp)
        self.sensitivity.refresh()

    # ------------------------------------------------------------------ навігація і тема

    def go(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        self.nav[key].setChecked(True)
        if key == "history":
            self.history.reload()

    def apply_theme(self, palette: theme.Palette) -> None:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply(app, palette)
        self.ctx.palette = palette
        for key, _, icon_name in NAV:
            self.nav[key].setIcon(icons.icon(icon_name, palette.sidebar_text))
        self.logo.setPixmap(icons.icon("trajectory", palette.accent, 28).pixmap(28, 28))
        self.setWindowIcon(icons.icon("trajectory", palette.accent, 64))
        self.settings_btn.setIcon(icons.icon("settings", palette.text))
        self.theme_btn.setIcon(icons.icon("moon" if palette.name == "light" else "sun", palette.text))
        self.about_btn.setIcon(icons.icon("info", palette.text))
        self.mode_badge.set_palette(palette)
        for page in self.pages.values():
            page.set_palette()  # type: ignore[attr-defined]
        if self.settings is not None:
            self.settings.setValue("theme", palette.name)

    def toggle_theme(self) -> None:
        self.apply_theme(theme.DARK if self.ctx.palette.name == "light" else theme.LIGHT)

    # ------------------------------------------------------------------ ядро

    def _on_ready(self, info: dict[str, Any]) -> None:
        self._restarts = 0
        self.ctx.info = info
        self.experiment.set_models(info.get("models", []))
        self.run_page.set_engine(info)
        error = self.ctx.open_read_model(info.get("databaseUri", ""))
        user = info.get("accessMode") == "ACCESS_MODE_USER"
        self.mode_badge.show_status(f"Користувач · {info.get('profileName', '')}" if user else "Гість (тимчасова БД)",
                                    "success" if user else "accent")
        db = info.get("databaseUri", "").removeprefix("file:").split("?")[0]
        self.statusBar().showMessage(f"Ядро mcunc {info.get('engineVersion')} · {info.get('apiVersion')} · "
                                     f"процесів до {info.get('maxWorkers')} · БД: {db}"
                                     + (f" · read model: {error}" if error else ""))
        self.results._set_enabled(bool(self.results.result))
        if self.stack.currentWidget() is self.history:
            self.history.reload()

    def _on_crashed(self, stderr: str) -> None:
        """EF-02E: аварія ядра — повідомлення і автоматичний перезапуск."""
        self._restarts += 1
        self.mode_badge.show_status("Ядро перезапускається…", "danger")
        self.run_page.start_btn.setEnabled(False)  # до відповіді GetEngineInfo нового ядра (EF-02E)
        self.run_page.cancel_btn.setEnabled(False)
        if self._restarts > MAX_RESTARTS:
            if self.ctx.headless:
                return
            QMessageBox.critical(self, "Обчислювальне ядро", "Ядро кілька разів завершилося неочікувано.\n\n"
                                 + (stderr or "Деталі відсутні."))
            return
        self.statusBar().showMessage("Обчислювальне ядро завершилося неочікувано. Перезапуск…")
        QTimer.singleShot(800, self.client.start)

    def open_settings(self) -> None:
        dlg = SettingsDialog(self, self.client.mode, self.client.profile, self.client.plugins_dir or "")
        if dlg.exec() == QDialog.DialogCode.Accepted:
            mode, profile, plugins = dlg.values()
            self.restart_engine(mode, profile, plugins)

    def restart_engine(self, mode: str, profile: str = "default", plugins: str = "") -> None:
        if self.settings is not None:
            self.settings.setValue("mode", mode)
            self.settings.setValue("profile", profile)
            self.settings.setValue("plugins", plugins)
        if self.ctx.read_model is not None:
            self.ctx.read_model.close()
            self.ctx.read_model = None
        self.mode_badge.show_status("Перезапуск ядра…", "accent")
        self.run_page.start_btn.setEnabled(False)
        self.client.restart(mode, profile, plugins)

    def reproduce(self, name: str) -> None:
        if not self.ctx.user_mode:
            QMessageBox.information(self, "Відтворення", "Відтворення за збереженим seed доступне в режимі "
                                                         "«Користувач» (UC-05). Змініть режим у налаштуваннях.")
            return
        self.go("run")
        self.run_page.reproduce(name)

    def _reproduce_current(self) -> None:
        if self.results.run is not None:
            self.reproduce(self.results.run.name)

    def _run_or_none(self) -> dict[str, Any] | None:
        try:
            return self.run_page.build()
        except ValueError:
            return None

    def _on_run_selected(self, run: RunRef) -> None:
        self.ctx.current = run
        self.trajectories.set_run(run)
        if run.status in ("", "RUN_STATUS_SUCCEEDED", "SUCCEEDED"):
            self.results.show_run(run)

    def _on_run_finished(self, run: RunRef) -> None:
        self.results.show_run(run)
        self.go("results")

    def about(self) -> None:
        QMessageBox.about(
            self, "Про програму",
            f"<h3>Monte Carlo Uncertainty System {mcunc.__version__}</h3>"
            "<p>Модульна програмна система оцінювання невизначеності вимірювань та розсіювання траєкторій "
            "методом Монте-Карло для навчальних задач зовнішньої балістики.</p>"
            "<p>Дипломний проєкт, спеціальність F2 (121) «Інженерія програмного забезпечення».<br>"
            "Автор: Петраковський Артем Михайлович.<br>Науковий керівник: Валь Олександр Данилович.</p>"
            "<p>Методи: JCGM 101:2008 (Монте-Карло), JCGM 100:2008 (GUM), індекси Соболя, ISA (ISO 2533).</p>")

    def closeEvent(self, event: Any) -> None:
        if self.ctx.read_model is not None:
            self.ctx.read_model.close()
        self.client.stop()
        super().closeEvent(event)

