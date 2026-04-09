from pathlib import Path

from PIL import Image, ImageDraw

from image_to_chart.layout import LayoutDetector


def test_layout_detector_finds_multiple_chart_candidates(tmp_path: Path) -> None:
    image_path = tmp_path / "layout.png"
    image = Image.new("RGB", (1200, 800), "white")
    draw = ImageDraw.Draw(image)

    draw.rectangle((80, 40, 500, 90), fill="black")

    draw.rectangle((90, 170, 520, 570), outline="black", width=4)
    draw.rectangle((150, 430, 210, 550), fill="black")
    draw.rectangle((250, 360, 310, 550), fill="black")
    draw.rectangle((350, 300, 410, 550), fill="black")
    draw.rectangle((450, 240, 510, 550), fill="black")

    draw.rectangle((660, 170, 1110, 570), outline="black", width=4)
    draw.ellipse((760, 250, 1010, 500), outline="black", width=12)
    draw.line((885, 375, 1010, 375), fill="black", width=10)

    image.save(image_path)

    layout = LayoutDetector().detect(image_path)

    assert len(layout.chart_candidates) >= 2
    detected_types = {candidate.detected_type for candidate in layout.chart_candidates}
    assert "column" in detected_types
    assert detected_types & {"pie", "doughnut"}
    assert layout.shared_regions
