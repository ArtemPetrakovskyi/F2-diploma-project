"""SeedManager: потоки випадкових чисел (SRS-FUN-22, SRS-FUN-23, ADR-001).

Чанк k використовує ``PCG64(SeedSequence(entropy=root_seed, spawn_key=(k,)))`` — потік
визначається лише індексом чанка і не залежить від кількості процесів. Допоміжні потоки
(bootstrap, підвибірка Шапіро–Вілка, план Соболя) мають ключі довжини 2, тому не
перетинаються з потоками чанків.
"""

from __future__ import annotations

import secrets
from enum import IntEnum

import numpy as np

ROOT_SEED_MAX = 2**63 - 1


class AuxStream(IntEnum):
    BOOTSTRAP = 1
    SHAPIRO_SUBSAMPLE = 2
    SOBOL_DESIGN = 3
    COVERAGE_STUDY = 4


def new_root_seed() -> int:
    """Кореневий seed з діапазону [0; 2^63 − 1] (SRS-FUN-23)."""
    return secrets.randbits(63)


def chunk_generator(root_seed: int, chunk_index: int) -> np.random.Generator:
    if not 0 <= root_seed <= ROOT_SEED_MAX:
        raise ValueError("root_seed out of range [0, 2^63 - 1]")
    if chunk_index < 0:
        raise ValueError("chunk_index must be non-negative")
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence(entropy=root_seed, spawn_key=(chunk_index,))))


def aux_generator(root_seed: int, stream: AuxStream, sub: int = 0) -> np.random.Generator:
    seq = np.random.SeedSequence(entropy=root_seed, spawn_key=(int(stream), sub))
    return np.random.Generator(np.random.PCG64(seq))
