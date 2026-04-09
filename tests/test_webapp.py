import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from image_to_chart.converter import ConversionBundle
from image_to_chart.schema import ConversionMetrics, PresentationSpec, SlideSpec
from image_to_chart.webapp import create_app


class StubConverter:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path

    def convert(self, image_path: str | Path, output_bundle_path=None, working_dir=None) -> ConversionBundle:
        job_dir = Path(working_dir)
        bundle_path = job_dir / "stub_bundle.zip"
        pptx_path = job_dir / "presentation.pptx"
        spec_path = job_dir / "spec.json"
        warnings_path = job_dir / "warnings.json"
        metrics_path = job_dir / "metrics.json"

        pptx_path.write_bytes(b"pptx")
        spec_path.write_text(
            PresentationSpec(
                width_px=1000,
                height_px=600,
                slides=[SlideSpec(width_px=1000, height_px=600)],
            ).to_pretty_json()
        )
        warnings_path.write_text("[]")
        metrics_path.write_text(ConversionMetrics(slides_generated=1).model_dump_json())

        with zipfile.ZipFile(bundle_path, "w") as archive:
            archive.write(pptx_path, "presentation.pptx")
            archive.write(spec_path, "spec.json")
            archive.write(warnings_path, "warnings.json")
            archive.write(metrics_path, "metrics.json")

        return ConversionBundle(
            bundle_path=bundle_path,
            working_dir=job_dir,
            pptx_path=pptx_path,
            spec_path=spec_path,
            warnings_path=warnings_path,
            metrics_path=metrics_path,
            presentation_spec=PresentationSpec(
                width_px=1000,
                height_px=600,
                slides=[SlideSpec(width_px=1000, height_px=600)],
            ),
            metrics=ConversionMetrics(slides_generated=1),
        )


def test_webapp_serves_home_and_bundle_download(tmp_path: Path) -> None:
    app = create_app(converter=StubConverter(tmp_path))
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert "Convert image" in response.text

    upload = client.post(
        "/convert",
        files={"image": ("sample.png", b"fake-image-bytes", "image/png")},
    )
    assert upload.status_code == 200
    assert upload.headers["content-type"] == "application/zip"
    assert "stub_bundle.zip" in upload.headers["content-disposition"]
