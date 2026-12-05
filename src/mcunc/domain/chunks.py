"""Обчислення одного чанка (ChunkExecutorService.ExecuteChunk, 2.5.2).

Функція ``compute_chunk`` чиста: результат залежить лише від (root_seed, chunk_index,
chunk_length, конфігурації) і не залежить від процесу, у якому її викликано
(SRS-FUN-20, SRS-FUN-22, SRS-NFR-REPR-01).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from mcunc.domain.distributions import SampleGenerator
from mcunc.domain.models import assemble_model_inputs
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.seeds import chunk_generator
from mcunc.domain.types import ChunkOutcome, FloatArray, InputSpec, Quantity, SimulationSettings


@dataclass(frozen=True)
class ChunkTask:
    run_id: str
    chunk_index: int
    root_seed: int
    chunk_length: int
    model_code: str
    model_version: str
    plugin_sha256: str
    settings: SimulationSettings
    quantities: tuple[Quantity, ...]
    timeout_s: float
    inputs: tuple[InputSpec, ...] = ()
    cholesky_lower: FloatArray | None = None
    # План SOBOL/OAT: матриця m x d_model у порядку входів моделі
    design: FloatArray | None = None


def chunk_inputs(task: ChunkTask, registry: PluginRegistry) -> FloatArray:
    """Матриця входів чанка в порядку входів моделі (m x d_model)."""
    model = registry.model(task.model_code).model
    if task.design is not None:
        return np.asarray(task.design, dtype=np.float64)
    gen = SampleGenerator(task.inputs, task.cholesky_lower, registry.distributions)
    x = gen.sample(chunk_generator(task.root_seed, task.chunk_index), task.chunk_length)
    return assemble_model_inputs(model, gen.codes, x)


def compute_chunk(task: ChunkTask, registry: PluginRegistry) -> ChunkOutcome:
    started = time.perf_counter()
    model = registry.model(task.model_code).model
    xm = chunk_inputs(task, registry)
    out = model.evaluate(xm, task.settings)
    outputs: dict[Quantity, FloatArray] = {}
    for q in task.quantities:
        values = np.ascontiguousarray(out.values[q], dtype="<f8")
        values[out.failed] = np.nan
        outputs[q] = values
    return ChunkOutcome(
        chunk_index=task.chunk_index,
        n_values=int(xm.shape[0]),
        n_failed=out.n_failed,
        outputs=outputs,
        wall_time_s=time.perf_counter() - started,
    )
