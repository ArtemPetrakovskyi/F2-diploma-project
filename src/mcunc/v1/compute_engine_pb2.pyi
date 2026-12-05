import datetime

from buf.validate import validate_pb2 as _validate_pb2
from google.protobuf import descriptor_pb2 as _descriptor_pb2
from google.protobuf import timestamp_pb2 as _timestamp_pb2
from mcunc.v1 import types_pb2 as _types_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class AccessMode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    ACCESS_MODE_UNSPECIFIED: _ClassVar[AccessMode]
    ACCESS_MODE_GUEST: _ClassVar[AccessMode]
    ACCESS_MODE_USER: _ClassVar[AccessMode]

class RunKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    RUN_KIND_UNSPECIFIED: _ClassVar[RunKind]
    RUN_KIND_MONTE_CARLO: _ClassVar[RunKind]
    RUN_KIND_SOBOL: _ClassVar[RunKind]
    RUN_KIND_OAT: _ClassVar[RunKind]

class RunStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    RUN_STATUS_UNSPECIFIED: _ClassVar[RunStatus]
    RUN_STATUS_QUEUED: _ClassVar[RunStatus]
    RUN_STATUS_RUNNING: _ClassVar[RunStatus]
    RUN_STATUS_SUCCEEDED: _ClassVar[RunStatus]
    RUN_STATUS_FAILED: _ClassVar[RunStatus]
    RUN_STATUS_CANCELLED: _ClassVar[RunStatus]

class FailureReason(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    FAILURE_REASON_UNSPECIFIED: _ClassVar[FailureReason]
    FAILURE_REASON_FAILURE_RATE_EXCEEDED: _ClassVar[FailureReason]
    FAILURE_REASON_WORKER_CRASHED: _ClassVar[FailureReason]
    FAILURE_REASON_CHUNK_TIMEOUT: _ClassVar[FailureReason]
    FAILURE_REASON_DERIVATIVE_FAILED: _ClassVar[FailureReason]
    FAILURE_REASON_INTERNAL: _ClassVar[FailureReason]

class IntervalKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    INTERVAL_KIND_UNSPECIFIED: _ClassVar[IntervalKind]
    INTERVAL_KIND_COVERAGE_SHORTEST: _ClassVar[IntervalKind]
    INTERVAL_KIND_CI_MEAN_STUDENT: _ClassVar[IntervalKind]
    INTERVAL_KIND_CI_BOOTSTRAP_PERCENTILE: _ClassVar[IntervalKind]

class NormalityTestKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    NORMALITY_TEST_KIND_UNSPECIFIED: _ClassVar[NormalityTestKind]
    NORMALITY_TEST_KIND_DAGOSTINO_PEARSON: _ClassVar[NormalityTestKind]
    NORMALITY_TEST_KIND_SHAPIRO_WILK: _ClassVar[NormalityTestKind]

class SensitivityMethod(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SENSITIVITY_METHOD_UNSPECIFIED: _ClassVar[SensitivityMethod]
    SENSITIVITY_METHOD_SOBOL_FIRST: _ClassVar[SensitivityMethod]
    SENSITIVITY_METHOD_SOBOL_TOTAL: _ClassVar[SensitivityMethod]
    SENSITIVITY_METHOD_SRC: _ClassVar[SensitivityMethod]
    SENSITIVITY_METHOD_OAT: _ClassVar[SensitivityMethod]
    SENSITIVITY_METHOD_GUM_COEFFICIENT: _ClassVar[SensitivityMethod]

class ReportFormat(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    REPORT_FORMAT_UNSPECIFIED: _ClassVar[ReportFormat]
    REPORT_FORMAT_PDF: _ClassVar[ReportFormat]
    REPORT_FORMAT_HTML: _ClassVar[ReportFormat]
    REPORT_FORMAT_CSV: _ClassVar[ReportFormat]
ACCESS_MODE_UNSPECIFIED: AccessMode
ACCESS_MODE_GUEST: AccessMode
ACCESS_MODE_USER: AccessMode
RUN_KIND_UNSPECIFIED: RunKind
RUN_KIND_MONTE_CARLO: RunKind
RUN_KIND_SOBOL: RunKind
RUN_KIND_OAT: RunKind
RUN_STATUS_UNSPECIFIED: RunStatus
RUN_STATUS_QUEUED: RunStatus
RUN_STATUS_RUNNING: RunStatus
RUN_STATUS_SUCCEEDED: RunStatus
RUN_STATUS_FAILED: RunStatus
RUN_STATUS_CANCELLED: RunStatus
FAILURE_REASON_UNSPECIFIED: FailureReason
FAILURE_REASON_FAILURE_RATE_EXCEEDED: FailureReason
FAILURE_REASON_WORKER_CRASHED: FailureReason
FAILURE_REASON_CHUNK_TIMEOUT: FailureReason
FAILURE_REASON_DERIVATIVE_FAILED: FailureReason
FAILURE_REASON_INTERNAL: FailureReason
INTERVAL_KIND_UNSPECIFIED: IntervalKind
INTERVAL_KIND_COVERAGE_SHORTEST: IntervalKind
INTERVAL_KIND_CI_MEAN_STUDENT: IntervalKind
INTERVAL_KIND_CI_BOOTSTRAP_PERCENTILE: IntervalKind
NORMALITY_TEST_KIND_UNSPECIFIED: NormalityTestKind
NORMALITY_TEST_KIND_DAGOSTINO_PEARSON: NormalityTestKind
NORMALITY_TEST_KIND_SHAPIRO_WILK: NormalityTestKind
SENSITIVITY_METHOD_UNSPECIFIED: SensitivityMethod
SENSITIVITY_METHOD_SOBOL_FIRST: SensitivityMethod
SENSITIVITY_METHOD_SOBOL_TOTAL: SensitivityMethod
SENSITIVITY_METHOD_SRC: SensitivityMethod
SENSITIVITY_METHOD_OAT: SensitivityMethod
SENSITIVITY_METHOD_GUM_COEFFICIENT: SensitivityMethod
REPORT_FORMAT_UNSPECIFIED: ReportFormat
REPORT_FORMAT_PDF: ReportFormat
REPORT_FORMAT_HTML: ReportFormat
REPORT_FORMAT_CSV: ReportFormat
REQUIRED_ACCESS_MODE_FIELD_NUMBER: _ClassVar[int]
required_access_mode: _descriptor.FieldDescriptor

class GetEngineInfoRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class EngineInfo(_message.Message):
    __slots__ = ("engine_version", "api_version", "access_mode", "database_uri", "profile_name", "models", "max_workers")
    ENGINE_VERSION_FIELD_NUMBER: _ClassVar[int]
    API_VERSION_FIELD_NUMBER: _ClassVar[int]
    ACCESS_MODE_FIELD_NUMBER: _ClassVar[int]
    DATABASE_URI_FIELD_NUMBER: _ClassVar[int]
    PROFILE_NAME_FIELD_NUMBER: _ClassVar[int]
    MODELS_FIELD_NUMBER: _ClassVar[int]
    MAX_WORKERS_FIELD_NUMBER: _ClassVar[int]
    engine_version: str
    api_version: str
    access_mode: AccessMode
    database_uri: str
    profile_name: str
    models: _containers.RepeatedCompositeFieldContainer[ModelDescriptor]
    max_workers: int
    def __init__(self, engine_version: _Optional[str] = ..., api_version: _Optional[str] = ..., access_mode: _Optional[_Union[AccessMode, str]] = ..., database_uri: _Optional[str] = ..., profile_name: _Optional[str] = ..., models: _Optional[_Iterable[_Union[ModelDescriptor, _Mapping]]] = ..., max_workers: _Optional[int] = ...) -> None: ...

class ModelDescriptor(_message.Message):
    __slots__ = ("model", "is_plugin", "inputs")
    MODEL_FIELD_NUMBER: _ClassVar[int]
    IS_PLUGIN_FIELD_NUMBER: _ClassVar[int]
    INPUTS_FIELD_NUMBER: _ClassVar[int]
    model: _types_pb2.ModelRef
    is_plugin: bool
    inputs: _containers.RepeatedCompositeFieldContainer[InputDescriptor]
    def __init__(self, model: _Optional[_Union[_types_pb2.ModelRef, _Mapping]] = ..., is_plugin: _Optional[bool] = ..., inputs: _Optional[_Iterable[_Union[InputDescriptor, _Mapping]]] = ...) -> None: ...

class InputDescriptor(_message.Message):
    __slots__ = ("code", "unit", "description")
    CODE_FIELD_NUMBER: _ClassVar[int]
    UNIT_FIELD_NUMBER: _ClassVar[int]
    DESCRIPTION_FIELD_NUMBER: _ClassVar[int]
    code: str
    unit: str
    description: str
    def __init__(self, code: _Optional[str] = ..., unit: _Optional[str] = ..., description: _Optional[str] = ...) -> None: ...

class Experiment(_message.Message):
    __slots__ = ("name", "title", "model", "integrator", "impact_height_m", "max_steps", "inputs", "correlations", "frozen", "create_time", "update_time", "delete_time", "etag")
    NAME_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    INTEGRATOR_FIELD_NUMBER: _ClassVar[int]
    IMPACT_HEIGHT_M_FIELD_NUMBER: _ClassVar[int]
    MAX_STEPS_FIELD_NUMBER: _ClassVar[int]
    INPUTS_FIELD_NUMBER: _ClassVar[int]
    CORRELATIONS_FIELD_NUMBER: _ClassVar[int]
    FROZEN_FIELD_NUMBER: _ClassVar[int]
    CREATE_TIME_FIELD_NUMBER: _ClassVar[int]
    UPDATE_TIME_FIELD_NUMBER: _ClassVar[int]
    DELETE_TIME_FIELD_NUMBER: _ClassVar[int]
    ETAG_FIELD_NUMBER: _ClassVar[int]
    name: str
    title: str
    model: _types_pb2.ModelRef
    integrator: _types_pb2.IntegratorSettings
    impact_height_m: float
    max_steps: int
    inputs: _containers.RepeatedCompositeFieldContainer[_types_pb2.InputQuantity]
    correlations: _containers.RepeatedCompositeFieldContainer[_types_pb2.CorrelationEntry]
    frozen: bool
    create_time: _timestamp_pb2.Timestamp
    update_time: _timestamp_pb2.Timestamp
    delete_time: _timestamp_pb2.Timestamp
    etag: str
    def __init__(self, name: _Optional[str] = ..., title: _Optional[str] = ..., model: _Optional[_Union[_types_pb2.ModelRef, _Mapping]] = ..., integrator: _Optional[_Union[_types_pb2.IntegratorSettings, _Mapping]] = ..., impact_height_m: _Optional[float] = ..., max_steps: _Optional[int] = ..., inputs: _Optional[_Iterable[_Union[_types_pb2.InputQuantity, _Mapping]]] = ..., correlations: _Optional[_Iterable[_Union[_types_pb2.CorrelationEntry, _Mapping]]] = ..., frozen: _Optional[bool] = ..., create_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., update_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., delete_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., etag: _Optional[str] = ...) -> None: ...

class CreateExperimentRequest(_message.Message):
    __slots__ = ("experiment", "request_id")
    EXPERIMENT_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    experiment: Experiment
    request_id: str
    def __init__(self, experiment: _Optional[_Union[Experiment, _Mapping]] = ..., request_id: _Optional[str] = ...) -> None: ...

class GetExperimentRequest(_message.Message):
    __slots__ = ("name",)
    NAME_FIELD_NUMBER: _ClassVar[int]
    name: str
    def __init__(self, name: _Optional[str] = ...) -> None: ...

class ListExperimentsRequest(_message.Message):
    __slots__ = ("page_size", "page_token", "show_deleted")
    PAGE_SIZE_FIELD_NUMBER: _ClassVar[int]
    PAGE_TOKEN_FIELD_NUMBER: _ClassVar[int]
    SHOW_DELETED_FIELD_NUMBER: _ClassVar[int]
    page_size: int
    page_token: str
    show_deleted: bool
    def __init__(self, page_size: _Optional[int] = ..., page_token: _Optional[str] = ..., show_deleted: _Optional[bool] = ...) -> None: ...

class ListExperimentsResponse(_message.Message):
    __slots__ = ("experiments", "next_page_token")
    EXPERIMENTS_FIELD_NUMBER: _ClassVar[int]
    NEXT_PAGE_TOKEN_FIELD_NUMBER: _ClassVar[int]
    experiments: _containers.RepeatedCompositeFieldContainer[Experiment]
    next_page_token: str
    def __init__(self, experiments: _Optional[_Iterable[_Union[Experiment, _Mapping]]] = ..., next_page_token: _Optional[str] = ...) -> None: ...

class DeleteExperimentRequest(_message.Message):
    __slots__ = ("name", "etag")
    NAME_FIELD_NUMBER: _ClassVar[int]
    ETAG_FIELD_NUMBER: _ClassVar[int]
    name: str
    etag: str
    def __init__(self, name: _Optional[str] = ..., etag: _Optional[str] = ...) -> None: ...

class Run(_message.Message):
    __slots__ = ("name", "kind", "root_seed", "chunk_size", "workers", "n_max", "adaptive", "sobol_log2_n", "analysis", "status", "failure_reason", "progress", "target_reached", "reproduces_run", "reproduction_match", "environment", "create_time", "start_time", "end_time")
    NAME_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    ROOT_SEED_FIELD_NUMBER: _ClassVar[int]
    CHUNK_SIZE_FIELD_NUMBER: _ClassVar[int]
    WORKERS_FIELD_NUMBER: _ClassVar[int]
    N_MAX_FIELD_NUMBER: _ClassVar[int]
    ADAPTIVE_FIELD_NUMBER: _ClassVar[int]
    SOBOL_LOG2_N_FIELD_NUMBER: _ClassVar[int]
    ANALYSIS_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    FAILURE_REASON_FIELD_NUMBER: _ClassVar[int]
    PROGRESS_FIELD_NUMBER: _ClassVar[int]
    TARGET_REACHED_FIELD_NUMBER: _ClassVar[int]
    REPRODUCES_RUN_FIELD_NUMBER: _ClassVar[int]
    REPRODUCTION_MATCH_FIELD_NUMBER: _ClassVar[int]
    ENVIRONMENT_FIELD_NUMBER: _ClassVar[int]
    CREATE_TIME_FIELD_NUMBER: _ClassVar[int]
    START_TIME_FIELD_NUMBER: _ClassVar[int]
    END_TIME_FIELD_NUMBER: _ClassVar[int]
    name: str
    kind: RunKind
    root_seed: int
    chunk_size: int
    workers: int
    n_max: int
    adaptive: AdaptiveStop
    sobol_log2_n: int
    analysis: AnalysisOptions
    status: RunStatus
    failure_reason: FailureReason
    progress: RunProgress
    target_reached: bool
    reproduces_run: str
    reproduction_match: bool
    environment: _types_pb2.Environment
    create_time: _timestamp_pb2.Timestamp
    start_time: _timestamp_pb2.Timestamp
    end_time: _timestamp_pb2.Timestamp
    def __init__(self, name: _Optional[str] = ..., kind: _Optional[_Union[RunKind, str]] = ..., root_seed: _Optional[int] = ..., chunk_size: _Optional[int] = ..., workers: _Optional[int] = ..., n_max: _Optional[int] = ..., adaptive: _Optional[_Union[AdaptiveStop, _Mapping]] = ..., sobol_log2_n: _Optional[int] = ..., analysis: _Optional[_Union[AnalysisOptions, _Mapping]] = ..., status: _Optional[_Union[RunStatus, str]] = ..., failure_reason: _Optional[_Union[FailureReason, str]] = ..., progress: _Optional[_Union[RunProgress, _Mapping]] = ..., target_reached: _Optional[bool] = ..., reproduces_run: _Optional[str] = ..., reproduction_match: _Optional[bool] = ..., environment: _Optional[_Union[_types_pb2.Environment, _Mapping]] = ..., create_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., start_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., end_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ...) -> None: ...

class AdaptiveStop(_message.Message):
    __slots__ = ("quantity", "target_std_error")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    TARGET_STD_ERROR_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    target_std_error: float
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., target_std_error: _Optional[float] = ...) -> None: ...

class AnalysisOptions(_message.Message):
    __slots__ = ("quantile_levels", "coverage_probability", "bootstrap_resamples", "validate_against_gum", "store_samples", "ellipse_probabilities")
    QUANTILE_LEVELS_FIELD_NUMBER: _ClassVar[int]
    COVERAGE_PROBABILITY_FIELD_NUMBER: _ClassVar[int]
    BOOTSTRAP_RESAMPLES_FIELD_NUMBER: _ClassVar[int]
    VALIDATE_AGAINST_GUM_FIELD_NUMBER: _ClassVar[int]
    STORE_SAMPLES_FIELD_NUMBER: _ClassVar[int]
    ELLIPSE_PROBABILITIES_FIELD_NUMBER: _ClassVar[int]
    quantile_levels: _containers.RepeatedScalarFieldContainer[float]
    coverage_probability: float
    bootstrap_resamples: int
    validate_against_gum: bool
    store_samples: bool
    ellipse_probabilities: _containers.RepeatedScalarFieldContainer[float]
    def __init__(self, quantile_levels: _Optional[_Iterable[float]] = ..., coverage_probability: _Optional[float] = ..., bootstrap_resamples: _Optional[int] = ..., validate_against_gum: _Optional[bool] = ..., store_samples: _Optional[bool] = ..., ellipse_probabilities: _Optional[_Iterable[float]] = ...) -> None: ...

class RunProgress(_message.Message):
    __slots__ = ("completed_chunks", "planned_chunks", "max_chunks", "n_completed", "n_failed", "fraction")
    COMPLETED_CHUNKS_FIELD_NUMBER: _ClassVar[int]
    PLANNED_CHUNKS_FIELD_NUMBER: _ClassVar[int]
    MAX_CHUNKS_FIELD_NUMBER: _ClassVar[int]
    N_COMPLETED_FIELD_NUMBER: _ClassVar[int]
    N_FAILED_FIELD_NUMBER: _ClassVar[int]
    FRACTION_FIELD_NUMBER: _ClassVar[int]
    completed_chunks: int
    planned_chunks: int
    max_chunks: int
    n_completed: int
    n_failed: int
    fraction: float
    def __init__(self, completed_chunks: _Optional[int] = ..., planned_chunks: _Optional[int] = ..., max_chunks: _Optional[int] = ..., n_completed: _Optional[int] = ..., n_failed: _Optional[int] = ..., fraction: _Optional[float] = ...) -> None: ...

class CreateRunRequest(_message.Message):
    __slots__ = ("parent", "run", "request_id")
    PARENT_FIELD_NUMBER: _ClassVar[int]
    RUN_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    parent: str
    run: Run
    request_id: str
    def __init__(self, parent: _Optional[str] = ..., run: _Optional[_Union[Run, _Mapping]] = ..., request_id: _Optional[str] = ...) -> None: ...

class GetRunRequest(_message.Message):
    __slots__ = ("name",)
    NAME_FIELD_NUMBER: _ClassVar[int]
    name: str
    def __init__(self, name: _Optional[str] = ...) -> None: ...

class CancelRunRequest(_message.Message):
    __slots__ = ("name",)
    NAME_FIELD_NUMBER: _ClassVar[int]
    name: str
    def __init__(self, name: _Optional[str] = ...) -> None: ...

class WatchRunRequest(_message.Message):
    __slots__ = ("name",)
    NAME_FIELD_NUMBER: _ClassVar[int]
    name: str
    def __init__(self, name: _Optional[str] = ...) -> None: ...

class RunEvent(_message.Message):
    __slots__ = ("run", "status", "progress", "event_time")
    RUN_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    PROGRESS_FIELD_NUMBER: _ClassVar[int]
    EVENT_TIME_FIELD_NUMBER: _ClassVar[int]
    run: str
    status: RunStatus
    progress: RunProgress
    event_time: _timestamp_pb2.Timestamp
    def __init__(self, run: _Optional[str] = ..., status: _Optional[_Union[RunStatus, str]] = ..., progress: _Optional[_Union[RunProgress, _Mapping]] = ..., event_time: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ...) -> None: ...

class ReproduceRunRequest(_message.Message):
    __slots__ = ("name", "request_id")
    NAME_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    name: str
    request_id: str
    def __init__(self, name: _Optional[str] = ..., request_id: _Optional[str] = ...) -> None: ...

class GetRunResultRequest(_message.Message):
    __slots__ = ("name", "quantities")
    NAME_FIELD_NUMBER: _ClassVar[int]
    QUANTITIES_FIELD_NUMBER: _ClassVar[int]
    name: str
    quantities: _containers.RepeatedScalarFieldContainer[_types_pb2.Quantity]
    def __init__(self, name: _Optional[str] = ..., quantities: _Optional[_Iterable[_Union[_types_pb2.Quantity, str]]] = ...) -> None: ...

class RunResult(_message.Message):
    __slots__ = ("run", "statistics", "intervals", "normality_tests", "ellipses", "sensitivity", "gum_validations", "convergence")
    RUN_FIELD_NUMBER: _ClassVar[int]
    STATISTICS_FIELD_NUMBER: _ClassVar[int]
    INTERVALS_FIELD_NUMBER: _ClassVar[int]
    NORMALITY_TESTS_FIELD_NUMBER: _ClassVar[int]
    ELLIPSES_FIELD_NUMBER: _ClassVar[int]
    SENSITIVITY_FIELD_NUMBER: _ClassVar[int]
    GUM_VALIDATIONS_FIELD_NUMBER: _ClassVar[int]
    CONVERGENCE_FIELD_NUMBER: _ClassVar[int]
    run: str
    statistics: _containers.RepeatedCompositeFieldContainer[QuantityStatistics]
    intervals: _containers.RepeatedCompositeFieldContainer[Interval]
    normality_tests: _containers.RepeatedCompositeFieldContainer[NormalityTest]
    ellipses: _containers.RepeatedCompositeFieldContainer[DispersionEllipse]
    sensitivity: _containers.RepeatedCompositeFieldContainer[SensitivityIndex]
    gum_validations: _containers.RepeatedCompositeFieldContainer[GumValidation]
    convergence: _containers.RepeatedCompositeFieldContainer[ConvergencePoint]
    def __init__(self, run: _Optional[str] = ..., statistics: _Optional[_Iterable[_Union[QuantityStatistics, _Mapping]]] = ..., intervals: _Optional[_Iterable[_Union[Interval, _Mapping]]] = ..., normality_tests: _Optional[_Iterable[_Union[NormalityTest, _Mapping]]] = ..., ellipses: _Optional[_Iterable[_Union[DispersionEllipse, _Mapping]]] = ..., sensitivity: _Optional[_Iterable[_Union[SensitivityIndex, _Mapping]]] = ..., gum_validations: _Optional[_Iterable[_Union[GumValidation, _Mapping]]] = ..., convergence: _Optional[_Iterable[_Union[ConvergencePoint, _Mapping]]] = ...) -> None: ...

class QuantityStatistics(_message.Message):
    __slots__ = ("quantity", "sample_size", "mean", "median", "variance", "std", "skewness", "kurtosis", "std_error_mean", "quantiles")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    SAMPLE_SIZE_FIELD_NUMBER: _ClassVar[int]
    MEAN_FIELD_NUMBER: _ClassVar[int]
    MEDIAN_FIELD_NUMBER: _ClassVar[int]
    VARIANCE_FIELD_NUMBER: _ClassVar[int]
    STD_FIELD_NUMBER: _ClassVar[int]
    SKEWNESS_FIELD_NUMBER: _ClassVar[int]
    KURTOSIS_FIELD_NUMBER: _ClassVar[int]
    STD_ERROR_MEAN_FIELD_NUMBER: _ClassVar[int]
    QUANTILES_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    sample_size: int
    mean: float
    median: float
    variance: float
    std: float
    skewness: float
    kurtosis: float
    std_error_mean: float
    quantiles: _containers.RepeatedCompositeFieldContainer[QuantileValue]
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., sample_size: _Optional[int] = ..., mean: _Optional[float] = ..., median: _Optional[float] = ..., variance: _Optional[float] = ..., std: _Optional[float] = ..., skewness: _Optional[float] = ..., kurtosis: _Optional[float] = ..., std_error_mean: _Optional[float] = ..., quantiles: _Optional[_Iterable[_Union[QuantileValue, _Mapping]]] = ...) -> None: ...

class QuantileValue(_message.Message):
    __slots__ = ("level", "value")
    LEVEL_FIELD_NUMBER: _ClassVar[int]
    VALUE_FIELD_NUMBER: _ClassVar[int]
    level: float
    value: float
    def __init__(self, level: _Optional[float] = ..., value: _Optional[float] = ...) -> None: ...

class Interval(_message.Message):
    __slots__ = ("quantity", "kind", "probability", "lower", "upper", "bootstrap_resamples")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    PROBABILITY_FIELD_NUMBER: _ClassVar[int]
    LOWER_FIELD_NUMBER: _ClassVar[int]
    UPPER_FIELD_NUMBER: _ClassVar[int]
    BOOTSTRAP_RESAMPLES_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    kind: IntervalKind
    probability: float
    lower: float
    upper: float
    bootstrap_resamples: int
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., kind: _Optional[_Union[IntervalKind, str]] = ..., probability: _Optional[float] = ..., lower: _Optional[float] = ..., upper: _Optional[float] = ..., bootstrap_resamples: _Optional[int] = ...) -> None: ...

class NormalityTest(_message.Message):
    __slots__ = ("quantity", "test", "statistic", "p_value", "sample_size")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    TEST_FIELD_NUMBER: _ClassVar[int]
    STATISTIC_FIELD_NUMBER: _ClassVar[int]
    P_VALUE_FIELD_NUMBER: _ClassVar[int]
    SAMPLE_SIZE_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    test: NormalityTestKind
    statistic: float
    p_value: float
    sample_size: int
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., test: _Optional[_Union[NormalityTestKind, str]] = ..., statistic: _Optional[float] = ..., p_value: _Optional[float] = ..., sample_size: _Optional[int] = ...) -> None: ...

class DispersionEllipse(_message.Message):
    __slots__ = ("probability", "center_x", "center_z", "semi_major", "semi_minor", "angle_rad")
    PROBABILITY_FIELD_NUMBER: _ClassVar[int]
    CENTER_X_FIELD_NUMBER: _ClassVar[int]
    CENTER_Z_FIELD_NUMBER: _ClassVar[int]
    SEMI_MAJOR_FIELD_NUMBER: _ClassVar[int]
    SEMI_MINOR_FIELD_NUMBER: _ClassVar[int]
    ANGLE_RAD_FIELD_NUMBER: _ClassVar[int]
    probability: float
    center_x: float
    center_z: float
    semi_major: float
    semi_minor: float
    angle_rad: float
    def __init__(self, probability: _Optional[float] = ..., center_x: _Optional[float] = ..., center_z: _Optional[float] = ..., semi_major: _Optional[float] = ..., semi_minor: _Optional[float] = ..., angle_rad: _Optional[float] = ...) -> None: ...

class SensitivityIndex(_message.Message):
    __slots__ = ("input_ordinal", "input_code", "quantity", "method", "value", "ci_lower", "ci_upper")
    INPUT_ORDINAL_FIELD_NUMBER: _ClassVar[int]
    INPUT_CODE_FIELD_NUMBER: _ClassVar[int]
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    METHOD_FIELD_NUMBER: _ClassVar[int]
    VALUE_FIELD_NUMBER: _ClassVar[int]
    CI_LOWER_FIELD_NUMBER: _ClassVar[int]
    CI_UPPER_FIELD_NUMBER: _ClassVar[int]
    input_ordinal: int
    input_code: str
    quantity: _types_pb2.Quantity
    method: SensitivityMethod
    value: float
    ci_lower: float
    ci_upper: float
    def __init__(self, input_ordinal: _Optional[int] = ..., input_code: _Optional[str] = ..., quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., method: _Optional[_Union[SensitivityMethod, str]] = ..., value: _Optional[float] = ..., ci_lower: _Optional[float] = ..., ci_upper: _Optional[float] = ...) -> None: ...

class GumValidation(_message.Message):
    __slots__ = ("quantity", "y_at_estimate", "u_gum", "u_mc", "rel_deviation", "mean_shift", "reference_mean", "reference_std", "model_evaluations")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    Y_AT_ESTIMATE_FIELD_NUMBER: _ClassVar[int]
    U_GUM_FIELD_NUMBER: _ClassVar[int]
    U_MC_FIELD_NUMBER: _ClassVar[int]
    REL_DEVIATION_FIELD_NUMBER: _ClassVar[int]
    MEAN_SHIFT_FIELD_NUMBER: _ClassVar[int]
    REFERENCE_MEAN_FIELD_NUMBER: _ClassVar[int]
    REFERENCE_STD_FIELD_NUMBER: _ClassVar[int]
    MODEL_EVALUATIONS_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    y_at_estimate: float
    u_gum: float
    u_mc: float
    rel_deviation: float
    mean_shift: float
    reference_mean: float
    reference_std: float
    model_evaluations: int
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., y_at_estimate: _Optional[float] = ..., u_gum: _Optional[float] = ..., u_mc: _Optional[float] = ..., rel_deviation: _Optional[float] = ..., mean_shift: _Optional[float] = ..., reference_mean: _Optional[float] = ..., reference_std: _Optional[float] = ..., model_evaluations: _Optional[int] = ...) -> None: ...

class ConvergencePoint(_message.Message):
    __slots__ = ("quantity", "n", "mean", "std", "std_error_mean")
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    N_FIELD_NUMBER: _ClassVar[int]
    MEAN_FIELD_NUMBER: _ClassVar[int]
    STD_FIELD_NUMBER: _ClassVar[int]
    STD_ERROR_MEAN_FIELD_NUMBER: _ClassVar[int]
    quantity: _types_pb2.Quantity
    n: int
    mean: float
    std: float
    std_error_mean: float
    def __init__(self, quantity: _Optional[_Union[_types_pb2.Quantity, str]] = ..., n: _Optional[int] = ..., mean: _Optional[float] = ..., std: _Optional[float] = ..., std_error_mean: _Optional[float] = ...) -> None: ...

class GetTrajectoryBundleRequest(_message.Message):
    __slots__ = ("name", "sample_indices", "time_step_s")
    NAME_FIELD_NUMBER: _ClassVar[int]
    SAMPLE_INDICES_FIELD_NUMBER: _ClassVar[int]
    TIME_STEP_S_FIELD_NUMBER: _ClassVar[int]
    name: str
    sample_indices: _containers.RepeatedScalarFieldContainer[int]
    time_step_s: float
    def __init__(self, name: _Optional[str] = ..., sample_indices: _Optional[_Iterable[int]] = ..., time_step_s: _Optional[float] = ...) -> None: ...

class TrajectoryBundle(_message.Message):
    __slots__ = ("run", "trajectories")
    RUN_FIELD_NUMBER: _ClassVar[int]
    TRAJECTORIES_FIELD_NUMBER: _ClassVar[int]
    run: str
    trajectories: _containers.RepeatedCompositeFieldContainer[Trajectory]
    def __init__(self, run: _Optional[str] = ..., trajectories: _Optional[_Iterable[_Union[Trajectory, _Mapping]]] = ...) -> None: ...

class Trajectory(_message.Message):
    __slots__ = ("sample_index", "points_f64le", "point_count", "failed")
    SAMPLE_INDEX_FIELD_NUMBER: _ClassVar[int]
    POINTS_F64LE_FIELD_NUMBER: _ClassVar[int]
    POINT_COUNT_FIELD_NUMBER: _ClassVar[int]
    FAILED_FIELD_NUMBER: _ClassVar[int]
    sample_index: int
    points_f64le: bytes
    point_count: int
    failed: bool
    def __init__(self, sample_index: _Optional[int] = ..., points_f64le: _Optional[bytes] = ..., point_count: _Optional[int] = ..., failed: _Optional[bool] = ...) -> None: ...

class ExportReportRequest(_message.Message):
    __slots__ = ("name", "format", "output_dir", "file_name", "overwrite")
    NAME_FIELD_NUMBER: _ClassVar[int]
    FORMAT_FIELD_NUMBER: _ClassVar[int]
    OUTPUT_DIR_FIELD_NUMBER: _ClassVar[int]
    FILE_NAME_FIELD_NUMBER: _ClassVar[int]
    OVERWRITE_FIELD_NUMBER: _ClassVar[int]
    name: str
    format: ReportFormat
    output_dir: str
    file_name: str
    overwrite: bool
    def __init__(self, name: _Optional[str] = ..., format: _Optional[_Union[ReportFormat, str]] = ..., output_dir: _Optional[str] = ..., file_name: _Optional[str] = ..., overwrite: _Optional[bool] = ...) -> None: ...

class ExportReportResponse(_message.Message):
    __slots__ = ("path", "sha256", "size_bytes")
    PATH_FIELD_NUMBER: _ClassVar[int]
    SHA256_FIELD_NUMBER: _ClassVar[int]
    SIZE_BYTES_FIELD_NUMBER: _ClassVar[int]
    path: str
    sha256: str
    size_bytes: int
    def __init__(self, path: _Optional[str] = ..., sha256: _Optional[str] = ..., size_bytes: _Optional[int] = ...) -> None: ...
