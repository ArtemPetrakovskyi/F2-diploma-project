"""VER-09: збереження даних (SRS-FUN-46…51, SRS-NFR-REPR-02, SRS-NFR-DATA-01, SRS-NFR-REL-01,
SRS-NFR-SEC-01)."""

from __future__ import annotations

import hashlib
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import ROOT, example_config
from helpers import create_experiment, run_to_end, small_run

from mcunc.adapters.sqlite_repository import SUPPORTED_SCHEMA_VERSION, SqliteExperimentRepository, migrations
from mcunc.application.context import AccessMode
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.v1 import compute_engine_pb2 as pb


def test_schema_file_is_packaged_copy_of_docs() -> None:
    """Data-as-Code: міграції пакета — дослівні копії docs/data/schema.sql і docs/data/migrations/."""
    packaged = migrations()
    assert packaged[0][2] == (ROOT / "docs" / "data" / "schema.sql").read_bytes()
    for _, name, data in packaged[1:]:
        assert data == (ROOT / "docs" / "data" / "migrations" / name).read_bytes()


@pytest.mark.req("SRS-FUN-46")
@pytest.mark.req("SRS-FUN-48")
def test_run_metadata_and_digests_stored(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    run_to_end(engine, example_config()["experiment"],
               small_run(n_max=10_000, chunk=2_500, rootSeed="77", analysis={"storeSamples": False}))
    db = sqlite3.connect(engine.ctx.repository.database_path)
    row = db.execute("SELECT r.root_seed, r.chunk_size, r.samples_stored, m.version, e.python_version, "
                     "e.numpy_version, e.scipy_version, e.engine_version FROM simulation_run r "
                     "JOIN environment e ON e.id = r.environment_id JOIN experiment x ON x.id = r.experiment_id "
                     "JOIN physics_model m ON m.id = x.model_id").fetchone()
    assert row[0] == 77 and row[1] == 2_500 and row[2] == 0 and row[3] == "1.0.0"
    assert all(row[4:])
    assert db.execute("SELECT max(version) FROM schema_migration").fetchone()[0] == SUPPORTED_SCHEMA_VERSION
    digests = db.execute("SELECT count(*), count(payload) FROM output_sample").fetchone()
    assert digests == (4 * 5, 0)  # SHA-256 завжди, payload — лише при store_samples


@pytest.mark.req("SRS-FUN-47")
def test_results_and_status_committed_together(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    run_to_end(engine, example_config()["experiment"], small_run(n_max=4_000, chunk=1_000))
    db = sqlite3.connect(engine.ctx.repository.database_path)
    statuses = [r[0] for r in db.execute("SELECT status FROM run_status_event ORDER BY seq")]
    assert statuses == ["QUEUED", "RUNNING", "SUCCEEDED"]
    for table in ("statistic_result", "interval_result", "convergence_point", "output_sample"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0


@pytest.mark.req("SRS-FUN-49")
@pytest.mark.req("SRS-NFR-REPR-02")
def test_reproduce_run_bitwise(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    final, _ = run_to_end(engine, example_config()["experiment"],
                          small_run(n_max=30_000, chunk=5_000,
                                    adaptive={"quantity": "QUANTITY_RANGE", "targetStdError": 0.4}))
    queued = engine.pipeline.call("ReproduceRun", pb.ReproduceRunRequest(name=final.name))
    assert queued.reproduces_run == final.name and queued.root_seed == final.root_seed
    from helpers import wait_terminal

    rep = wait_terminal(engine, queued.name)
    assert rep.status == pb.RUN_STATUS_SUCCEEDED and rep.reproduction_match
    src = engine.ctx.repository.load_digests(final.name.rsplit("/", 1)[-1])
    new = engine.ctx.repository.load_digests(rep.name.rsplit("/", 1)[-1])
    assert src == new


@pytest.mark.req("SRS-FUN-49")
def test_reproduce_detects_digest_mismatch_and_incomplete_source(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    final, _ = run_to_end(engine, example_config()["experiment"], small_run(n_max=4_000, chunk=1_000))
    run_uuid = final.name.rsplit("/", 1)[-1]
    db = sqlite3.connect(engine.ctx.repository.database_path, isolation_level=None)
    db.execute("UPDATE output_sample SET sha256 = ? WHERE chunk_index = 2 AND quantity = 'RANGE' AND run_id = "
               "(SELECT id FROM simulation_run WHERE uuid = ?)", ("0" * 64, run_uuid))
    from helpers import wait_terminal

    rep = wait_terminal(engine, engine.pipeline.call("ReproduceRun", pb.ReproduceRunRequest(name=final.name)).name)
    assert rep.status == pb.RUN_STATUS_SUCCEEDED and rep.HasField("reproduction_match")
    assert not rep.reproduction_match
    db.execute("DELETE FROM output_sample WHERE chunk_index = 3 AND run_id = (SELECT id FROM simulation_run "
               "WHERE uuid = ?)", (run_uuid,))
    with pytest.raises(McuncError) as err:
        engine.pipeline.call("ReproduceRun", pb.ReproduceRunRequest(name=final.name))
    assert err.value.reason == "SOURCE_DIGESTS_INCOMPLETE"


@pytest.mark.req("SRS-FUN-50")
def test_newer_schema_refused(tmp_path: Path) -> None:
    path = tmp_path / "new.db"
    SqliteExperimentRepository(str(path)).close()
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA user_version = {SUPPORTED_SCHEMA_VERSION + 1}")
    db.close()
    with pytest.raises(McuncError) as err:
        SqliteExperimentRepository(str(path))
    assert err.value.reason == "SCHEMA_TOO_NEW"


@pytest.mark.req("SRS-FUN-50")
@pytest.mark.req("SRS-NFR-DATA-01")
def test_migration_v1_to_v2_preserves_fixture(tmp_path: Path) -> None:
    """Фікстура схеми версії 1 з даними -> міграція 0002 -> усі записи збережено."""
    path = tmp_path / "v1.db"
    db = sqlite3.connect(path, isolation_level=None)
    _, _, script = migrations()[0]
    db.executescript("BEGIN;" + script.decode() + "COMMIT;")
    db.execute("INSERT INTO schema_migration (version, checksum) VALUES (1, ?)", (hashlib.sha256(script).hexdigest(),))
    db.execute("PRAGMA user_version = 1")
    db.execute("INSERT INTO physics_model (code, version) VALUES ('m2_drag', '1.0.0')")
    db.execute("INSERT INTO experiment (uuid, model_id, title, integrator, step_s) VALUES "
               "('9b2e6f3a-4c1d-4e8b-a7f2-3d5c8e1b0a94', 1, 'фікстура', 'RK4', 0.05)")
    db.execute("INSERT INTO input_quantity (experiment_id, ordinal, code, unit, fixed_value) VALUES (1, 0, 'v0', "
               "'m/s', 250.0)")
    db.execute("INSERT INTO environment (engine_version, python_version, numpy_version, scipy_version, platform) "
               "VALUES ('0.0.1', '3.13.0', '2.5.0', '1.18.0', 'test')")
    db.execute("INSERT INTO simulation_run (uuid, experiment_id, environment_id, kind, root_seed, chunk_size, workers, "
               "n_max) VALUES ('5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b', 1, 1, 'MONTE_CARLO', 42, 10, 1, 100)")
    before = {t: db.execute(f"SELECT * FROM {t}").fetchall()
              for t in ("experiment", "input_quantity", "environment", "run_status_event")}
    db.close()
    repo = SqliteExperimentRepository(str(path))
    assert repo.schema_version() == 2 and repo.integrity_check() == "ok"
    db = sqlite3.connect(path)
    for table, rows in before.items():
        assert db.execute(f"SELECT * FROM {table}").fetchall() == rows
    run = repo.get_run("5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b")
    assert run is not None and run.config.root_seed == 42


@pytest.mark.req("SRS-FUN-51")
def test_guest_mode_does_not_touch_profile_db(make_engine, tmp_path: Path) -> None:
    profile = tmp_path / "profile.db"
    user = make_engine(mode=AccessMode.USER, db_path=str(profile))
    create_experiment(user, example_config()["experiment"])
    user.close()
    digest = hashlib.sha256(profile.read_bytes()).hexdigest()
    guest = make_engine(mode=AccessMode.GUEST)
    run_to_end(guest, example_config()["experiment"], small_run(n_max=2_000, chunk=1_000))
    guest_dir = guest.guest_dir
    assert guest_dir and Path(guest_dir).exists()
    listed = guest.pipeline.call("ListExperiments", pb.ListExperimentsRequest())
    assert len(listed.experiments) == 1  # лише БД сеансу
    guest.close()
    assert not Path(guest_dir).exists()
    assert hashlib.sha256(profile.read_bytes()).hexdigest() == digest


@pytest.mark.req("SRS-NFR-SEC-01")
def test_sql_injection_strings_stored_verbatim(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    exp = example_config()["experiment"]
    exp["title"] = "'); DROP TABLE experiment;--"
    created = create_experiment(engine, exp)
    assert engine.pipeline.call("GetExperiment", pb.GetExperimentRequest(name=created.name)).title == exp["title"]
    db = sqlite3.connect(engine.ctx.repository.database_path)
    assert db.execute("SELECT count(*) FROM sqlite_master WHERE name = 'experiment'").fetchone()[0] == 1


def test_frozen_experiment_and_etag(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    final, _ = run_to_end(engine, example_config()["experiment"], small_run(n_max=1_000, chunk=1_000))
    exp_name = final.name.split("/runs/")[0]
    exp = engine.pipeline.call("GetExperiment", pb.GetExperimentRequest(name=exp_name))
    assert exp.frozen
    db = sqlite3.connect(engine.ctx.repository.database_path, isolation_level=None)
    with pytest.raises(sqlite3.IntegrityError, match="experiment_config_frozen"):
        db.execute("UPDATE experiment SET step_s = 0.01")
    with pytest.raises(McuncError) as err:
        engine.pipeline.call("DeleteExperiment", pb.DeleteExperimentRequest(name=exp_name, etag="99"))
    assert err.value.code == StatusCode.ABORTED
    deleted = engine.pipeline.call("DeleteExperiment", pb.DeleteExperimentRequest(name=exp_name, etag=exp.etag))
    assert deleted.HasField("delete_time")
    assert len(engine.pipeline.call("ListExperiments", pb.ListExperimentsRequest()).experiments) == 0
    assert len(engine.pipeline.call("ListExperiments", pb.ListExperimentsRequest(show_deleted=True)).experiments) == 1


def test_list_experiments_keyset_pagination(make_engine) -> None:
    engine = make_engine(mode=AccessMode.USER)
    for i in range(7):
        exp = example_config()["experiment"]
        exp["title"] = f"exp {i}"
        create_experiment(engine, exp)
    seen, token = [], ""
    while True:
        page = engine.pipeline.call("ListExperiments", pb.ListExperimentsRequest(page_size=3, page_token=token))
        seen += [e.title for e in page.experiments]
        token = page.next_page_token
        if not token:
            break
    assert seen == [f"exp {i}" for i in reversed(range(7))]
    with pytest.raises(McuncError) as err:
        engine.pipeline.call("ListExperiments", pb.ListExperimentsRequest(page_token="garbage!"))
    assert err.value.reason == "INVALID_PAGE_TOKEN"


@pytest.mark.req("SRS-NFR-REL-01")
def test_integrity_after_sigkill_during_writes(tmp_path: Path) -> None:
    """Harness примусового завершення: процес запису отримує SIGKILL у випадковий момент."""
    if sys.platform == "win32":
        pytest.skip("SIGKILL недоступний у Windows; перевірка виконується в Ubuntu")
    iterations = int(os.environ.get("MCUNC_REL01_ITERATIONS", "20"))
    path = tmp_path / "kill.db"
    writer = ROOT / "tests" / "kill_writer.py"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    committed = []
    for i in range(iterations):
        proc = subprocess.Popen([sys.executable, str(writer), str(path)], env=env, stdout=subprocess.PIPE)
        assert proc.stdout is not None and proc.stdout.readline().strip() == b"READY"  # записувач у циклі запису
        time.sleep(0.15 + 0.05 * (i % 7))
        proc.send_signal(signal.SIGKILL)
        proc.wait()
        proc.stdout.close()
        db = sqlite3.connect(path)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        committed.append(db.execute("SELECT count(*) FROM simulation_run WHERE status = 'SUCCEEDED'").fetchone()[0])
        db.close()
    # SIGKILL справді переривав запис: кожна ітерація додавала завершені транзакції
    assert all(b > a for a, b in zip([0, *committed], committed, strict=False)), committed
    print(f"REL-01: {iterations} SIGKILL, integrity_check ok; committed runs {committed[-1]}")


def test_orphan_runs_recovered_on_start(make_engine, tmp_path: Path) -> None:
    path = tmp_path / "orphan.db"
    engine = make_engine(mode=AccessMode.USER, db_path=str(path))
    created = create_experiment(engine, example_config()["experiment"])
    from mcunc.application.mapping import experiment_from_proto  # noqa: F401
    from mcunc.domain.types import AnalysisOptions, RunConfig, RunKind

    repo = engine.ctx.repository
    repo.create_run("5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b", created.name.split("/")[1],
                    RunConfig(RunKind.MONTE_CARLO, 1, 10, 1, 100, AnalysisOptions()), engine.ctx.environment)
    engine.close()
    restarted = make_engine(mode=AccessMode.USER, db_path=str(path))
    assert restarted.orphan_runs == ["5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b"]
    run = restarted.ctx.repository.get_run("5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b")
    assert run is not None and run.status.name == "FAILED" and run.failure_reason.name == "INTERNAL"
