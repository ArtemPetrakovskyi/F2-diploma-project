"""Спільні фікстури тестів. Маркер ``@pytest.mark.req("SRS-…")`` задає трасування до вимог
(SRS-NFR-QUAL-04, скрипт tools/check_traceability.py)."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
# Дочірні процеси (spawn, CLI, GUI) імпортують mcunc з того самого дерева
os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SRC), os.environ.get("PYTHONPATH", "")]))

from mcunc.application.context import AccessMode  # noqa: E402
from mcunc.bootstrap.composition import Engine, EngineConfig, build_engine  # noqa: E402
from mcunc.domain.types import (  # noqa: E402
    CorrelationSpec,
    DistributionSpec,
    InputSpec,
    IntegratorSettings,
    SimulationSettings,
)

EXAMPLE = ROOT / "examples" / "m2_reference.json"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCUNC_HOME", str(tmp_path / "home"))


def normal(code: str, ordinal: int, unit: str, mean: float, std: float) -> InputSpec:
    return InputSpec(ordinal, code, unit, None, DistributionSpec("NORMAL", (("MEAN", mean), ("STD", std))))


@pytest.fixture
def reference_inputs() -> tuple[InputSpec, ...]:
    """Еталонний набір d = 8 (SRS, розділ 0)."""
    return (
        normal("v0", 0, "m/s", 250.0, 2.0),
        normal("elevation", 1, "deg", 45.0, 0.5),
        normal("azimuth", 2, "deg", 0.0, 0.3),
        InputSpec(3, "mass", "kg", None, DistributionSpec("UNIFORM", (("LOWER", 0.98), ("UPPER", 1.02)))),
        InputSpec(4, "cd", "1", None, DistributionSpec("TRIANGULAR", (("LOWER", 0.23), ("MODE", 0.25),
                                                                       ("UPPER", 0.27)))),
        normal("diameter", 5, "m", 0.05, 0.0002),
        normal("wind_x", 6, "m/s", 0.0, 2.0),
        normal("wind_z", 7, "m/s", 0.0, 2.0),
    )


@pytest.fixture
def reference_correlations() -> tuple[CorrelationSpec, ...]:
    return (CorrelationSpec(0, 1, 0.3),)


@pytest.fixture
def rk4() -> SimulationSettings:
    return SimulationSettings(IntegratorSettings("RK4", step_s=0.05), 0.0, 100_000)


def example_config() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def make_engine(tmp_path: Path) -> Iterator:
    engines: list[Engine] = []

    def factory(mode: AccessMode = AccessMode.GUEST, executor: str = "sequential", **kw: object) -> Engine:
        kw.setdefault("log_path", str(tmp_path / f"log{len(engines)}.jsonl"))
        if mode == AccessMode.USER:
            kw.setdefault("db_path", str(tmp_path / "profile.db"))
        engine = build_engine(EngineConfig(access_mode=mode, executor=executor, **kw))  # type: ignore[arg-type]
        engines.append(engine)
        return engine

    yield factory
    for e in engines:
        e.close()


def rng(seed: int = 12345) -> np.random.Generator:
    return np.random.default_rng(seed)
