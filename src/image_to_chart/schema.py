from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

HorizontalAlign = Literal["left", "center", "right", "justify"]
ChartType = Literal["column", "bar", "line", "area", "pie", "doughnut", "scatter"]
LegendPosition = Literal["top", "bottom", "left", "right", "none"]
DataLabelPosition = Literal[
    "above",
    "below",
    "center",
    "inside_base",
    "inside_end",
    "left",
    "outside_end",
    "right",
]
RectangleKind = Literal["rectangle", "rounded_rectangle", "ellipse"]
WarningSeverity = Literal["info", "warning", "error"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_hex_color(value: str | None) -> str | None:
    if value is None:
        return None
    if not HEX_COLOR_RE.match(value):
        raise ValueError(f"Invalid hex color: {value}")
    return value.upper()


class NormalizedPoint(StrictModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class NormalizedBox(StrictModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(gt=0.0, le=1.0)
    height: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_extent(self) -> "NormalizedBox":
        if self.x + self.width > 1.000001:
            raise ValueError("Box width exceeds slide bounds")
        if self.y + self.height > 1.000001:
            raise ValueError("Box height exceeds slide bounds")
        return self


class ConversionWarning(StrictModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    severity: WarningSeverity = "warning"
    chart_id: str | None = None
    source_region: NormalizedBox | None = None


class BaseElement(StrictModel):
    z_index: int = 0
    shared_element: bool = False
    source_region: NormalizedBox | None = None


class TextElement(BaseElement):
    kind: Literal["text"] = "text"
    text: str = Field(min_length=1)
    box: NormalizedBox
    font_size_pt: float = Field(default=14.0, gt=0.0)
    font_family: str | None = None
    bold: bool = False
    italic: bool = False
    color: str = "#000000"
    fill_color: str | None = None
    line_color: str | None = None
    alignment: HorizontalAlign = "left"
    rotation_deg: float = 0.0

    _normalize_color = field_validator("color", "fill_color", "line_color")(_validate_hex_color)


class RectangleElement(BaseElement):
    kind: Literal["rectangle"] = "rectangle"
    box: NormalizedBox
    shape: RectangleKind = "rectangle"
    fill_color: str | None = None
    line_color: str | None = "#000000"
    line_width_pt: float = Field(default=1.0, ge=0.0)
    rotation_deg: float = 0.0

    _normalize_color = field_validator("fill_color", "line_color")(_validate_hex_color)


class LineElement(BaseElement):
    kind: Literal["line"] = "line"
    start: NormalizedPoint
    end: NormalizedPoint
    color: str = "#000000"
    width_pt: float = Field(default=1.0, gt=0.0)

    _normalize_color = field_validator("color")(_validate_hex_color)


class ImageElement(BaseElement):
    kind: Literal["image"] = "image"
    box: NormalizedBox
    image_path: str = Field(min_length=1)
    preserve_aspect_ratio: bool = False
    line_color: str | None = None
    line_width_pt: float = Field(default=0.0, ge=0.0)

    _normalize_color = field_validator("line_color")(_validate_hex_color)


class AxisSpec(StrictModel):
    title: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    number_format: str | None = None
    show_major_gridlines: bool = True
    show_minor_gridlines: bool = False

    @model_validator(mode="after")
    def validate_bounds(self) -> "AxisSpec":
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value >= self.max_value
        ):
            raise ValueError("Axis min_value must be lower than max_value")
        return self


class SeriesSpec(StrictModel):
    name: str = Field(min_length=1)
    values: list[float] = Field(min_length=1)
    categories: list[str] = Field(default_factory=list)
    x_values: list[float] = Field(default_factory=list)
    color: str | None = None
    line_width_pt: float = Field(default=2.0, gt=0.0)

    _normalize_color = field_validator("color")(_validate_hex_color)

    @model_validator(mode="after")
    def validate_lengths(self) -> "SeriesSpec":
        if self.categories and len(self.categories) != len(self.values):
            raise ValueError("Series categories length must match values length")
        if self.x_values and len(self.x_values) != len(self.values):
            raise ValueError("Series x_values length must match values length")
        return self


class ChartSpec(BaseElement):
    kind: Literal["chart"] = "chart"
    chart_id: str | None = None
    chart_type: ChartType
    box: NormalizedBox
    title: str | None = None
    categories: list[str] = Field(default_factory=list)
    series: list[SeriesSpec] = Field(min_length=1)
    x_axis: AxisSpec | None = None
    y_axis: AxisSpec | None = None
    legend_position: LegendPosition = "right"
    show_data_labels: bool = False
    data_label_position: DataLabelPosition = "outside_end"
    stacked: bool = False
    percent_stacked: bool = False
    show_legend: bool = True
    notes: str | None = None
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    warnings: list[ConversionWarning] = Field(default_factory=list)
    unsupported_reason: str | None = None

    @model_validator(mode="after")
    def normalize_chart(self) -> "ChartSpec":
        if self.percent_stacked:
            self.stacked = True

        if self.chart_type in {"pie", "doughnut"}:
            if len(self.series) != 1:
                raise ValueError("Pie and doughnut charts only support one series")
            if not self.categories:
                if self.series[0].categories:
                    self.categories = self.series[0].categories
                else:
                    self.categories = [f"Slice {index + 1}" for index in range(len(self.series[0].values))]
        elif self.chart_type == "scatter":
            for series in self.series:
                if not series.x_values:
                    raise ValueError("Scatter series require x_values")
        else:
            if not self.categories:
                first_series_categories = self.series[0].categories
                if first_series_categories:
                    self.categories = first_series_categories
                else:
                    self.categories = [f"Category {index + 1}" for index in range(len(self.series[0].values))]

            expected_length = len(self.categories)
            for series in self.series:
                if len(series.values) != expected_length:
                    raise ValueError("Each series length must match chart categories length")

        return self


class SlideSpec(StrictModel):
    slide_id: str | None = None
    chart_id: str | None = None
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    background_color: str = "#FFFFFF"
    text_elements: list[TextElement] = Field(default_factory=list)
    rectangle_elements: list[RectangleElement] = Field(default_factory=list)
    line_elements: list[LineElement] = Field(default_factory=list)
    image_elements: list[ImageElement] = Field(default_factory=list)
    chart_elements: list[ChartSpec] = Field(default_factory=list)
    warnings: list[ConversionWarning] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    unsupported_reason: str | None = None
    source_region: NormalizedBox | None = None
    source_image: str | None = None
    notes: str | None = None

    _normalize_color = field_validator("background_color")(_validate_hex_color)

    @property
    def aspect_ratio(self) -> float:
        return self.width_px / self.height_px

    def to_pretty_json(self) -> str:
        return self.model_dump_json(indent=2, exclude_none=True)


class ConversionMetrics(StrictModel):
    chart_candidates_detected: int = 0
    slides_generated: int = 0
    supported_charts: int = 0
    unsupported_charts: int = 0
    elapsed_ms: int = 0


class PresentationSpec(StrictModel):
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    background_color: str = "#FFFFFF"
    slides: list[SlideSpec] = Field(min_length=1)
    source_image: str | None = None
    warnings: list[ConversionWarning] = Field(default_factory=list)
    metrics: ConversionMetrics | None = None
    notes: str | None = None

    _normalize_color = field_validator("background_color")(_validate_hex_color)

    @classmethod
    def from_slide(cls, slide: SlideSpec) -> "PresentationSpec":
        return cls(
            width_px=slide.width_px,
            height_px=slide.height_px,
            background_color=slide.background_color,
            slides=[slide],
            source_image=slide.source_image,
            warnings=slide.warnings,
        )

    def to_pretty_json(self) -> str:
        return self.model_dump_json(indent=2, exclude_none=True)


def _load_json(path: str | Path) -> dict:
    source = Path(path)
    return json.loads(source.read_text())


def load_presentation_spec(path: str | Path) -> PresentationSpec:
    payload = _load_json(path)
    if "slides" in payload:
        return PresentationSpec.model_validate(payload)

    slide = SlideSpec.model_validate(payload)
    return PresentationSpec.from_slide(slide)


def save_presentation_spec(spec: PresentationSpec, path: str | Path) -> None:
    destination = Path(path)
    destination.write_text(spec.to_pretty_json())


def load_slide_spec(path: str | Path) -> SlideSpec:
    payload = _load_json(path)
    if "slides" in payload:
        presentation = PresentationSpec.model_validate(payload)
        if len(presentation.slides) != 1:
            raise ValueError("Expected a single-slide spec")
        return presentation.slides[0]
    return SlideSpec.model_validate(payload)


def save_slide_spec(spec: SlideSpec, path: str | Path) -> None:
    destination = Path(path)
    destination.write_text(spec.to_pretty_json())
