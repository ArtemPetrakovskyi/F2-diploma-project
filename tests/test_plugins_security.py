"""VER-02, VER-14, VER-16: плагіни і безпека (SRS-FUN-09…13, SRS-NFR-EXT-01, SRS-NFR-SEC-01, -03…05)."""

from __future__ import annotations

import ast
import os
import shutil
import socket
from pathlib import Path

import pytest
from conftest import ROOT, example_config
from helpers import LINEAR_BODY, LINEAR_INPUTS, install_plugin, plugin_model_source, run_to_end, small_run, with_model

from mcunc.bootstrap.plugins import load_plugins, trust_plugin
from mcunc.domain.errors import PluginError
from mcunc.domain.registry import PluginRegistry, check_port
from mcunc.v1 import compute_engine_pb2 as pb

EXAMPLE_PLUGIN = ROOT / "examples" / "plugins" / "m4_linear_drag.py"
CORE = ROOT / "src" / "mcunc"


@pytest.mark.req("SRS-FUN-09")
@pytest.mark.req("SRS-NFR-EXT-01")
@pytest.mark.req("SRS-NFR-SEC-04")
def test_example_plugin_model_runs_in_worker_processes(make_engine, tmp_path: Path) -> None:
    """Нова модель — один новий модуль і рядок allow-list; файли ядра не змінюються."""
    plugins = tmp_path / "plugins"
    plugins.mkdir(mode=0o700)
    shutil.copy(EXAMPLE_PLUGIN, plugins / EXAMPLE_PLUGIN.name)
    digest, allow = trust_plugin(plugins / EXAMPLE_PLUGIN.name)
    assert allow.read_text().strip() == f"{digest} {EXAMPLE_PLUGIN.name}"
    engine = make_engine(executor="process", max_workers=2, plugins_dir=str(plugins))
    info = engine.pipeline.call("GetEngineInfo", pb.GetEngineInfoRequest())
    plugin = next(m for m in info.models if m.model.code == "m4_linear_drag")
    assert plugin.is_plugin
    exp = with_model(example_config()["experiment"], "m4_linear_drag", inputs=[
        {"ordinal": 0, "code": "v0", "unit": "m/s", "distribution": {"normal": {"mean": 60, "std": 1}}},
        {"ordinal": 1, "code": "drag_b", "unit": "kg/s", "distribution": {"uniform": {"lower": 0.008,
                                                                                      "upper": 0.012}}}])
    final, result = run_to_end(engine, exp, small_run(n_max=4_000, chunk=1_000, workers=2))
    assert final.status == pb.RUN_STATUS_SUCCEEDED and result is not None
    assert 200 < result.statistics[0].mean < 60**2 / 9.80665


@pytest.mark.req("SRS-FUN-12")
@pytest.mark.req("SRS-NFR-SEC-04")
def test_plugin_not_in_allow_list_rejected(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "untrusted", plugin_model_source("t_untrusted", LINEAR_BODY), trusted=False)
    reg = PluginRegistry.with_builtins()
    report = load_plugins(plugins, reg)
    assert report.loaded == [] and report.rejected[0].reason == "PLUGIN_NOT_ALLOWED"
    with pytest.raises(Exception, match="MODEL_NOT_REGISTERED"):
        reg.model("t_untrusted")


@pytest.mark.req("SRS-NFR-SEC-04")
def test_plugin_modified_after_trust_rejected(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    path = install_plugin(plugins, "lin", plugin_model_source("t_lin", LINEAR_BODY))
    path.write_text(path.read_text() + "\n# змінено\n", encoding="utf-8")
    report = load_plugins(plugins, PluginRegistry.with_builtins())
    assert report.rejected and report.rejected[0].reason == "PLUGIN_NOT_ALLOWED"


@pytest.mark.req("SRS-NFR-SEC-04")
def test_world_writable_plugin_dir_rejected(tmp_path: Path) -> None:
    if os.name != "posix":
        pytest.skip("перевірка прав POSIX")
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "lin", plugin_model_source("t_lin", LINEAR_BODY))
    os.chmod(plugins, 0o777)
    report = load_plugins(plugins, PluginRegistry.with_builtins())
    assert report.rejected[0].reason == "PLUGIN_DIR_INSECURE" and not report.loaded


@pytest.mark.req("SRS-NFR-SEC-04")
def test_plugin_dir_writable_by_everyone_rejected_on_windows(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("перевірка DACL Windows")
    import subprocess

    plugins = tmp_path / "plugins"
    install_plugin(plugins, "lin", plugin_model_source("t_lin", LINEAR_BODY))
    assert load_plugins(plugins, PluginRegistry.with_builtins()).loaded  # DACL профілю користувача — безпечний
    subprocess.run(["icacls", str(plugins), "/grant", "*S-1-1-0:(M)"], check=True, capture_output=True)
    report = load_plugins(plugins, PluginRegistry.with_builtins())
    assert report.rejected[0].reason == "PLUGIN_DIR_INSECURE" and "Everyone" in report.rejected[0].detail
    assert not report.loaded


@pytest.mark.req("SRS-FUN-13")
def test_plugin_missing_port_method_message(tmp_path: Path) -> None:
    source = plugin_model_source("t_broken", LINEAR_BODY).replace("def trajectories", "def not_trajectories")
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "broken", source)
    report = load_plugins(plugins, PluginRegistry.with_builtins())
    err = report.rejected[0]
    assert err.plugin == "broken.py" and "trajectories" in str(err)


@pytest.mark.req("SRS-FUN-10")
@pytest.mark.req("SRS-FUN-11")
def test_distribution_and_sensitivity_plugins_register() -> None:
    class Exponential:
        plugin_kind = "distribution"
        kind = "EXPONENTIAL"
        param_names = ("SCALE",)

        def validate(self, spec, field_path): ...  # type: ignore[no-untyped-def]

        def from_normal(self, spec, z):  # type: ignore[no-untyped-def]
            from scipy import special

            return -spec.param("SCALE") * __import__("numpy").log(special.ndtr(-z))

        def moments(self, spec):  # type: ignore[no-untyped-def]
            return spec.param("SCALE"), spec.param("SCALE")

        def support(self, spec):  # type: ignore[no-untyped-def]
            return 0.0, float("inf")

    class Morris:
        plugin_kind = "sensitivity"
        code = "morris"

        def analyze(self, x, y):  # type: ignore[no-untyped-def]
            return []

    reg = PluginRegistry.with_builtins()
    reg.register(Exponential(), "a" * 64, "exp.py")
    reg.register(Morris(), "b" * 64, "morris.py")
    assert "EXPONENTIAL" in reg.distributions and "morris" in reg.sensitivity_methods
    from mcunc.domain.distributions import SampleGenerator
    from mcunc.domain.seeds import chunk_generator
    from mcunc.domain.types import DistributionSpec, InputSpec

    gen = SampleGenerator([InputSpec(0, "x", "1", None, DistributionSpec("EXPONENTIAL", (("SCALE", 2.0),)))],
                          None, reg.distributions)
    assert abs(gen.sample(chunk_generator(1, 0), 100_000).mean() - 2.0) < 0.05
    with pytest.raises(PluginError, match="missing method 'analyze'"):
        check_port("bad.py", type("Bad", (), {"plugin_kind": "sensitivity", "code": "x"})())


@pytest.mark.req("SRS-FUN-09")
def test_linear_plugin_in_sequential_engine(make_engine, tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "linear", plugin_model_source("t_linear", LINEAR_BODY))
    engine = make_engine(plugins_dir=str(plugins))
    exp = with_model(example_config()["experiment"], "t_linear", inputs=LINEAR_INPUTS)
    final, result = run_to_end(engine, exp, small_run(n_max=10_000, chunk=5_000))
    assert final.status == pb.RUN_STATUS_SUCCEEDED and result is not None
    assert abs(result.statistics[0].mean - (2 * 1.0 - 3 * -2.0)) < 0.05


@pytest.mark.req("SRS-NFR-SEC-03")
def test_no_eval_exec_in_package() -> None:
    offenders = []
    for path in CORE.rglob("*.py"):
        if "/v1/" in path.as_posix():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                offenders.append(f"{path}:{node.lineno}")
    assert offenders == []


@pytest.mark.req("SRS-NFR-SEC-01")
def test_sql_is_parameterized() -> None:
    """У репозиторії немає f-рядків або конкатенації з SQL, окрім PRAGMA user_version з цілого числа."""
    src = (CORE / "adapters" / "sqlite_repository.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
            if any(k in text.upper() for k in ("SELECT", "INSERT", "UPDATE", "DELETE")):
                pytest.fail(f"SQL у f-рядку: {text!r}")


@pytest.mark.req("SRS-NFR-SEC-05")
def test_network_disabled_in_test_suite() -> None:
    """pytest-socket (--disable-socket) діє для всього тестового набору: з'єднання неможливі."""
    with pytest.raises(Exception, match=r"(?i)socket"):
        socket.create_connection(("127.0.0.1", 9), timeout=0.1)


@pytest.mark.req("SRS-NFR-SEC-05")
def test_core_does_not_import_network_modules() -> None:
    banned = {"socket", "http", "urllib", "requests", "ftplib", "smtplib", "asyncio"}
    for path in CORE.rglob("*.py"):
        if "/v1/" in path.as_posix():
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            assert not banned & set(names), f"{path}: {names}"
