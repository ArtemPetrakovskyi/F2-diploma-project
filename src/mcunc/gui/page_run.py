"""Сторінка «Запуск»: тип аналізу, обсяг, параметри аналізу, прогрес (UC-02, UC-03, UC-04, UC-14)."""

from __future__ import annotations

import secrets
import time
import uuid
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QWidget,
)

from mcunc.domain.errors import McuncError
from mcunc.gui import icons
from mcunc.gui.client import RpcError
from mcunc.gui.state import FAILURE_TEXT, QUANTITIES, TERMINAL, AppContext, RunRef
from mcunc.gui.widgets import (
    STATUS_LABELS,
    Badge,
    Banner,
    Card,
    KpiCard,
    SciSpin,
    Segmented,
    dspin,
    page_container,
    page_header,
    scroll_page,
    spin,
    status_kind,
)

KINDS = ["RUN_KIND_MONTE_CARLO", "RUN_KIND_SOBOL", "RUN_KIND_OAT"]


def _floats(text: str) -> list[float]:
    out = []
    for token in text.replace(";", ",").split(","):
        token = token.strip().replace(" ", "")
        if token:
            out.append(float(token))
    return out


class RunPage(QWidget):
    def __init__(self, ctx: AppContext, experiment: Callable[[], dict[str, Any]],
                 random_count: Callable[[], int]) -> None:
        super().__init__()
        self.ctx = ctx
        self._experiment = experiment
        self._random_count = random_count
        self.run: RunRef | None = None
        self._started = 0.0
        self._last_seed = ""
        content, lay = page_container()
        lay.addWidget(page_header("Запуск", "Параметри методу Монте-Карло, аналізу чутливості та обробки результатів. "
                                            "Результат бітово відтворюваний за кореневим seed."))
        self.banner = Banner()
        lay.addWidget(self.banner)

        kind_card = Card("Тип аналізу")
        self.kind = Segmented(["Монте-Карло", "Індекси Соболя", "One-at-a-time"])
        self.kind.changed.connect(self._on_kind)
        kind_card.add(self.kind)
        self.kind_hint = QLabel("")
        self.kind_hint.setObjectName("Muted")
        self.kind_hint.setWordWrap(True)
        kind_card.add(self.kind_hint)
        lay.addWidget(kind_card)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        volume = Card("Обсяг і паралелізм", "N ділиться на чанки по K траєкторій; P робочих процесів (SRS-FUN-19…22).")
        f = QFormLayout()
        self.n_max = spin(1, 10_000_000, 1_000_000, 10_000)
        self.chunk = spin(1, 1_000_000, 10_000, 1_000)
        self.workers = spin(1, 256, 2)
        seed_row = QHBoxLayout()
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("порожньо — згенерувати (secrets.randbits(63))")
        self.dice = QPushButton()
        self.dice.setObjectName("IconButton")
        self.dice.setToolTip("Випадковий seed")
        self.dice.clicked.connect(lambda: self.seed.setText(str(secrets.randbits(63))))
        seed_row.addWidget(self.seed, 1)
        seed_row.addWidget(self.dice)
        self.sobol_m = spin(1, 20, 12)
        self.sobol_budget = QLabel("")
        self.sobol_budget.setObjectName("Muted")
        self.sobol_m.valueChanged.connect(self._update_budget)
        f.addRow("N_max", self.n_max)
        f.addRow("Розмір чанка K", self.chunk)
        f.addRow("Процеси P", self.workers)
        f.addRow("Кореневий seed", seed_row)
        self.sobol_label = QLabel("Базовий обсяг 2^m, m")
        f.addRow(self.sobol_label, self.sobol_m)
        f.addRow("", self.sobol_budget)
        volume.add(f)
        adaptive = Card("Адаптивний вибір N", "Чанки додаються, доки SE середнього ≤ ε або N = N_max (SRS-FUN-26).")
        af = QFormLayout()
        self.adaptive = QCheckBox("Увімкнути адаптивний N")
        self.adaptive.setChecked(False)
        self.target = QComboBox()
        for q, _, name, unit in QUANTITIES:
            self.target.addItem(f"{name}, {unit}", q)
        self.eps = SciSpin(1e-9, 1e9, 1.0)
        af.addRow(self.adaptive)
        af.addRow("Величина", self.target)
        af.addRow("Поріг ε", self.eps)
        adaptive.add(af)
        self.adaptive.toggled.connect(self._on_adaptive)
        self.target.setEnabled(False)
        self.eps.setEnabled(False)
        analysis = Card("Аналіз результатів",
                        "Квантилі, інтервали, bootstrap, еліпси розсіювання, GUM (SRS-FUN-30…45).")
        nf = QFormLayout()
        self.quantiles = QLineEdit("0.025, 0.5, 0.975")
        self.coverage = dspin(0.5, 0.999, 0.95, 3, 0.01)
        self.bootstrap = spin(0, 100_000, 1000, 100)
        self.ellipses = QLineEdit("0.5, 0.95")
        self.gum = QCheckBox("Валідація проти GUM (JCGM 100)")
        self.gum.setChecked(True)
        self.store = QCheckBox("Зберігати вибірки (гістограми, порівняння)")
        self.store.setChecked(True)
        nf.addRow("Рівні квантилів", self.quantiles)
        nf.addRow("Ймовірність охоплення", self.coverage)
        nf.addRow("Bootstrap B (0 — вимк.)", self.bootstrap)
        nf.addRow("Ймовірності еліпсів", self.ellipses)
        nf.addRow(self.gum)
        nf.addRow(self.store)
        analysis.add(nf)
        grid.addWidget(volume, 0, 0)
        grid.addWidget(adaptive, 0, 1)
        grid.addWidget(analysis, 1, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        actions = QHBoxLayout()
        self.start_btn = QPushButton("Запустити")
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self.start)
        self.start_btn.setEnabled(False)  # до відповіді GetEngineInfo
        self.cancel_btn = QPushButton("Скасувати")
        self.cancel_btn.setObjectName("Danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        self.status = Badge("Очікування")
        actions.addWidget(self.start_btn)
        actions.addWidget(self.cancel_btn)
        actions.addSpacing(12)
        actions.addWidget(self.status)
        actions.addStretch(1)
        lay.addLayout(actions)

        progress = Card("Прогрес", "Події RunEvent з ядра, не частіше 10 на секунду (SRS-FUN-25).")
        self.bar = QProgressBar()
        self.bar.setFormat("%p %")
        progress.add(self.bar)
        kpis = QHBoxLayout()
        self.k_chunks = KpiCard("Чанки")
        self.k_n = KpiCard("Траєкторії")
        self.k_rate = KpiCard("Швидкість")
        self.k_time = KpiCard("Час")
        for k in (self.k_chunks, self.k_n, self.k_rate, self.k_time):
            kpis.addWidget(k)
        progress.add(kpis)
        self.log = QListWidget()
        self.log.setMaximumHeight(150)
        progress.add(self.log)
        lay.addWidget(progress)
        lay.addStretch(1)
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)
        self._n_done = 0

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))
        ctx.client.run_event.connect(self._on_event)
        self._on_kind(0)

    # ------------------------------------------------------------------ налаштування

    def _on_adaptive(self, on: bool) -> None:
        self.target.setEnabled(on)
        self.eps.setEnabled(on)

    def set_palette(self) -> None:
        p = self.ctx.palette
        for w in (self.status, self.banner):
            w.set_palette(p)
        self.dice.setIcon(icons.icon("dice", p.text))
        self.start_btn.setIcon(icons.icon("run", p.accent_text))
        self.cancel_btn.setIcon(icons.icon("stop", p.danger))

    def set_engine(self, info: dict[str, Any]) -> None:
        max_workers = int(info.get("maxWorkers", 1))
        self.workers.setMaximum(max_workers)
        self.workers.setValue(max_workers)
        self.start_btn.setEnabled(not self.cancel_btn.isEnabled())  # EF-02E: доступно після GetEngineInfo

    def _on_kind(self, idx: int) -> None:
        hints = [
            "Розподіли R, T, H та точки падіння; статистики, інтервали, еліпси, SRC, валідація проти GUM.",
            "Індекси першого та повного порядку за планом Saltelli: 2^m·(d_r + 2) оцінювань моделі. "
            "Потребує незалежних вхідних величин.",
            "Зміна виходу при зміні кожної величини від квантиля Φ(−1) до Φ(+1): 1 + 2·d_r оцінювань.",
        ]
        self.kind_hint.setText(hints[idx])
        sobol = idx == 1
        self.sobol_m.setVisible(sobol)
        self.sobol_label.setVisible(sobol)
        self.sobol_budget.setVisible(sobol)
        self.adaptive.setEnabled(idx == 0)
        if idx != 0:
            self.adaptive.setChecked(False)
        self._update_budget()

    def _update_budget(self) -> None:
        d_r = self._random_count()
        evals = 2 ** self.sobol_m.value() * (d_r + 2)
        self.sobol_budget.setText(f"Оцінювань моделі: {evals:,} (d_r = {d_r})".replace(",", " "))

    def build(self) -> dict[str, Any]:
        idx = self.kind.index()
        d_r = self._random_count()
        n_max = self.n_max.value()
        if idx == 1:
            n_max = max(n_max, 2 ** self.sobol_m.value() * (d_r + 2))
        elif idx == 2:
            n_max = 1 + 2 * d_r
        run: dict[str, Any] = {
            "kind": KINDS[idx], "chunkSize": self.chunk.value(), "workers": self.workers.value(), "nMax": n_max,
            "analysis": {
                "quantileLevels": _floats(self.quantiles.text()),
                "coverageProbability": self.coverage.value(),
                "bootstrapResamples": self.bootstrap.value(),
                "validateAgainstGum": self.gum.isChecked(),
                "storeSamples": self.store.isChecked(),
                "ellipseProbabilities": _floats(self.ellipses.text()),
            },
        }
        if idx == 1:
            run["sobolLog2N"] = self.sobol_m.value()
        if idx == 0 and self.adaptive.isChecked():
            run["adaptive"] = {"quantity": self.target.currentData(), "targetStdError": self.eps.value()}
        if self.seed.text().strip():
            seed = int(self.seed.text().strip())
            if not 0 <= seed <= 2**63 - 1:
                raise ValueError("seed має бути з діапазону [0; 2^63 − 1]")
            run["rootSeed"] = str(seed)
        return run

    def load(self, run: dict[str, Any]) -> None:
        self.kind.set_index(max(0, KINDS.index(run.get("kind", KINDS[0]))))
        self.n_max.setValue(int(run.get("nMax", self.n_max.value())))
        self.chunk.setValue(int(run.get("chunkSize", self.chunk.value())))
        self.workers.setValue(min(int(run.get("workers", 1)), self.workers.maximum()))
        if "sobolLog2N" in run:
            self.sobol_m.setValue(int(run["sobolLog2N"]))
        self.seed.setText(str(run.get("rootSeed", "")))
        adaptive = run.get("adaptive")
        self.adaptive.setChecked(bool(adaptive))
        if adaptive:
            self.target.setCurrentIndex(max(0, self.target.findData(adaptive.get("quantity"))))
            self.eps.setValue(float(adaptive.get("targetStdError", 1.0)))
        a = run.get("analysis", {})
        self.quantiles.setText(", ".join(f"{v:g}" for v in a.get("quantileLevels", [0.025, 0.5, 0.975])))
        self.coverage.setValue(float(a.get("coverageProbability", 0.95)))
        self.bootstrap.setValue(int(a.get("bootstrapResamples", 0)))
        self.ellipses.setText(", ".join(f"{v:g}" for v in a.get("ellipseProbabilities", [])))
        self.gum.setChecked(bool(a.get("validateAgainstGum", False)))
        self.store.setChecked(bool(a.get("storeSamples", True)))

    # ------------------------------------------------------------------ запуск

    def start(self) -> None:
        try:
            experiment = self._experiment()
            run = self.build()
        except (ValueError, McuncError) as exc:
            self.banner.show_message(f"Перевірте параметри: {exc}", "danger")
            return
        if run["kind"] == "RUN_KIND_SOBOL" and experiment.get("correlations"):
            self.banner.show_message("Індекси Соболя визначено для незалежних величин: обнуліть кореляції на "
                                     "сторінці «Експеримент».", "warning")
            return
        if run["kind"] != "RUN_KIND_MONTE_CARLO" and self._random_count() == 0:
            self.banner.show_message("Для аналізу чутливості потрібна хоча б одна випадкова величина.", "warning")
            return
        self.banner.hide()
        self.start_btn.setEnabled(False)
        self.status.show_status("Створення…", "accent")
        self.log.clear()
        self._log("Створення експерименту (CreateExperiment)")
        self.ctx.client.call("CreateExperiment", {"experiment": experiment, "requestId": str(uuid.uuid4())},
                             lambda exp: self._create_run(exp, run, experiment), self._on_error)

    def _create_run(self, exp: dict[str, Any], run: dict[str, Any], experiment: dict[str, Any]) -> None:
        self.ctx.experiments[exp["name"]] = experiment
        self._log(f"Експеримент {exp['name'].split('/')[-1][:8]} створено; постановка запуску (CreateRun)")
        self.ctx.client.call("CreateRun", {"parent": exp["name"], "run": run, "requestId": str(uuid.uuid4())},
                             lambda r: self._on_created(r, experiment), self._on_error)

    def reproduce(self, name: str) -> None:
        self.start_btn.setEnabled(False)
        self.log.clear()
        self._log(f"Відтворення запуску {name.rsplit('/', 1)[-1][:8]} за збереженим seed (ReproduceRun)")
        self.ctx.client.call("ReproduceRun", {"name": name, "requestId": str(uuid.uuid4())},
                             lambda r: self._on_created(r, {}), self._on_error)

    def _on_created(self, run: dict[str, Any], experiment: dict[str, Any]) -> None:
        parent = run["name"].split("/runs/")[0]
        experiment = experiment or self.ctx.experiments.get(parent, {})
        self.run = RunRef(run["name"], run.get("rootSeed", ""), run.get("status", ""), run.get("kind", ""),
                          experiment.get("title", ""), experiment.get("model", {}).get("code", ""))
        if not experiment:  # відтворення запуску з попереднього сеансу: назва експерименту з ядра
            ref = self.run
            self.ctx.client.call("GetExperiment", {"name": parent}, lambda e: self._on_parent(ref, e), lambda _e: None)
        self._last_seed = run.get("rootSeed", "")
        self._started = time.monotonic()
        self._n_done = 0
        self.cancel_btn.setEnabled(True)
        self.status.show_status("У черзі", "accent")
        self.bar.setValue(0)
        self._log(f"Запуск {self.run.short}: seed = {self._last_seed}")
        self._timer.start()
        self.ctx.client.call("WatchRun", {"name": run["name"]}, lambda _: None, self._on_error)
        self.ctx.run_selected.emit(self.run)

    def _on_parent(self, ref: RunRef, exp: dict[str, Any]) -> None:
        self.ctx.experiments[exp.get("name", "")] = exp
        ref.title = exp.get("title", "")
        ref.model = exp.get("model", {}).get("code", "")

    def cancel(self) -> None:
        if self.run is not None:
            self.cancel_btn.setEnabled(False)
            self._log("Скасування (CancelRun)")
            self.ctx.client.call("CancelRun", {"name": self.run.name}, lambda _: None, self._on_error)

    def _on_error(self, err: RpcError) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.status.show_status("Відхилено", "danger")
        hint = ""
        if err.reason == "RUN_ACTIVE":
            hint = " Дочекайтеся завершення активного запуску або скасуйте його."
        elif err.reason == "ACCESS_MODE_INSUFFICIENT":
            hint = " Перейдіть у режим «Користувач» (Налаштування)."
        self.banner.show_message(f"{err.text()}.{hint}", "danger")
        self._log(f"Помилка: {err.text()}")

    def _log(self, text: str) -> None:
        self.log.insertItem(0, f"{time.strftime('%H:%M:%S')}  {text}")

    def _tick(self) -> None:
        elapsed = time.monotonic() - self._started
        self.k_time.set(f"{elapsed:.1f} с", "")

    def _on_event(self, ev: dict[str, Any]) -> None:
        if self.run is None or ev.get("run") != self.run.name:
            return
        p = ev.get("progress", {})
        done, planned = int(p.get("completedChunks", 0)), int(p.get("plannedChunks", 0))
        maximum = int(p.get("maxChunks", 0))
        n_done, n_failed = int(p.get("nCompleted", 0)), int(p.get("nFailed", 0))
        status = ev.get("status", "")
        self.status.show_status(STATUS_LABELS.get(status, status), status_kind(status))
        self.bar.setMaximum(max(planned, 1))
        self.bar.setValue(done)
        self.k_chunks.set(f"{done} / {planned}", f"максимум {maximum}" + (" · N зростає (A1.1)"
                                                                      if planned > 0 and maximum > planned else ""))
        self.k_n.set(f"{n_done:,}".replace(",", " "), f"невдалих: {n_failed}")
        elapsed = max(time.monotonic() - self._started, 1e-6)
        rate = n_done / elapsed
        eta = (planned - done) / max(done, 1) * elapsed if done else 0.0
        self.k_rate.set(f"{rate:,.0f} /с".replace(",", " "), f"залишилось ≈ {eta:.0f} с" if done and done < planned
                        else "")
        self._n_done = n_done
        if status in TERMINAL:
            self._finish(status)

    def _finish(self, status: str) -> None:
        self._timer.stop()
        self._tick()
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        assert self.run is not None
        self.run.status = status
        if status == "RUN_STATUS_SUCCEEDED":
            self._log("Запуск завершено, результати збережено однією транзакцією")
            self.banner.show_message("Запуск успішно завершено. Результати відкрито на сторінці «Результати».",
                                     "success")
            self.ctx.run_finished.emit(self.run)
        elif status == "RUN_STATUS_CANCELLED":
            self._log("Запуск скасовано, результати не збережено")
            self.banner.show_message("Запуск скасовано, результати не збережено.", "warning")
        else:
            self.ctx.client.call("GetRun", {"name": self.run.name}, self._on_failed_run, lambda _e: None)

    def _on_failed_run(self, run: dict[str, Any]) -> None:
        reason = FAILURE_TEXT.get(run.get("failureReason", ""), run.get("failureReason", "невідома причина"))
        self._log(f"Запуск завершився помилкою: {reason}")
        self.banner.show_message(f"Запуск завершився аварійно: {reason}. Результати не збережено.", "danger")
        if self.isVisible() and not self.ctx.headless:
            box = QMessageBox(self)
            box.setWindowTitle("Запуск завершився помилкою")
            box.setText(f"Причина: {reason}.\nРезультати не збережено.")
            retry = box.addButton("Повторити з тим самим seed", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Закрити", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is retry:
                self.seed.setText(self._last_seed)
                self.start()
