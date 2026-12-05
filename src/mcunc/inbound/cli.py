"""CliController: команди ``mcunc run | reproduce | validate | export | serve | plugin | info``
(SRS-FUN-57, SRS-IF-02, API-CLI-01…04).

Коди завершення: 0 — успіх; 2 — некоректні аргументи або INVALID_ARGUMENT; 3 — запуск
завершився зі статусом FAILED або CANCELLED; 4 — NOT_FOUND, FAILED_PRECONDITION,
PERMISSION_DENIED; 64 — ``serve`` зі stdin, що не є pipe; 70 — INTERNAL.
CLI проходить той самий ланцюг RequestValidator → AccessPolicyGuard → CommandBus, що й RPC.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from google.protobuf import json_format

from mcunc.application.context import AccessMode
from mcunc.application.progress import Subscription
from mcunc.bootstrap.composition import Engine, EngineConfig, build_engine
from mcunc.bootstrap.plugins import trust_plugin
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.middleware.pipeline import (
    EXIT_INTERNAL,
    EXIT_INVALID,
    EXIT_OK,
    EXIT_PRECONDITION,
    EXIT_RUN_FAILED,
    EXIT_USAGE_STDIN,
)
from mcunc.v1 import compute_engine_pb2 as pb

MAX_CONFIG_BYTES = 16 * 1024 * 1024
FORMATS = {"pdf": pb.REPORT_FORMAT_PDF, "html": pb.REPORT_FORMAT_HTML, "csv": pb.REPORT_FORMAT_CSV}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(EXIT_INVALID, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="mcunc", description="Monte Carlo Uncertainty System — обчислювальне ядро і CLI")
    p.add_argument("--access-mode", choices=["guest", "user"], default="user",
                   help="режим доступу: guest — тимчасова БД сеансу; user — БД профілю")
    p.add_argument("--profile", default="default", help="ім'я локального профілю (режим user)")
    p.add_argument("--db", help="шлях до файлу БД профілю (режим user)")
    p.add_argument("--plugins-dir", help="каталог плагінів з allow-list plugins.allow")
    p.add_argument("--max-workers", type=int, help="верхня межа кількості робочих процесів")
    p.add_argument("--log-file", help="файл журналу JSON Lines")
    p.add_argument("--executor", choices=["process", "sequential"], default="process", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="створити експеримент із файлу ProtoJSON і виконати запуск")
    run.add_argument("--experiment", required=True, type=Path,
                     help='файл JSON {"experiment": Experiment, "run": Run} у ProtoJSON')
    run.add_argument("--seed", type=int, help="кореневий seed 0..2^63-1")
    run.add_argument("--workers", type=int, help="кількість робочих процесів P")
    run.add_argument("--n-max", type=int, help="верхня межа кількості обчислень N_max")
    run.add_argument("--quiet", action="store_true", help="не виводити прогрес у stderr")
    run.add_argument("--print-result", action="store_true", help="вивести RunResult другим рядком stdout")

    rep = sub.add_parser("reproduce", help="відтворити запуск за збереженим seed (режим user)")
    rep.add_argument("run_name", help="experiments/{e}/runs/{r}")
    rep.add_argument("--quiet", action="store_true")

    val = sub.add_parser("validate", help="валідація збереженого запуску проти GUM")
    val.add_argument("run_name")

    exp = sub.add_parser("export", help="експорт звіту PDF, HTML або CSV")
    exp.add_argument("run_name")
    exp.add_argument("--format", choices=sorted(FORMATS), required=True)
    exp.add_argument("--out", required=True, help="абсолютний шлях каталогу звітів")
    exp.add_argument("--file-name", help="ім'я файлу без роздільників шляху")
    exp.add_argument("--overwrite", action="store_true")

    sub.add_parser("serve", help="JSON-RPC 2.0 через stdio (для Desktop GUI)")
    sub.add_parser("info", help="версія ядра, моделі та їхні входи")

    plugin = sub.add_parser("plugin", help="керування плагінами")
    psub = plugin.add_subparsers(dest="plugin_command", required=True)
    trust = psub.add_parser("trust", help="додати SHA-256 файлу плагіна до allow-list")
    trust.add_argument("file", type=Path)
    trust.add_argument("--yes", action="store_true", help="підтвердити без запиту")
    psub.add_parser("list", help="завантажені та відхилені плагіни")
    return p


def _json(msg: Any) -> str:
    return json.dumps(json_format.MessageToDict(msg), ensure_ascii=False, separators=(",", ":"))


def _wait(engine: Engine, name: str, quiet: bool) -> pb.Run:
    sub = engine.pipeline.call("WatchRun", pb.WatchRunRequest(name=name))
    assert isinstance(sub, Subscription)
    while True:
        event = sub.take(timeout=0.5)
        if event is None:
            continue
        if not quiet:
            p = event.progress
            sys.stderr.write(f"\r{event.status.name:<9} chunks {p.completed_chunks}/{p.planned_chunks} "
                             f"(max {p.max_chunks})  N={p.n_completed}  failed={p.n_failed}   ")
            sys.stderr.flush()
        if event.terminal:
            if not quiet:
                sys.stderr.write("\n")
            break
    result = engine.pipeline.call("GetRun", pb.GetRunRequest(name=name))
    assert isinstance(result, pb.Run)
    return result


def _load_config(path: Path) -> tuple[pb.Experiment, pb.Run]:
    if path.stat().st_size > MAX_CONFIG_BYTES:
        raise McuncError(StatusCode.INVALID_ARGUMENT, "MESSAGE_TOO_LARGE", "configuration file exceeds 16 MiB")
    from mcunc.inbound.rpc_server import _JsonRejected, parse_frame

    try:
        data = parse_frame(path.read_bytes())
    except _JsonRejected as exc:
        raise McuncError(StatusCode.INVALID_ARGUMENT, "INVALID_JSON", str(exc)) from exc
    if not isinstance(data, dict) or set(data) - {"experiment", "run"} or "experiment" not in data:
        raise McuncError(StatusCode.INVALID_ARGUMENT, "INVALID_CONFIG",
                         'expected an object {"experiment": ..., "run": ...}')
    try:
        experiment = json_format.ParseDict(data["experiment"], pb.Experiment())
        run = json_format.ParseDict(data.get("run", {}), pb.Run())
    except json_format.ParseError as exc:
        raise McuncError(StatusCode.INVALID_ARGUMENT, "INVALID_PARAMS", str(exc)[:500]) from exc
    return experiment, run


def _cmd_run(engine: Engine, args: argparse.Namespace) -> int:
    experiment, run = _load_config(args.experiment)
    if args.seed is not None:
        run.root_seed = args.seed
    if args.workers is not None:
        run.workers = args.workers
    if args.n_max is not None:
        run.n_max = args.n_max
    created = engine.pipeline.call("CreateExperiment", pb.CreateExperimentRequest(experiment=experiment))
    req = pb.CreateRunRequest(parent=created.name)
    req.run.CopyFrom(run)
    queued = engine.pipeline.call("CreateRun", req)
    final = _wait(engine, queued.name, args.quiet)
    print(_json(final))
    if args.print_result and final.status == pb.RUN_STATUS_SUCCEEDED:
        print(_json(engine.pipeline.call("GetRunResult", pb.GetRunResultRequest(name=final.name))))
    return EXIT_OK if final.status == pb.RUN_STATUS_SUCCEEDED else EXIT_RUN_FAILED


def _cmd_reproduce(engine: Engine, args: argparse.Namespace) -> int:
    queued = engine.pipeline.call("ReproduceRun", pb.ReproduceRunRequest(name=args.run_name))
    final = _wait(engine, queued.name, args.quiet)
    print(_json(final))
    if final.status != pb.RUN_STATUS_SUCCEEDED:
        return EXIT_RUN_FAILED
    return EXIT_OK if final.reproduction_match else EXIT_RUN_FAILED


def _cmd_validate(engine: Engine, args: argparse.Namespace) -> int:
    engine.pipeline.call("GetRun", pb.GetRunRequest(name=args.run_name))
    gum = engine.services.gum.validate(args.run_name)
    print(f"{'quantity':<16}{'y(x̂)':>14}{'u_GUM':>12}{'u_MC':>12}{'δ':>10}{'shift':>10}")
    for g in gum:
        rel = f"{g.rel_deviation:.4%}" if g.rel_deviation is not None else "—"
        shift = f"{g.mean_shift:.4f}" if g.mean_shift is not None else "—"
        print(f"{g.quantity.name:<16}{g.y_at_estimate:>14.6g}{g.u_gum:>12.6g}{g.u_mc:>12.6g}{rel:>10}{shift:>10}")
    return EXIT_OK


def _cmd_export(engine: Engine, args: argparse.Namespace) -> int:
    file_name = args.file_name or f"{args.run_name.rsplit('/', 1)[-1]}.{args.format}"
    req = pb.ExportReportRequest(name=args.run_name, format=FORMATS[args.format], output_dir=args.out,
                                 file_name=file_name, overwrite=args.overwrite)
    print(_json(engine.pipeline.call("ExportReport", req)))
    return EXIT_OK


def _cmd_info(engine: Engine) -> int:
    print(_json(engine.pipeline.call("GetEngineInfo", pb.GetEngineInfoRequest())))
    return EXIT_OK


def _cmd_plugin(engine: Engine | None, args: argparse.Namespace) -> int:
    if args.plugin_command == "trust":
        from mcunc.bootstrap.plugins import sha256_hex

        digest = sha256_hex(args.file.read_bytes())
        print(f"{args.file.name}: sha256 {digest}")
        if not args.yes:
            answer = input("Довіряти цьому плагіну? Код плагіна виконується з правами користувача [y/N]: ")
            if answer.strip().lower() not in ("y", "yes", "т", "так"):
                return EXIT_PRECONDITION
        _, allow = trust_plugin(args.file)
        print(f"added to {allow}")
        return EXIT_OK
    assert engine is not None
    for name, digest in engine.plugin_report.loaded:
        print(f"loaded   {name} {digest}")
    for err in engine.plugin_report.rejected:
        print(f"rejected {err.plugin}: {err.reason}: {err.detail}")
    return EXIT_OK


def hang_trace(kind: str) -> None:
    """Діагностика зависань: MCUNC_TRACE_HANG=<с> — через стільки секунд стеки всіх потоків процесу
    записуються у logs/hang-<kind>-<pid>.txt (faulthandler; використовує димовий тест збірки)."""
    seconds = os.environ.get("MCUNC_TRACE_HANG")
    if not seconds:
        return
    import faulthandler

    from mcunc.bootstrap.composition import data_home

    folder = data_home() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    trace = open(folder / f"hang-{kind}-{os.getpid()}.txt", "w", encoding="utf-8")  # noqa: SIM115 - до виходу
    faulthandler.dump_traceback_later(float(seconds), repeat=False, file=trace)


def _cmd_serve(engine: Engine) -> int:
    from mcunc.inbound.rpc_server import PollingPipeReader, RpcServer

    hang_trace("engine")

    out = sys.stdout.buffer

    def write(data: bytes) -> None:
        out.write(data)
        out.flush()

    stdin = PollingPipeReader(sys.stdin.fileno()) if sys.platform == "win32" else sys.stdin.buffer
    RpcServer(engine, write).serve(stdin)  # type: ignore[arg-type]
    return EXIT_OK


def _dispatch(engine: Engine, args: argparse.Namespace) -> int:
    if args.command == "serve":
        return _cmd_serve(engine)
    if args.command == "info":
        return _cmd_info(engine)
    if args.command == "plugin":
        return _cmd_plugin(engine, args)
    handlers = {"run": _cmd_run, "reproduce": _cmd_reproduce, "validate": _cmd_validate, "export": _cmd_export}
    return handlers[args.command](engine, args)


def utf8_stdio() -> None:
    """JSON (RFC 8259) і повідомлення CLI — завжди UTF-8.

    У Windows stdout, перенаправлений у pipe, інакше має кодування локалі (cp1252 / cp1251), і кирилиця
    в описах входів моделі завершувала ``mcunc info`` помилкою UnicodeEncodeError (зокрема у збірці
    PyInstaller, де змінна PYTHONUTF8 не діє). Консоль Windows виводить UTF-8 через WriteConsoleW.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    args = build_parser().parse_args(argv)
    if args.command == "plugin" and args.plugin_command == "trust":
        return _cmd_plugin(None, args)
    if args.command == "serve" and not _stdin_is_pipe():
        sys.stderr.write("mcunc serve: stdin must be an anonymous pipe of the parent process\n")
        return EXIT_USAGE_STDIN
    config = EngineConfig(
        access_mode=AccessMode.USER if args.access_mode == "user" else AccessMode.GUEST,
        profile=args.profile, db_path=args.db, plugins_dir=args.plugins_dir, max_workers=args.max_workers,
        log_path=args.log_file, executor=args.executor,
    )
    engine: Engine | None = None
    try:
        engine = build_engine(config)
        return _dispatch(engine, args)
    except Exception as exc:  # межа процесу CLI: усе перетворюється на код завершення (2.8.5)
        return _report_error(engine, exc)
    finally:
        if engine is not None:
            engine.close()


def _report_error(engine: Engine | None, exc: Exception) -> int:
    """Повідомлення в stderr і код завершення: 2/4 — помилки запиту, 70 — внутрішня (лише errorId)."""
    if isinstance(exc, McuncError):
        sys.stderr.write(f"mcunc: {exc.code.name}: {exc.reason}: {exc.message}\n")
        for v in exc.field_violations:
            sys.stderr.write(f"  {v.field}: {v.description}\n")
        return engine.errors.exit_code(exc) if engine else _exit_for(exc)
    if isinstance(exc, OSError | ValueError):
        sys.stderr.write(f"mcunc: {type(exc).__name__}: {exc}\n")
        return EXIT_INVALID if isinstance(exc, ValueError | FileNotFoundError) else EXIT_INTERNAL
    if engine is not None:
        internal = engine.errors.normalize(exc)
        sys.stderr.write(f"mcunc: INTERNAL: error id {internal.metadata.get('errorId', '')}\n")
    else:
        sys.stderr.write(f"mcunc: INTERNAL: {type(exc).__name__}: {exc}\n")
    return EXIT_INTERNAL


def _exit_for(err: McuncError) -> int:
    from mcunc.middleware.pipeline import GlobalErrorHandler

    return GlobalErrorHandler.exit_code(err)


def _stdin_is_pipe() -> bool:
    from mcunc.inbound.rpc_server import stdin_is_pipe

    try:
        return stdin_is_pipe()
    except (OSError, ValueError, AttributeError):
        return False
