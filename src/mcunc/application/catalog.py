"""ExperimentCatalogService: GetEngineInfo, CreateExperiment, GetExperiment, ListExperiments,
DeleteExperiment (API-RPC-01…05; SRS-FUN-14…18, SRS-FUN-46, SRS-FUN-52, SRS-FUN-55)."""

from __future__ import annotations

import base64
import json
import uuid as uuidlib

from mcunc.application.context import EngineContext
from mcunc.application.ports import ExperimentRecord, PageKey
from mcunc.domain.distributions import cholesky_for, validate_distribution
from mcunc.domain.errors import failed_precondition, invalid_argument, not_found
from mcunc.domain.models import check_input_codes
from mcunc.domain.types import ExperimentConfig

DEFAULT_PAGE_SIZE = 50


def parse_resource_uuid(name: str, prefix: str = "experiments/") -> str:
    return name[len(prefix):] if name.startswith(prefix) else name


def encode_page_token(key: PageKey) -> str:
    raw = json.dumps({"c": key.created_at, "i": key.row_id}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_page_token(token: str) -> PageKey:
    try:
        padded = token + "=" * (-len(token) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        created, row_id = data["c"], data["i"]
        if not isinstance(created, str) or not isinstance(row_id, int) or len(created) != 24:
            raise ValueError("bad token fields")
        return PageKey(created, row_id)
    except (ValueError, KeyError, TypeError) as exc:
        raise invalid_argument("page_token", "invalid page token", reason="INVALID_PAGE_TOKEN") from exc


class ExperimentCatalogService:
    def __init__(self, ctx: EngineContext) -> None:
        self._ctx = ctx

    def validate_config(self, config: ExperimentConfig) -> None:
        """Серверні перевірки, недоступні декларативним правилам контракту."""
        entry = self._ctx.registry.model(config.model_code)
        if entry.model.version != config.model_version:
            raise failed_precondition(
                "MODEL_NOT_REGISTERED",
                f"model {config.model_code} {config.model_version} is not registered "
                f"(available version {entry.model.version})",
                model=config.model_code,
            )
        check_input_codes(entry.model, [q.code for q in config.ordered_inputs])
        for pos, q in enumerate(config.inputs):
            if q.distribution is not None:
                validate_distribution(q.distribution, f"experiment.inputs[{pos}].distribution",
                                      self._ctx.registry.distributions)
        cholesky_for(config.inputs, config.correlations)
        stored_sha = self._ctx.repository.model_plugin_sha(config.model_code, config.model_version)
        if stored_sha is not None and stored_sha != (entry.plugin_sha256 or None):
            raise failed_precondition(
                "MODEL_VERSION_MISMATCH",
                "plugin file changed without a version change; bump the plugin version",
                expected=stored_sha, actual=entry.plugin_sha256 or "",
            )

    def create_experiment(self, config: ExperimentConfig) -> ExperimentRecord:
        self.validate_config(config)
        rec = self._ctx.repository.create_experiment(str(uuidlib.uuid4()), config, self._ctx.owner_id)
        self._ctx.logger.info("EXPERIMENT_CREATED", experiment=rec.name, model=config.model_code,
                              d=len(config.inputs))
        return rec

    def get_experiment(self, name: str) -> ExperimentRecord:
        rec = self._ctx.repository.get_experiment(parse_resource_uuid(name))
        if rec is None:
            raise not_found(name)
        return rec

    def list_experiments(self, page_size: int, page_token: str, show_deleted: bool
                         ) -> tuple[list[ExperimentRecord], str]:
        after = decode_page_token(page_token) if page_token else None
        records, key = self._ctx.repository.list_experiments(page_size or DEFAULT_PAGE_SIZE, after, show_deleted)
        return records, encode_page_token(key) if key else ""

    def delete_experiment(self, name: str, etag: str) -> ExperimentRecord:
        rec = self._ctx.repository.soft_delete_experiment(parse_resource_uuid(name), int(etag))
        self._ctx.logger.info("EXPERIMENT_DELETED", experiment=rec.name)
        return rec
