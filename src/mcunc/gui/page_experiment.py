"""Сторінка «Експеримент»: модель, інтегрування, джерела невизначеності, кореляції (UC-01, SRS-FUN-52)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from mcunc.domain.distributions import input_moments, validate_distribution
from mcunc.domain.errors import McuncError
from mcunc.domain.types import DistributionSpec, InputSpec
from mcunc.gui import icons
from mcunc.gui.state import DB_PARAM, DIST_DB, DIST_INDEX, DISTRIBUTIONS, REFERENCE, REFERENCE_CORRELATIONS, AppContext
from mcunc.gui.widgets import Badge, Card, SciSpin, dspin, fmt, page_container, page_header, scroll_page, spin

PARAM_COLS = 4
COL_INPUT, COL_KIND, COL_P0 = 0, 1, 2
COL_ESTIMATE = COL_P0 + PARAM_COLS


class ExperimentPage(QWidget):
    """Редактор конфігурації експерименту; формує повідомлення Experiment у ProtoJSON."""

    loaded_run = Signal(dict)  # параметри запуску з відкритого файлу

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._models: list[dict[str, Any]] = []
        self._empirical: dict[str, list[float]] = {}
        self._corr: dict[tuple[str, str], float] = dict(REFERENCE_CORRELATIONS)
        self._updating = False
        content, lay = page_container()
        lay.addWidget(page_header("Експеримент",
                                  "Модель руху, метод інтегрування, джерела невизначеності та їхні кореляції. "
                                  "Невибрані входи моделі беруться сталими зі значеннями за замовчуванням."))
        tools = QHBoxLayout()
        self.preset_btn = QPushButton("Еталонний набір d = 8")
        self.open_btn = QPushButton("Відкрити…")
        self.save_btn = QPushButton("Зберегти…")
        for b in (self.preset_btn, self.open_btn, self.save_btn):
            tools.addWidget(b)
        tools.addStretch(1)
        self.preset_btn.clicked.connect(self.apply_reference)
        self.open_btn.clicked.connect(self._open_dialog)
        self.save_btn.clicked.connect(self._save_dialog)
        lay.addLayout(tools)

        top = QGridLayout()
        top.setHorizontalSpacing(16)
        model_card = Card("Модель", "Фізична модель руху тіла; плагіни моделей з'являються тут після підключення.")
        form = QFormLayout()
        self.title = QLineEdit("Еталонний експеримент M2, d = 8")
        self.model = QComboBox()
        self.model.currentIndexChanged.connect(self._on_model_changed)
        self.model_desc = QLabel("")
        self.model_desc.setObjectName("Muted")
        self.model_desc.setWordWrap(True)
        form.addRow("Назва", self.title)
        form.addRow("Модель", self.model)
        form.addRow("", self.model_desc)
        model_card.add(form)
        integ_card = Card("Інтегрування",
                          "RK4 зі сталим кроком або Dormand–Prince з адаптивним кроком (SRS-FUN-06, -07).")
        iform = QFormLayout()
        self.method = QComboBox()
        self.method.addItems(["RK4 (сталий крок)", "Dormand–Prince 5(4)"])
        self.step = dspin(0.0001, 1.0, 0.05, 4, 0.01, " с")
        self.rtol = SciSpin(1e-12, 0.1, 1e-8)
        self.atol = SciSpin(1e-12, 10.0, 1e-8)
        self.impact = dspin(-10000.0, 100000.0, 0.0, 2, 10.0, " м")
        self.max_steps = spin(100, 10_000_000, 100_000, 10_000)
        iform.addRow("Метод", self.method)
        iform.addRow("Крок h", self.step)
        iform.addRow("rtol", self.rtol)
        iform.addRow("atol", self.atol)
        iform.addRow("Висота площини падіння", self.impact)
        iform.addRow("Ліміт кроків", self.max_steps)
        integ_card.add(iform)
        self.method.currentIndexChanged.connect(self._on_method)
        self._on_method()
        top.addWidget(model_card, 0, 0)
        top.addWidget(integ_card, 0, 1)
        top.setColumnStretch(0, 1)
        top.setColumnStretch(1, 1)
        lay.addLayout(top)

        inputs_card = Card("Джерела невизначеності",
                           "Розподіл кожної вхідної величини (SRS-FUN-14, -15). Колонка «x̂ ± u» — оцінка та "
                           "стандартна невизначеність для закону поширення GUM.")
        self.table = QTableWidget(0, COL_ESTIMATE + 1)
        self.table.setHorizontalHeaderLabels(["Вхід", "Розподіл", "p₁", "p₂", "p₃", "p₄", "x̂ ± u"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(COL_INPUT, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(COL_KIND, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.setMinimumHeight(330)
        inputs_card.add(self.table)
        lay.addWidget(inputs_card)

        corr_card = Card("Кореляції", "Коефіцієнти кореляції випадкових вхідних величин (гауссова копула, "
                                      "SRS-FUN-16). Матриця має бути додатно визначеною (SRS-FUN-17).")
        self.corr_status = Badge()
        head = QHBoxLayout()
        head.addWidget(self.corr_status)
        head.addStretch(1)
        self.corr_clear = QPushButton("Обнулити")
        self.corr_clear.clicked.connect(self._clear_corr)
        head.addWidget(self.corr_clear)
        corr_card.add(head)
        self.corr = QTableWidget(0, 0)
        self.corr.setMinimumHeight(240)
        self.corr.itemChanged.connect(self._on_corr_changed)
        corr_card.add(self.corr)
        lay.addWidget(corr_card)
        lay.addStretch(1)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))

    # ------------------------------------------------------------------ тема і моделі

    def set_palette(self) -> None:
        p = self.ctx.palette
        self.corr_status.set_palette(p)
        self.preset_btn.setIcon(icons.icon("preset", p.text))
        self.open_btn.setIcon(icons.icon("open", p.text))
        self.save_btn.setIcon(icons.icon("save", p.text))
        self._refresh_corr_status()

    def set_models(self, models: list[dict[str, Any]]) -> None:
        current = self.model_code()
        self._models = models
        self.model.blockSignals(True)
        self.model.clear()
        for m in models:
            tag = " (плагін)" if m.get("isPlugin") else ""
            self.model.addItem(f"{m['model']['code']} · v{m['model']['version']}{tag}", m)
        self.model.blockSignals(False)
        idx = next((i for i, m in enumerate(models) if m["model"]["code"] == (current or "m2_drag")), 0)
        self.model.setCurrentIndex(idx)
        self._on_model_changed()
        if current is None:
            self.apply_reference()

    def model_code(self) -> str | None:
        data = self.model.currentData()
        return None if data is None else str(data["model"]["code"])

    def _on_model_changed(self) -> None:
        data = self.model.currentData()
        if data is None:
            return
        names = {"m1_vacuum": "Вакуум, однорідне поле тяжіння; аналітичний розв'язок (метод інтегрування не "
                              "використовується).",
                 "m2_drag": "Квадратичний опір зі сталою густиною повітря, сталий вітер.",
                 "m3_isa_wind": "Атмосфера ISA, C_d(M) за таблицею, профіль вітру за висотою."}
        self.model_desc.setText(names.get(data["model"]["code"], "Модель-плагін."))
        previous = {r["code"]: r for r in self._rows_state()}
        self._fill_rows(data.get("inputs", []), previous)

    def _on_method(self) -> None:
        rk4 = self.method.currentIndex() == 0
        self.step.setEnabled(rk4)
        self.rtol.setEnabled(not rk4)
        self.atol.setEnabled(not rk4)

    # ------------------------------------------------------------------ таблиця входів

    def _fill_rows(self, inputs: list[dict[str, Any]], previous: dict[str, dict[str, Any]]) -> None:
        self._updating = True
        self.table.setRowCount(len(inputs))
        for r, inp in enumerate(inputs):
            item = QTableWidgetItem(f"{inp['code']}, {inp['unit']}")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(inp.get("description", ""))
            item.setData(Qt.ItemDataRole.UserRole, inp)
            self.table.setItem(r, COL_INPUT, item)
            combo = QComboBox()
            for _, label, _ in DISTRIBUTIONS:
                combo.addItem(label)
            combo.currentIndexChanged.connect(lambda _i, row=r: self._on_kind_changed(row))
            self.table.setCellWidget(r, COL_KIND, combo)
            prev = previous.get(inp["code"])
            kind, params = (prev["kind"], prev["params"]) if prev else ("default", [])
            self._set_row(r, kind, params)
        self._updating = False
        for r in range(self.table.rowCount()):
            self._update_estimate(r)
        self._rebuild_corr()

    def _set_row(self, r: int, kind: str, params: list[float]) -> None:
        combo = self.table.cellWidget(r, COL_KIND)
        assert isinstance(combo, QComboBox)
        combo.blockSignals(True)
        combo.setCurrentIndex(DIST_INDEX[kind])
        combo.blockSignals(False)
        fields = DISTRIBUTIONS[DIST_INDEX[kind]][2]
        for c in range(PARAM_COLS):
            col = COL_P0 + c
            self.table.removeCellWidget(r, col)
            if kind == "empirical" and c == 0:
                code = self._code(r)
                btn = QPushButton(self._empirical_label(code))
                btn.clicked.connect(lambda _=False, row=r: self._load_empirical(row))
                self.table.setCellWidget(r, col, btn)
                self.table.setItem(r, col, QTableWidgetItem(""))
                continue
            item = QTableWidgetItem(f"{params[c]:g}" if c < len(params) else "")
            if c < len(fields):
                item.setToolTip(fields[c][1])
                item.setData(Qt.ItemDataRole.UserRole, fields[c][1])
                if c >= len(params):
                    item.setText("")
            else:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setText("")
            self.table.setItem(r, col, item)
        self._update_estimate(r)

    def _empirical_label(self, code: str) -> str:
        values = self._empirical.get(code)
        return f"n = {len(values)} · змінити…" if values else "Завантажити файл…"

    def _code(self, r: int) -> str:
        item = self.table.item(r, COL_INPUT)
        return str(item.data(Qt.ItemDataRole.UserRole)["code"]) if item else ""

    def _kind(self, r: int) -> str:
        combo = self.table.cellWidget(r, COL_KIND)
        return DISTRIBUTIONS[combo.currentIndex()][0] if isinstance(combo, QComboBox) else "default"

    def _params(self, r: int) -> list[float]:
        out: list[float] = []
        for c in range(len(DISTRIBUTIONS[DIST_INDEX[self._kind(r)]][2])):
            item = self.table.item(r, COL_P0 + c)
            text = item.text().strip().replace(",", ".") if item else ""
            if not text:
                break
            out.append(float(text))
        return out

    def _on_kind_changed(self, r: int) -> None:
        kind = self._kind(r)
        self._set_row(r, kind, [])
        self._rebuild_corr()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() < COL_P0 or item.column() >= COL_ESTIMATE:
            return
        self._update_estimate(item.row())

    def _spec(self, r: int) -> InputSpec | None:
        kind = self._kind(r)
        code = self._code(r)
        if kind == "default":
            return None
        params = self._params(r)
        if kind == "fixed":
            if not params:
                raise ValueError(f"{code}: задайте значення")
            return InputSpec(0, code, "1", params[0], None)
        if kind == "empirical":
            values = self._empirical.get(code)
            if not values:
                raise ValueError(f"{code}: завантажте вибірку з файлу")
            return InputSpec(0, code, "1", None, DistributionSpec("EMPIRICAL", (), tuple(values)))
        fields = DISTRIBUTIONS[DIST_INDEX[kind]][2]
        if len(params) < len(fields):
            raise ValueError(f"{code}: потрібно параметрів — {len(fields)}")
        pairs = tuple((DB_PARAM[f], v) for (f, _), v in zip(fields, params, strict=False))
        spec = DistributionSpec(DIST_DB[kind], pairs)
        validate_distribution(spec, code)
        return InputSpec(0, code, "1", None, spec)

    def _update_estimate(self, r: int) -> None:
        self._updating = True
        try:
            spec = self._spec(r)
            if spec is None:
                text, tip = "за замовч.", "Використовується значення за замовчуванням моделі"
            else:
                mean, u, _ = input_moments(spec)
                text, tip = (f"{fmt(mean, 5)} ± {fmt(u, 3)}" if u > 0 else fmt(mean, 6)), ""
        except (ValueError, McuncError) as exc:
            text = "⚠ помилка"
            tip = exc.field_violations[0].description if isinstance(exc, McuncError) and exc.field_violations \
                else str(exc)
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setToolTip(tip)
        self.table.setItem(r, COL_ESTIMATE, item)
        self._updating = False

    def _load_empirical(self, r: int) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Емпірична вибірка", "", "Дані (*.csv *.txt);;Усі файли (*)")
        if path:
            self.load_empirical_file(r, Path(path))

    def load_empirical_file(self, r: int, path: Path) -> None:
        values: list[float] = []
        for token in path.read_text(encoding="utf-8").replace(";", "\n").replace(",", "\n").split():
            try:
                values.append(float(token))
            except ValueError:
                continue
        if len(values) < 2:
            QMessageBox.warning(self, "Емпірична вибірка", "Файл має містити щонайменше 2 числа.")
            return
        self._empirical[self._code(r)] = values
        self._set_row(r, "empirical", [])
        self._rebuild_corr()

    def _rows_state(self) -> list[dict[str, Any]]:
        out = []
        for r in range(self.table.rowCount()):
            try:
                params = self._params(r)
            except ValueError:
                params = []
            out.append({"code": self._code(r), "kind": self._kind(r), "params": params})
        return out

    # ------------------------------------------------------------------ кореляції

    def random_codes(self) -> list[str]:
        return [self._code(r) for r in range(self.table.rowCount())
                if self._kind(r) not in ("default", "fixed")]

    def _rebuild_corr(self) -> None:
        codes = self.random_codes()
        self._updating = True
        self.corr.blockSignals(True)
        self.corr.setRowCount(len(codes))
        self.corr.setColumnCount(len(codes))
        self.corr.setHorizontalHeaderLabels(codes)
        self.corr.setVerticalHeaderLabels(codes)
        for i, a in enumerate(codes):
            for j, b in enumerate(codes):
                if i == j:
                    value, editable = 1.0, False
                else:
                    value = self._corr.get((a, b), self._corr.get((b, a), 0.0))
                    editable = i < j
                item = QTableWidgetItem(f"{value:g}")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not editable:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.corr.setItem(i, j, item)
        self.corr.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.corr.blockSignals(False)
        self._updating = False
        self._refresh_corr_status()

    def _on_corr_changed(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        i, j = item.row(), item.column()
        codes = self.random_codes()
        try:
            value = float(item.text().replace(",", "."))
        except ValueError:
            value = 0.0
        value = max(-0.999, min(0.999, value))
        self._corr[(codes[i], codes[j])] = value
        self._corr.pop((codes[j], codes[i]), None)
        self._rebuild_corr()

    def _clear_corr(self) -> None:
        self._corr.clear()
        self._rebuild_corr()

    def correlation_matrix(self) -> np.ndarray:
        codes = self.random_codes()
        m = np.eye(len(codes))
        for i, a in enumerate(codes):
            for j, b in enumerate(codes):
                if i != j:
                    m[i, j] = self._corr.get((a, b), self._corr.get((b, a), 0.0))
        return m

    def correlation_ok(self) -> bool:
        m = self.correlation_matrix()
        if m.size == 0:
            return True
        try:
            np.linalg.cholesky(m)
        except np.linalg.LinAlgError:
            return False
        return True

    def _refresh_corr_status(self) -> None:
        n = len(self.random_codes())
        if n < 2:
            self.corr_status.show_status("Кореляції не потрібні (< 2 випадкових величин)", "neutral")
        elif self.correlation_ok():
            self.corr_status.show_status("✓ Матриця додатно визначена", "success")
        else:
            self.corr_status.show_status("✗ Матриця не є додатно визначеною", "danger")

    # ------------------------------------------------------------------ ProtoJSON

    def build(self) -> dict[str, Any]:
        """Повідомлення Experiment у ProtoJSON (ValueError — некоректні дані з поясненням)."""
        data = self.model.currentData()
        if data is None:
            raise ValueError("Модель не вибрано (ядро ще не готове)")
        inputs = [self._input_entry(r) for r in range(self.table.rowCount()) if self._kind(r) != "default"]
        for ordinal, entry in enumerate(inputs):
            entry["ordinal"] = ordinal
        if not inputs:
            raise ValueError("Задайте хоча б одну вхідну величину")
        if not self.correlation_ok():
            raise ValueError("Кореляційна матриця не є додатно визначеною")
        integrator: dict[str, Any] = ({"rk4": {"stepS": self.step.value()}} if self.method.currentIndex() == 0
                                      else {"dopri5": {"rtol": self.rtol.value(), "atol": self.atol.value()}})
        return {"title": self.title.text().strip() or "Експеримент", "model": data["model"], "integrator": integrator,
                "impactHeightM": self.impact.value(), "maxSteps": self.max_steps.value(), "inputs": inputs,
                "correlations": self._correlation_entries({e["code"]: e["ordinal"] for e in inputs})}

    def _input_entry(self, r: int) -> dict[str, Any]:
        """Рядок таблиці джерел → InputQuantity (стала, параметричний або емпіричний розподіл)."""
        kind = self._kind(r)
        spec = self._spec(r)  # ValueError з поясненням для некоректних параметрів
        assert spec is not None
        item = self.table.item(r, COL_INPUT)
        assert item is not None
        desc = item.data(Qt.ItemDataRole.UserRole)
        entry: dict[str, Any] = {"ordinal": 0, "code": desc["code"], "unit": desc["unit"]}
        if kind == "fixed":
            entry["fixedValue"] = spec.fixed_value
        elif kind == "empirical":
            raw = np.asarray(self._empirical[desc["code"]], dtype="<f8").tobytes()
            entry["distribution"] = {"empirical": {"valuesF64le": base64.b64encode(raw).decode()}}
        else:
            fields = DISTRIBUTIONS[DIST_INDEX[kind]][2]
            entry["distribution"] = {kind: {f: v for (f, _), v in zip(fields, self._params(r), strict=False)}}
        return entry

    def _correlation_entries(self, ordinals: dict[str, int]) -> list[dict[str, Any]]:
        """Ненульові кореляції між випадковими величинами; індекси i < j — порядкові номери входів."""
        random = set(self.random_codes()) & set(ordinals)
        pairs = [(a, b, rho) for (a, b), rho in sorted(self._corr.items()) if rho != 0 and {a, b} <= random]
        return [dict(zip(("i", "j"), sorted((ordinals[a], ordinals[b])), strict=True), rho=rho) for a, b, rho in pairs]

    def apply_reference(self) -> None:
        self._corr = dict(REFERENCE_CORRELATIONS)
        state = {code: {"code": code, "kind": kind, "params": params} for code, (kind, params) in REFERENCE.items()}
        data = self.model.currentData()
        if data is not None:
            self._fill_rows(data.get("inputs", []), state)

    def load(self, experiment: dict[str, Any]) -> None:
        code = experiment.get("model", {}).get("code")
        idx = next((i for i, m in enumerate(self._models) if m["model"]["code"] == code), -1)
        if idx < 0:
            raise ValueError(f"Модель {code} не зареєстрована в ядрі")
        self.title.setText(experiment.get("title", ""))
        self._load_integrator(experiment.get("integrator", {}))
        self.impact.setValue(float(experiment.get("impactHeightM", 0.0)))
        self.max_steps.setValue(int(experiment.get("maxSteps", 100_000)))
        inputs = experiment.get("inputs", [])
        state = {q["code"]: self._input_state(q) for q in inputs}
        by_ordinal = {int(q.get("ordinal", 0)): q["code"] for q in inputs}
        self._corr = {(by_ordinal[c["i"]], by_ordinal[c["j"]]): float(c["rho"])
                      for c in experiment.get("correlations", [])}
        self.model.blockSignals(True)
        self.model.setCurrentIndex(idx)
        self.model.blockSignals(False)
        self._fill_rows(self._models[idx].get("inputs", []), state)

    def _load_integrator(self, integ: dict[str, Any]) -> None:
        if "dopri5" in integ:
            self.method.setCurrentIndex(1)
            self.rtol.setValue(float(integ["dopri5"].get("rtol", 1e-8)))
            self.atol.setValue(float(integ["dopri5"].get("atol", 1e-8)))
        else:
            self.method.setCurrentIndex(0)
            self.step.setValue(float(integ.get("rk4", {}).get("stepS", 0.05)))

    def _input_state(self, q: dict[str, Any]) -> dict[str, Any]:
        """InputQuantity (ProtoJSON) → стан рядка таблиці: вид розподілу і параметри p₁…p₄."""
        if "fixedValue" in q:
            return {"code": q["code"], "kind": "fixed", "params": [float(q["fixedValue"])]}
        dist = q.get("distribution", {})
        kind = next(iter(dist))
        if kind == "empirical":
            raw = base64.b64decode(dist[kind]["valuesF64le"])
            self._empirical[q["code"]] = [float(v) for v in np.frombuffer(raw, dtype="<f8")]
            return {"code": q["code"], "kind": kind, "params": []}
        fields = DISTRIBUTIONS[DIST_INDEX[kind]][2]
        return {"code": q["code"], "kind": kind, "params": [float(dist[kind].get(f, 0.0)) for f, _ in fields]}

    # ------------------------------------------------------------------ файли

    def _open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Відкрити експеримент", "", "Експеримент (*.json)")
        if path:
            try:
                self.open_file(Path(path))
            except (ValueError, KeyError, StopIteration) as exc:
                QMessageBox.warning(self, "Відкрити експеримент", f"Файл не вдалося прочитати: {exc}")

    def open_file(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        if "experiment" not in data:
            raise ValueError('очікується об\'єкт {"experiment": …, "run": …}')
        self.load(data["experiment"])
        if isinstance(data.get("run"), dict):
            self.loaded_run.emit(data["run"])

    def _save_dialog(self) -> None:
        try:
            self.build()
        except (ValueError, McuncError) as exc:
            QMessageBox.warning(self, "Зберегти експеримент", str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Зберегти експеримент", "experiment.json", "Експеримент (*.json)")
        if path:
            self.save_file(Path(path), self.run_provider() if callable(self.run_provider) else None)

    run_provider: Any = None

    def save_file(self, path: Path, run: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"experiment": self.build()}
        if run is not None:
            payload["run"] = run
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
