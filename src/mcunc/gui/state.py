"""Спільний стан GUI: метадані розподілів і величин, еталонні набори, контекст вікна."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, Signal

from mcunc.gui.client import EngineClient
from mcunc.gui.theme import LIGHT, Palette
from mcunc.readmodel import ReadModel

# (ключ ProtoJSON, назва, [(поле ProtoJSON, позначення)])
DISTRIBUTIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("default", "За замовчуванням моделі", []),
    ("fixed", "Стала величина", [("value", "значення")]),
    ("normal", "Нормальний", [("mean", "μ"), ("std", "σ")]),
    ("uniform", "Рівномірний", [("lower", "a"), ("upper", "b")]),
    ("triangular", "Трикутний", [("lower", "a"), ("mode", "c"), ("upper", "b")]),
    ("truncatedNormal", "Усічений нормальний", [("mean", "μ"), ("std", "σ"), ("lower", "a"), ("upper", "b")]),
    ("lognormal", "Логнормальний", [("logMean", "μ(ln x)"), ("logStd", "σ(ln x)")]),
    ("weibull", "Вейбулла", [("shape", "k"), ("scale", "λ"), ("location", "x₀")]),
    ("empirical", "Емпіричний (з файлу)", []),
]
DIST_INDEX = {key: i for i, (key, _, _) in enumerate(DISTRIBUTIONS)}
DIST_DB = {"normal": "NORMAL", "uniform": "UNIFORM", "triangular": "TRIANGULAR", "truncatedNormal": "TRUNCATED_NORMAL",
           "lognormal": "LOGNORMAL", "weibull": "WEIBULL", "empirical": "EMPIRICAL"}
DB_PARAM = {"mean": "MEAN", "std": "STD", "lower": "LOWER", "upper": "UPPER", "mode": "MODE", "logMean": "LOG_MEAN",
            "logStd": "LOG_STD", "shape": "SHAPE", "scale": "SCALE", "location": "LOCATION"}

QUANTITIES: list[tuple[str, str, str, str]] = [
    # (ProtoJSON, ім'я в БД, назва, одиниця)
    ("QUANTITY_RANGE", "RANGE", "Дальність R", "м"),
    ("QUANTITY_TIME_OF_FLIGHT", "TIME_OF_FLIGHT", "Час польоту T", "с"),
    ("QUANTITY_MAX_HEIGHT", "MAX_HEIGHT", "Максимальна висота H", "м"),
    ("QUANTITY_IMPACT_X", "IMPACT_X", "Точка падіння x", "м"),
    ("QUANTITY_IMPACT_Z", "IMPACT_Z", "Бічне відхилення z", "м"),
]
Q_LABEL = {q: f"{name}, {unit}" for q, _, name, unit in QUANTITIES}
Q_DB = {q: db for q, db, _, _ in QUANTITIES}

# Еталонний набір джерел невизначеності d = 8 (SRS, розділ 0)
REFERENCE: dict[str, tuple[str, list[float]]] = {
    "v0": ("normal", [250.0, 2.0]),
    "elevation": ("normal", [45.0, 0.5]),
    "azimuth": ("normal", [0.0, 0.3]),
    "mass": ("uniform", [0.98, 1.02]),
    "cd": ("triangular", [0.23, 0.25, 0.27]),
    "diameter": ("normal", [0.05, 0.0002]),
    "wind_x": ("normal", [0.0, 2.0]),
    "wind_z": ("normal", [0.0, 2.0]),
}
REFERENCE_CORRELATIONS = {("v0", "elevation"): 0.3}

TERMINAL = {"RUN_STATUS_SUCCEEDED", "RUN_STATUS_FAILED", "RUN_STATUS_CANCELLED"}
FAILURE_TEXT = {
    "FAILURE_REASON_FAILURE_RATE_EXCEEDED": "частка невдалих траєкторій перевищила 1 % (NaN або ліміт кроків)",
    "FAILURE_REASON_WORKER_CRASHED": "робочий процес завершився аварійно",
    "FAILURE_REASON_CHUNK_TIMEOUT": "чанк не завершився за відведений час",
    "FAILURE_REASON_DERIVATIVE_FAILED": "нечислове значення моделі при обчисленні похідних GUM",
    "FAILURE_REASON_INTERNAL": "внутрішня помилка ядра",
}
METHODS = [
    ("SENSITIVITY_METHOD_SRC", "SRC", "Стандартизовані регресійні коефіцієнти (запуск Монте-Карло); "
     "помаранчевий — від'ємний вплив"),
    ("SENSITIVITY_METHOD_SOBOL_FIRST", "Соболь S₁", "Індекси першого порядку (запуск «Соболь»)"),
    ("SENSITIVITY_METHOD_SOBOL_TOTAL", "Соболь Sₜ", "Індекси повного порядку (запуск «Соболь»)"),
    ("SENSITIVITY_METHOD_OAT", "OAT", "Піврізниця виходу між квантилями Φ(±1) кожної величини "
     "(запуск «One-at-a-time»); помаранчевий — від'ємний вплив"),
    ("SENSITIVITY_METHOD_GUM_COEFFICIENT", "GUM cᵢ·uᵢ", "Внесок за законом поширення невизначеностей"),
]


@dataclass
class RunRef:
    name: str
    seed: str = ""
    status: str = ""
    kind: str = ""
    title: str = ""
    model: str = ""

    @property
    def uuid(self) -> str:
        return self.name.rsplit("/", 1)[-1]

    @property
    def short(self) -> str:
        return self.uuid[:8]


class AppContext(QObject):
    """Спільний контекст сторінок: клієнт ядра, read model, поточний запуск, тема."""

    run_selected = Signal(object)  # RunRef
    run_finished = Signal(object)  # RunRef
    compare_added = Signal(object)  # RunRef
    palette_changed = Signal(object)
    engine_ready = Signal(dict)
    navigate = Signal(str)

    def __init__(self, client: EngineClient) -> None:
        super().__init__()
        self.client = client
        self.read_model: ReadModel | None = None
        self.info: dict[str, Any] = {}
        self.palette: Palette = LIGHT
        self.current: RunRef | None = None
        self.results: dict[str, dict[str, Any]] = {}
        self.experiments: dict[str, dict[str, Any]] = {}
        self.headless = False  # димовий тест / автоматизація: без модальних вікон

    @property
    def user_mode(self) -> bool:
        return self.info.get("accessMode") == "ACCESS_MODE_USER"

    def open_read_model(self, uri: str) -> str | None:
        if self.read_model is not None:
            self.read_model.close()
            self.read_model = None
        try:
            self.read_model = ReadModel(uri)
        except Exception as exc:  # несумісна схема -> без читання вибірок
            return str(exc)
        return None

    def samples(self, run: RunRef, quantity: str) -> Any:
        if self.read_model is None:
            return None
        return self.read_model.samples(run.uuid, Q_DB[quantity])
