from buf.validate import validate_pb2 as _validate_pb2
from mcunc.v1 import types_pb2 as _types_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class ExecuteChunkRequest(_message.Message):
    __slots__ = ("run_id", "chunk_index", "root_seed", "chunk_length", "model", "plugin_sha256", "integrator", "impact_height_m", "max_steps", "quantities", "random", "design_matrix_f64le", "timeout_s")
    RUN_ID_FIELD_NUMBER: _ClassVar[int]
    CHUNK_INDEX_FIELD_NUMBER: _ClassVar[int]
    ROOT_SEED_FIELD_NUMBER: _ClassVar[int]
    CHUNK_LENGTH_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    PLUGIN_SHA256_FIELD_NUMBER: _ClassVar[int]
    INTEGRATOR_FIELD_NUMBER: _ClassVar[int]
    IMPACT_HEIGHT_M_FIELD_NUMBER: _ClassVar[int]
    MAX_STEPS_FIELD_NUMBER: _ClassVar[int]
    QUANTITIES_FIELD_NUMBER: _ClassVar[int]
    RANDOM_FIELD_NUMBER: _ClassVar[int]
    DESIGN_MATRIX_F64LE_FIELD_NUMBER: _ClassVar[int]
    TIMEOUT_S_FIELD_NUMBER: _ClassVar[int]
    run_id: str
    chunk_index: int
    root_seed: int
    chunk_length: int
    model: _types_pb2.ModelRef
    plugin_sha256: str
    integrator: _types_pb2.IntegratorSettings
    impact_height_m: float
    max_steps: int
    quantities: _containers.RepeatedScalarFieldContainer[_types_pb2.Quantity]
    random: RandomSampling
    design_matrix_f64le: bytes
    timeout_s: float
    def __init__(self, run_id: _Optional[str] = ..., chunk_index: _Optional[int] = ..., root_seed: _Optional[int] = ..., chunk_length: _Optional[int] = ..., model: _Optional[_Union[_types_pb2.ModelRef, _Mapping]] = ..., plugin_sha256: _Optional[str] = ..., integrator: _Optional[_Union[_types_pb2.IntegratorSettings, _Mapping]] = ..., impact_height_m: _Optional[float] = ..., max_steps: _Optional[int] = ..., quantities: _Optional[_Iterable[_Union[_types_pb2.Quantity, str]]] = ..., random: _Optional[_Union[RandomSampling, _Mapping]] = ..., design_matrix_f64le: _Optional[bytes] = ..., timeout_s: _Optional[float] = ...) -> None: ...

class RandomSampling(_message.Message):
    __slots__ = ("inputs", "cholesky_lower_f64le")
    INPUTS_FIELD_NUMBER: _ClassVar[int]
    CHOLESKY_LOWER_F64LE_FIELD_NUMBER: _ClassVar[int]
    inputs: _containers.RepeatedCompositeFieldContainer[_types_pb2.InputQuantity]
    cholesky_lower_f64le: bytes
    def __init__(self, inputs: _Optional[_Iterable[_Union[_types_pb2.InputQuantity, _Mapping]]] = ..., cholesky_lower_f64le: _Optional[bytes] = ...) -> None: ...

class ExecuteChunkResponse(_message.Message):
    __slots__ = ("chunk_index", "n_values", "n_failed", "outputs", "wall_time_s")
    CHUNK_INDEX_FIELD_NUMBER: _ClassVar[int]
    N_VALUES_FIELD_NUMBER: _ClassVar[int]
    N_FAILED_FIELD_NUMBER: _ClassVar[int]
    OUTPUTS_FIELD_NUMBER: _ClassVar[int]
    WALL_TIME_S_FIELD_NUMBER: _ClassVar[int]
    chunk_index: int
    n_values: int
    n_failed: int
    outputs: _containers.RepeatedCompositeFieldContainer[QuantityValues]
    wall_time_s: float
    def __init__(self, chunk_index: _Optional[int] = ..., n_values: _Optional[int] = ..., n_failed: _Optional[int] = ..., outputs: _Optional[_Iterable[_Union[QuantityValues, _Mapping]]] = ..., wall_time_s: _Optional[float] = ...) -> None: ...

class QuantityValues(_message.Message):
    __slots__ = ("quantity", "values_f64le")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    VALUES_F64LE_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    values_f64le: bytes
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., values_f64le: _Optional[bytes] = ...) -> None: ...
