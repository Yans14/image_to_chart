from pathlib import Path

from PIL import Image
from pptx import Presentation

from image_to_chart.ppt_builder import PowerPointBuilder
from image_to_chart.schema import (
    ChartSpec,
    ImageElement,
    NormalizedBox,
    PresentationSpec,
    SeriesSpec,
    SlideSpec,
    TextElement,
)


def test_builder_creates_multi_slide_editable_powerpoint(tmp_path: Path) -> None:
    fallback_asset = tmp_path / "assets" / "chart-2.png"
    fallback_asset.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 120), "white").save(fallback_asset)

    presentation_spec = PresentationSpec(
        width_px=1600,
        height_px=900,
        slides=[
            SlideSpec(
                slide_id="slide-chart-1",
                chart_id="chart-1",
                width_px=1600,
                height_px=900,
                text_elements=[
                    TextElement(
                        text="Quarterly Revenue",
                        box=NormalizedBox(x=0.08, y=0.08, width=0.3, height=0.08),
                        font_size_pt=22,
                        bold=True,
                        color="#1F1F1F",
                    )
                ],
                chart_elements=[
                    ChartSpec(
                        chart_type="column",
                        box=NormalizedBox(x=0.08, y=0.2, width=0.74, height=0.58),
                        title="Revenue by Quarter",
                        categories=["Q1", "Q2", "Q3", "Q4"],
                        series=[
                            SeriesSpec(
                                name="2025",
                                values=[12, 18, 20, 26],
                                color="#0B5FFF",
                            )
                        ],
                    )
                ],
            ),
            SlideSpec(
                slide_id="slide-chart-2",
                chart_id="chart-2",
                width_px=1600,
                height_px=900,
                image_elements=[
                    ImageElement(
                        box=NormalizedBox(x=0.12, y=0.22, width=0.64, height=0.42),
                        image_path="assets/chart-2.png",
                    )
                ],
                text_elements=[
                    TextElement(
                        text="chart-2: Unsupported chart fallback inserted",
                        box=NormalizedBox(x=0.03, y=0.94, width=0.9, height=0.04),
                        font_size_pt=10,
                        fill_color="#FFF3CD",
                        line_color="#F0AD4E",
                        color="#7A4F01",
                    )
                ],
            ),
        ],
    )

    builder = PowerPointBuilder()
    output = builder.save_presentation(presentation_spec, tmp_path / "editable-chart.pptx", asset_root=tmp_path)

    presentation = Presentation(output)

    assert output.exists()
    assert len(presentation.slides) == 2
    assert any(shape.has_chart for shape in presentation.slides[0].shapes if hasattr(shape, "has_chart"))
    assert len(presentation.slides[1].shapes) >= 2
