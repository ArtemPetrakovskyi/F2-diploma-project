from buf.validate import validate_pb2 as _validate_pb2
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Quantity(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    QUANTITY_UNSPECIFIED: _ClassVar[Quantity]
    QUANTITY_RANGE: _ClassVar[Quantity]
    QUANTITY_TIME_OF_FLIGHT: _ClassVar[Quantity]
    QUANTITY_MAX_HEIGHT: _ClassVar[Quantity]
    QUANTITY_IMPACT_X: _ClassVar[Quantity]
    QUANTITY_IMPACT_Z: _ClassVar[Quantity]
QUANTITY_UNSPECIFIED: Quantity
QUANTITY_RANGE: Quantity
QUANTITY_TIME_OF_FLIGHT: Quantity
QUANTITY_MAX_HEIGHT: Quantity
QUANTITY_IMPACT_X: Quantity
QUANTITY_IMPACT_Z: Quantity

class ModelRef(_message.Message):
    __slots__ = ("code", "version")
    CODE_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    code: str
    version: str
    def __init__(self, code: _Optional[str] = ..., version: _Optional[str] = ...) -> None: ...

class IntegratorSettings(_message.Message):
    __slots__ = ("rk4", "dopri5")
    RK4_FIELD_NUMBER: _ClassVar[int]
    DOPRI5_FIELD_NUMBER: _ClassVar[int]
    rk4: Rk4Settings
    dopri5: DormandPrinceSettings
    def __init__(self, rk4: _Optional[_Union[Rk4Settings, _Mapping]] = ..., dopri5: _Optional[_Union[DormandPrinceSettings, _Mapping]] = ...) -> None: ...

class Rk4Settings(_message.Message):
    __slots__ = ("step_s",)
    STEP_S_FIELD_NUMBER: _ClassVar[int]
    step_s: float
    def __init__(self, step_s: _Optional[float] = ...) -> None: ...

class DormandPrinceSettings(_message.Message):
    __slots__ = ("rtol", "atol")
    RTOL_FIELD_NUMBER: _ClassVar[int]
    ATOL_FIELD_NUMBER: _ClassVar[int]
    rtol: float
    atol: float
    def __init__(self, rtol: _Optional[float] = ..., atol: _Optional[float] = ...) -> None: ...

class InputQuantity(_message.Message):
    __slots__ = ("ordinal", "code", "unit", "fixed_value", "distribution")
    ORDINAL_FIELD_NUMBER: _ClassVar[int]
    CODE_FIELD_NUMBER: _ClassVar[int]
    UNIT_FIELD_NUMBER: _ClassVar[int]
    FIXED_VALUE_FIELD_NUMBER: _ClassVar[int]
    DISTRIBUTION_FIELD_NUMBER: _ClassVar[int]
    ordinal: int
    code: str
    unit: str
    fixed_value: float
    distribution: Distribution
    def __init__(self, ordinal: _Optional[int] = ..., code: _Optional[str] = ..., unit: _Optional[str] = ..., fixed_value: _Optional[float] = ..., distribution: _Optional[_Union[Distribution, _Mapping]] = ...) -> None: ...

class Distribution(_message.Message):
    __slots__ = ("normal", "uniform", "triangular", "truncated_normal", "lognormal", "weibull", "empirical")
    NORMAL_FIELD_NUMBER: _ClassVar[int]
    UNIFORM_FIELD_NUMBER: _ClassVar[int]
    TRIANGULAR_FIELD_NUMBER: _ClassVar[int]
    TRUNCATED_NORMAL_FIELD_NUMBER: _ClassVar[int]
    LOGNORMAL_FIELD_NUMBER: _ClassVar[int]
    WEIBULL_FIELD_NUMBER: _ClassVar[int]
    EMPIRICAL_FIELD_NUMBER: _ClassVar[int]
    normal: NormalDistribution
    uniform: UniformDistribution
    triangular: TriangularDistribution
    truncated_normal: TruncatedNormalDistribution
    lognormal: LognormalDistribution
    weibull: WeibullDistribution
    empirical: EmpiricalDistribution
    def __init__(self, normal: _Optional[_Union[NormalDistribution, _Mapping]] = ..., uniform: _Optional[_Union[UniformDistribution, _Mapping]] = ..., triangular: _Optional[_Union[TriangularDistribution, _Mapping]] = ..., truncated_normal: _Optional[_Union[TruncatedNormalDistribution, _Mapping]] = ..., lognormal: _Optional[_Union[LognormalDistribution, _Mapping]] = ..., weibull: _Optional[_Union[WeibullDistribution, _Mapping]] = ..., empirical: _Optional[_Union[EmpiricalDistribution, _Mapping]] = ...) -> None: ...

class NormalDistribution(_message.Message):
    __slots__ = ("mean", "std")
    MEAN_FIELD_NUMBER: _ClassVar[int]
    STD_FIELD_NUMBER: _ClassVar[int]
    mean: float
    std: float
    def __init__(self, mean: _Optional[float] = ..., std: _Optional[float] = ...) -> None: ...

class UniformDistribution(_message.Message):
    __slots__ = ("lower", "upper")
    LOWER_FIELD_NUMBER: _ClassVar[int]
    UPPER_FIELD_NUMBER: _ClassVar[int]
    lower: float
    upper: float
    def __init__(self, lower: _Optional[float] = ..., upper: _Optional[float] = ...) -> None: ...

class TriangularDistribution(_message.Message):
    __slots__ = ("lower", "mode", "upper")
    LOWER_FIELD_NUMBER: _ClassVar[int]
    MODE_FIELD_NUMBER: _ClassVar[int]
    UPPER_FIELD_NUMBER: _ClassVar[int]
    lower: float
    mode: float
    upper: float
    def __init__(self, lower: _Optional[float] = ..., mode: _Optional[float] = ..., upper: _Optional[float] = ...) -> None: ...

class TruncatedNormalDistribution(_message.Message):
    __slots__ = ("mean", "std", "lower", "upper")
    MEAN_FIELD_NUMBER: _ClassVar[int]
    STD_FIELD_NUMBER: _ClassVar[int]
    LOWER_FIELD_NUMBER: _ClassVar[int]
    UPPER_FIELD_NUMBER: _ClassVar[int]
    mean: float
    std: float
    lower: float
    upper: float
    def __init__(self, mean: _Optional[float] = ..., std: _Optional[float] = ..., lower: _Optional[float] = ..., upper: _Optional[float] = ...) -> None: ...

class LognormalDistribution(_message.Message):
    __slots__ = ("log_mean", "log_std")
    LOG_MEAN_FIELD_NUMBER: _ClassVar[int]
    LOG_STD_FIELD_NUMBER: _ClassVar[int]
    log_mean: float
    log_std: float
    def __init__(self, log_mean: _Optional[float] = ..., log_std: _Optional[float] = ...) -> None: ...

class WeibullDistribution(_message.Message):
    __slots__ = ("shape", "scale", "location")
    SHAPE_FIELD_NUMBER: _ClassVar[int]
    SCALE_FIELD_NUMBER: _ClassVar[int]
    LOCATION_FIELD_NUMBER: _ClassVar[int]
    shape: float
    scale: float
    location: float
    def __init__(self, shape: _Optional[float] = ..., scale: _Optional[float] = ..., location: _Optional[float] = ...) -> None: ...

class EmpiricalDistribution(_message.Message):
    __slots__ = ("values_f64le",)
    VALUES_F64LE_FIELD_NUMBER: _ClassVar[int]
    values_f64le: bytes
    def __init__(self, values_f64le: _Optional[bytes] = ...) -> None: ...

class CorrelationEntry(_message.Message):
    __slots__ = ("i", "j", "rho")
    I_FIELD_NUMBER: _ClassVar[int]
    J_FIELD_NUMBER: _ClassVar[int]
    RHO_FIELD_NUMBER: _ClassVar[int]
    i: int
    j: int
    rho: float
    def __init__(self, i: _Optional[int] = ..., j: _Optional[int] = ..., rho: _Optional[float] = ...) -> None: ...

class Environment(_message.Message):
    __slots__ = ("engine_version", "python_version", "numpy_version", "scipy_version", "platform")
    ENGINE_VERSION_FIELD_NUMBER: _ClassVar[int]
    PYTHON_VERSION_FIELD_NUMBER: _ClassVar[int]
    NUMPY_VERSION_FIELD_NUMBER: _ClassVar[int]
    SCIPY_VERSION_FIELD_NUMBER: _ClassVar[int]
    PLATFORM_FIELD_NUMBER: _ClassVar[int]
    engine_version: str
    python_version: str
    numpy_version: str
    scipy_version: str
    platform: str
    def __init__(self, engine_version: _Optional[str] = ..., python_version: _Optional[str] = ..., numpy_version: _Optional[str] = ..., scipy_version: _Optional[str] = ..., platform: _Optional[str] = ...) -> None: ...
