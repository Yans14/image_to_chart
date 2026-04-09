import json
import zipfile
from pathlib import Path

from PIL import Image

from image_to_chart.converter import HybridConverter
from image_to_chart.layout import ChartCandidate, PageLayout
from image_to_chart.schema import (
    ChartSpec,
    ConversionWarning,
    NormalizedBox,
    PresentationSpec,
    SeriesSpec,
    TextElement,
)
from image_to_chart.vision import ChartVisionResult, SharedVisionResult


class StubLayoutDetector:
    def detect(self, image_path: str | Path) -> PageLayout:
        return PageLayout(
            width_px=1200,
            height_px=800,
            background_color="#FFFFFF",
            chart_candidates=[
                ChartCandidate(
                    chart_id="chart-1",
                    box=NormalizedBox(x=0.08, y=0.22, width=0.34, height=0.48),
                    detected_type="column",
                    confidence=0.9,
                ),
                ChartCandidate(
                    chart_id="chart-2",
                    box=NormalizedBox(x=0.52, y=0.22, width=0.34, height=0.48),
                    detected_type="line",
                    confidence=0.8,
                ),
                ChartCandidate(
                    chart_id="chart-3",
                    box=NormalizedBox(x=0.2, y=0.74, width=0.5, height=0.18),
                    detected_type="unsupported",
                    confidence=0.35,
                ),
            ],
        )


class StubVisionBackend:
    def extract_shared_elements(self, image_path: str | Path, layout: PageLayout) -> SharedVisionResult:
        return SharedVisionResult(
            text_elements=[
                TextElement(
                    text="Quarterly performance dashboard",
                    box=NormalizedBox(x=0.06, y=0.04, width=0.6, height=0.08),
                    font_size_pt=24,
                    bold=True,
                )
            ]
        )

    def extract_chart_region(
        self,
        image_path: str | Path,
        layout: PageLayout,
        candidate: ChartCandidate,
    ) -> ChartVisionResult:
        if candidate.chart_id == "chart-1":
            return ChartVisionResult(
                chart=ChartSpec(
                    chart_type="column",
                    box=NormalizedBox(x=0.05, y=0.1, width=0.82, height=0.78),
                    title="Revenue",
                    categories=["Q1", "Q2", "Q3", "Q4"],
                    series=[SeriesSpec(name="2025", values=[10, 14, 18, 21], color="#0B5FFF")],
                ),
                confidence=0.92,
            )
        if candidate.chart_id == "chart-2":
            return ChartVisionResult(
                chart=ChartSpec(
                    chart_type="line",
                    box=NormalizedBox(x=0.06, y=0.12, width=0.8, height=0.72),
                    title="Margin",
                    categories=["Q1", "Q2", "Q3", "Q4"],
                    series=[SeriesSpec(name="2025", values=[20, 21, 19, 22], color="#D9480F")],
                ),
                confidence=0.4,
                warnings=[ConversionWarning(code="estimated_points", message="Values were inferred from geometry")],
            )
        raise AssertionError("Unsupported candidates should not be sent to the vision backend")


def test_hybrid_converter_emits_bundle_and_fallbacks(tmp_path: Path) -> None:
    image_path = tmp_path / "input.png"
    Image.new("RGB", (1200, 800), "white").save(image_path)

    converter = HybridConverter(
        vision_backend=StubVisionBackend(),
        layout_detector=StubLayoutDetector(),
    )
    bundle = converter.convert(
        image_path,
        output_bundle_path=tmp_path / "result.zip",
        working_dir=tmp_path / "job",
    )

    assert bundle.bundle_path.exists()
    assert bundle.pptx_path.exists()
    assert bundle.spec_path.exists()
    assert bundle.warnings_path.exists()
    assert bundle.metrics.supported_charts == 2
    assert bundle.metrics.unsupported_charts == 1

    spec = PresentationSpec.model_validate(json.loads(bundle.spec_path.read_text()))
    assert len(spec.slides) == 3
    assert spec.slides[0].chart_elements
    assert spec.slides[1].chart_elements
    assert any("Review recommended" in text.text for text in spec.slides[1].text_elements)
    assert spec.slides[2].image_elements
    assert spec.slides[2].unsupported_reason is not None

    with zipfile.ZipFile(bundle.bundle_path) as archive:
        names = set(archive.namelist())
    assert {"presentation.pptx", "spec.json", "warnings.json", "metrics.json"} <= names
    assert any(name.startswith("assets/chart-3") for name in names)
