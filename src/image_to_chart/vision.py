from __future__ import annotations

from pathlib import Path
from typing import Protocol

from pydantic import Field

from .layout import ChartCandidate, PageLayout
from .schema import ChartSpec, ConversionWarning, LineElement, RectangleElement, StrictModel, TextElement


class SharedVisionResult(StrictModel):
    text_elements: list[TextElement] = Field(default_factory=list)
    rectangle_elements: list[RectangleElement] = Field(default_factory=list)
    line_elements: list[LineElement] = Field(default_factory=list)
    warnings: list[ConversionWarning] = Field(default_factory=list)


class ChartVisionResult(StrictModel):
    chart: ChartSpec | None = None
    text_elements: list[TextElement] = Field(default_factory=list)
    rectangle_elements: list[RectangleElement] = Field(default_factory=list)
    line_elements: list[LineElement] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    warnings: list[ConversionWarning] = Field(default_factory=list)
    unsupported_reason: str | None = None


class VisionBackend(Protocol):
    def extract_shared_elements(
        self,
        image_path: str | Path,
        layout: PageLayout,
    ) -> SharedVisionResult:
        ...

    def extract_chart_region(
        self,
        image_path: str | Path,
        layout: PageLayout,
        candidate: ChartCandidate,
    ) -> ChartVisionResult:
        ...
