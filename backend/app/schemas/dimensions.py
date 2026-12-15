"""Request and stored-result contracts for anatomical dimensions."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Status = Literal["measured", "estimated", "low_confidence", "unavailable"]
LabelVariant = Literal["clean", "raw"]
Point = tuple[float, float, float]


class UnitEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["unconfirmed", "declared", "verified"] = "unconfirmed"
    millimetres_per_native_unit: float | None = Field(None, gt=0, allow_inf_nan=False, strict=True)
    source: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def check_evidence(self):
        if self.status == "unconfirmed" and self.millimetres_per_native_unit is not None:
            raise ValueError("Unconfirmed units cannot specify a physical scale.")
        if self.status != "unconfirmed" and (self.millimetres_per_native_unit is None or self.source is None):
            raise ValueError("Declared and verified units require a positive scale and an evidence source.")
        return self


class AnalysisOptions(BaseModel):
    model_config = ConfigDict(extra="allow")

    labels: LabelVariant = "clean"
    unit_evidence: UnitEvidence = Field(default_factory=UnitEvidence)


class DimensionInputs(BaseModel):
    case_id: str
    scan_id: str
    target_fdi: int
    segmentation_run_id: str
    label_variant: LabelVariant
    algorithm_version: str
    units: UnitEvidence


class Axis(BaseModel):
    name: Literal["mesiodistal", "buccolingual", "occlusogingival"]
    direction: Point | None
    orientation: str | None


class Endpoints(BaseModel):
    start: Point
    end: Point


class Metric(BaseModel):
    metric: str
    value: Point | float | int | None
    unit: str
    axis: Axis | None
    endpoints: Endpoints | None
    surface_support: dict[str, Point] | None = None
    native_point: Point | None = None
    quality_status: Status
    warning_codes: list[str]
    warning_reason: str | None
    target_fdi: int
    scan_id: str
    segmentation_run_id: str
    label_variant: LabelVariant
    algorithm_version: str


class Component(BaseModel):
    face_count: int
    surface_area: float
    unit: str
    area_fraction: float
    centroid_native: Point


class ComponentComparison(BaseModel):
    relative_difference_threshold: float
    relative_differences: dict[str, float]
    significant_metrics: list[str]


class DimensionsValues(DimensionInputs):
    jaw: Literal["upper", "lower"]
    coordinate_space: Literal["original_scan_native"]
    axis_reference: str | None
    components: list[Component]
    regions: dict[Literal["full_region", "largest_component"], dict[str, Metric]]
    component_comparison: ComponentComparison


class DimensionsResult(BaseModel):
    status: Status
    reason: str | None
    inputs: DimensionInputs
    values: DimensionsValues | None
    processing_time_ms: float


class DimensionsJob(BaseModel):
    job_id: str
    type: Literal["dimensions"]
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    scan_id: str
    model_version: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    progress: None = None


class DimensionsAnalysis(BaseModel):
    job: DimensionsJob
    result: DimensionsResult | None
