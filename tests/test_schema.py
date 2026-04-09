import json
from pathlib import Path

import pytest

from image_to_chart.schema import (
    ChartSpec,
    ConversionWarning,
    ImageElement,
    NormalizedBox,
    PresentationSpec,
    SeriesSpec,
    SlideSpec,
    load_presentation_spec,
)


def test_chart_categories_are_inferred_from_first_series() -> None:
    chart = ChartSpec(
        chart_type="column",
        box=NormalizedBox(x=0.1, y=0.1, width=0.5, height=0.4),
        series=[
            SeriesSpec(
                name="Revenue",
                categories=["2024", "2025"],
                values=[10.0, 12.5],
            )
        ],
    )

    assert chart.categories == ["2024", "2025"]


def test_scatter_chart_requires_x_values() -> None:
    with pytest.raises(ValueError):
        ChartSpec(
            chart_type="scatter",
            box=NormalizedBox(x=0.1, y=0.1, width=0.5, height=0.4),
            series=[SeriesSpec(name="Trend", values=[1.0, 2.0])],
        )


def test_load_presentation_spec_wraps_single_slide_payload(tmp_path: Path) -> None:
    source = tmp_path / "spec.json"
    payload = SlideSpec(
        width_px=1000,
        height_px=600,
        warnings=[ConversionWarning(code="demo", message="warning")],
        image_elements=[
            ImageElement(
                box=NormalizedBox(x=0.1, y=0.2, width=0.5, height=0.4),
                image_path="assets/demo.png",
            )
        ],
    )
    source.write_text(payload.model_dump_json())

    presentation = load_presentation_spec(source)

    assert isinstance(presentation, PresentationSpec)
    assert len(presentation.slides) == 1
    assert presentation.slides[0].image_elements[0].image_path == "assets/demo.png"
