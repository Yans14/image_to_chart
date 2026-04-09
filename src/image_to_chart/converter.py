from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .layout import ChartCandidate, LayoutDetector, PageLayout
from .ppt_builder import PowerPointBuilder
from .schema import (
    ChartSpec,
    ConversionMetrics,
    ConversionWarning,
    ImageElement,
    LineElement,
    NormalizedBox,
    NormalizedPoint,
    PresentationSpec,
    RectangleElement,
    SlideSpec,
    TextElement,
    save_presentation_spec,
)
from .vision import ChartVisionResult, SharedVisionResult, VisionBackend

SUPPORTED_CHART_TYPES = {"column", "bar", "line", "pie", "doughnut"}


@dataclass(slots=True)
class ConversionBundle:
    bundle_path: Path
    working_dir: Path
    pptx_path: Path
    spec_path: Path
    warnings_path: Path
    metrics_path: Path
    presentation_spec: PresentationSpec
    metrics: ConversionMetrics
    warnings: list[ConversionWarning] = field(default_factory=list)


class HybridConverter:
    def __init__(
        self,
        vision_backend: VisionBackend,
        layout_detector: LayoutDetector | None = None,
        ppt_builder: PowerPointBuilder | None = None,
        warning_threshold: float = 0.75,
    ) -> None:
        self.vision_backend = vision_backend
        self.layout_detector = layout_detector or LayoutDetector()
        self.ppt_builder = ppt_builder or PowerPointBuilder()
        self.warning_threshold = warning_threshold

    def convert(
        self,
        image_path: str | Path,
        output_bundle_path: str | Path | None = None,
        working_dir: str | Path | None = None,
    ) -> ConversionBundle:
        started = time.time()
        image_file = Path(image_path).expanduser().resolve()
        if not image_file.is_file():
            raise FileNotFoundError(f"Image not found: {image_file}")

        job_dir = (
            Path(working_dir).expanduser().resolve()
            if working_dir is not None
            else Path(tempfile.mkdtemp(prefix="image_to_chart_")).resolve()
        )
        job_dir.mkdir(parents=True, exist_ok=True)
        assets_dir = job_dir / "assets"
        assets_dir.mkdir(exist_ok=True)

        layout = self.layout_detector.detect(image_file)
        shared_content, global_warnings = self._extract_shared_content(image_file, layout)

        slides: list[SlideSpec] = []
        warnings: list[ConversionWarning] = list(global_warnings)
        supported_count = 0
        unsupported_count = 0

        for candidate in layout.chart_candidates:
            slide, slide_warnings, supported = self._convert_candidate(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=candidate,
            )
            slides.append(slide)
            warnings.extend(slide_warnings)
            if supported:
                supported_count += 1
            else:
                unsupported_count += 1

        if not slides:
            fallback_candidate = ChartCandidate(
                chart_id="chart-1",
                box=NormalizedBox(x=0.06, y=0.2, width=0.88, height=0.68),
                detected_type="unsupported",
                confidence=0.2,
            )
            slide, slide_warnings, _ = self._convert_candidate(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=fallback_candidate,
            )
            slides.append(slide)
            warnings.extend(slide_warnings)
            unsupported_count += 1

        metrics = ConversionMetrics(
            chart_candidates_detected=len(layout.chart_candidates),
            slides_generated=len(slides),
            supported_charts=supported_count,
            unsupported_charts=unsupported_count,
            elapsed_ms=int((time.time() - started) * 1000),
        )

        presentation_spec = PresentationSpec(
            width_px=layout.width_px,
            height_px=layout.height_px,
            background_color=layout.background_color,
            slides=slides,
            source_image=str(image_file),
            warnings=warnings,
            metrics=metrics,
        )

        spec_path = job_dir / "spec.json"
        warnings_path = job_dir / "warnings.json"
        metrics_path = job_dir / "metrics.json"
        pptx_path = job_dir / "presentation.pptx"

        save_presentation_spec(presentation_spec, spec_path)
        warnings_path.write_text(json.dumps([warning.model_dump(exclude_none=True) for warning in warnings], indent=2))
        metrics_path.write_text(metrics.model_dump_json(indent=2))
        self.ppt_builder.save_presentation(presentation_spec, pptx_path, asset_root=job_dir)

        bundle_path = (
            Path(output_bundle_path).expanduser().resolve()
            if output_bundle_path is not None
            else (job_dir / f"{image_file.stem}_bundle.zip").resolve()
        )
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        self._zip_bundle(job_dir, bundle_path)

        return ConversionBundle(
            bundle_path=bundle_path,
            working_dir=job_dir,
            pptx_path=pptx_path,
            spec_path=spec_path,
            warnings_path=warnings_path,
            metrics_path=metrics_path,
            presentation_spec=presentation_spec,
            metrics=metrics,
            warnings=warnings,
        )

    def _extract_shared_content(
        self,
        image_file: Path,
        layout: PageLayout,
    ) -> tuple[SharedVisionResult, list[ConversionWarning]]:
        try:
            shared = self.vision_backend.extract_shared_elements(image_file, layout)
            normalized_text = [item.model_copy(update={"shared_element": True}) for item in shared.text_elements]
            normalized_rectangles = [item.model_copy(update={"shared_element": True}) for item in shared.rectangle_elements]
            normalized_lines = [item.model_copy(update={"shared_element": True}) for item in shared.line_elements]
            return (
                SharedVisionResult(
                    text_elements=normalized_text,
                    rectangle_elements=normalized_rectangles,
                    line_elements=normalized_lines,
                    warnings=shared.warnings,
                ),
                list(shared.warnings),
            )
        except Exception as exc:  # pragma: no cover - exercised through integration use
            warning = ConversionWarning(
                code="shared_extraction_failed",
                message=f"Shared element extraction failed: {exc}",
                severity="warning",
            )
            return SharedVisionResult(), [warning]

    def _convert_candidate(
        self,
        image_file: Path,
        assets_dir: Path,
        layout: PageLayout,
        shared_content: SharedVisionResult,
        candidate: ChartCandidate,
    ) -> tuple[SlideSpec, list[ConversionWarning], bool]:
        if candidate.detected_type == "unsupported":
            return self._build_unsupported_slide(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=candidate,
                reason="Chart type not supported by the heuristic detector",
            )

        try:
            region_result = self.vision_backend.extract_chart_region(image_file, layout, candidate)
        except Exception as exc:
            return self._build_unsupported_slide(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=candidate,
                reason=f"Vision extraction failed: {exc}",
            )

        return self._build_supported_or_fallback_slide(
            image_file=image_file,
            assets_dir=assets_dir,
            layout=layout,
            shared_content=shared_content,
            candidate=candidate,
            region_result=region_result,
        )

    def _build_supported_or_fallback_slide(
        self,
        image_file: Path,
        assets_dir: Path,
        layout: PageLayout,
        shared_content: SharedVisionResult,
        candidate: ChartCandidate,
        region_result: ChartVisionResult,
    ) -> tuple[SlideSpec, list[ConversionWarning], bool]:
        slide_warnings = list(shared_content.warnings) + list(region_result.warnings)
        chart = region_result.chart

        if chart is None:
            reason = region_result.unsupported_reason or "The vision backend did not return a supported chart"
            return self._build_unsupported_slide(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=candidate,
                reason=reason,
                warnings=slide_warnings,
            )

        if chart.chart_type not in SUPPORTED_CHART_TYPES:
            return self._build_unsupported_slide(
                image_file=image_file,
                assets_dir=assets_dir,
                layout=layout,
                shared_content=shared_content,
                candidate=candidate,
                reason=f"Unsupported chart type returned by vision backend: {chart.chart_type}",
                warnings=slide_warnings,
            )

        if candidate.detected_type != chart.chart_type:
            slide_warnings.append(
                ConversionWarning(
                    code="chart_type_mismatch",
                    message=(
                        f"Heuristic detector suggested {candidate.detected_type}, "
                        f"but the vision backend returned {chart.chart_type}."
                    ),
                    severity="warning",
                    chart_id=candidate.chart_id,
                    source_region=candidate.box,
                )
            )

        chart = self._rebase_chart(chart, candidate.box).model_copy(
            update={
                "chart_id": candidate.chart_id,
                "source_region": candidate.box,
                "confidence": self._combined_confidence(candidate.confidence, region_result.confidence),
                "warnings": slide_warnings,
            }
        )

        local_text = [self._rebase_text(item, candidate.box) for item in region_result.text_elements]
        local_rectangles = [self._rebase_rectangle(item, candidate.box) for item in region_result.rectangle_elements]
        local_lines = [self._rebase_line(item, candidate.box) for item in region_result.line_elements]

        confidence = chart.confidence
        if confidence < self.warning_threshold:
            slide_warnings.append(
                ConversionWarning(
                    code="low_confidence_chart",
                    message=f"Chart {candidate.chart_id} was reconstructed with low confidence ({confidence:.2f}).",
                    severity="warning",
                    chart_id=candidate.chart_id,
                    source_region=candidate.box,
                )
            )

        footer = self._review_footer(
            candidate.chart_id,
            f"Review recommended: confidence {confidence:.2f}" if confidence < self.warning_threshold else None,
        )

        slide = SlideSpec(
            slide_id=f"slide-{candidate.chart_id}",
            chart_id=candidate.chart_id,
            width_px=layout.width_px,
            height_px=layout.height_px,
            background_color=layout.background_color,
            text_elements=[*shared_content.text_elements, *local_text, *footer],
            rectangle_elements=[
                *shared_content.rectangle_elements,
                *self._panel_rectangles_for_candidate(candidate),
                *local_rectangles,
            ],
            line_elements=[*shared_content.line_elements, *local_lines],
            image_elements=[],
            chart_elements=[chart],
            warnings=slide_warnings,
            confidence=confidence,
            source_region=candidate.box,
            source_image=str(image_file),
        )
        return slide, slide_warnings, True

    def _build_unsupported_slide(
        self,
        image_file: Path,
        assets_dir: Path,
        layout: PageLayout,
        shared_content: SharedVisionResult,
        candidate: ChartCandidate,
        reason: str,
        warnings: list[ConversionWarning] | None = None,
    ) -> tuple[SlideSpec, list[ConversionWarning], bool]:
        slide_warnings = list(warnings or [])
        warning = ConversionWarning(
            code="unsupported_chart",
            message=reason,
            severity="warning",
            chart_id=candidate.chart_id,
            source_region=candidate.box,
        )
        slide_warnings.append(warning)
        relative_asset_path = self._save_crop(image_file, assets_dir, candidate)

        footer = self._review_footer(candidate.chart_id, f"Unsupported chart fallback inserted: {reason}")

        slide = SlideSpec(
            slide_id=f"slide-{candidate.chart_id}",
            chart_id=candidate.chart_id,
            width_px=layout.width_px,
            height_px=layout.height_px,
            background_color=layout.background_color,
            text_elements=[*shared_content.text_elements, *footer],
            rectangle_elements=[*shared_content.rectangle_elements, *self._panel_rectangles_for_candidate(candidate)],
            line_elements=[*shared_content.line_elements],
            image_elements=[
                ImageElement(
                    box=candidate.box,
                    image_path=relative_asset_path,
                    source_region=candidate.box,
                )
            ],
            chart_elements=[],
            warnings=slide_warnings,
            confidence=candidate.confidence,
            unsupported_reason=reason,
            source_region=candidate.box,
            source_image=str(image_file),
        )
        return slide, slide_warnings, False

    def _save_crop(self, image_file: Path, assets_dir: Path, candidate: ChartCandidate) -> str:
        destination = assets_dir / f"{candidate.chart_id}.png"
        with Image.open(image_file) as image:
            width, height = image.size
            left = int(candidate.box.x * width)
            top = int(candidate.box.y * height)
            right = int((candidate.box.x + candidate.box.width) * width)
            bottom = int((candidate.box.y + candidate.box.height) * height)
            crop = image.crop((left, top, right, bottom))
            crop.save(destination)
        return str(Path("assets") / destination.name)

    def _review_footer(self, chart_id: str, message: str | None) -> list[TextElement]:
        if not message:
            return []
        return [
            TextElement(
                text=f"{chart_id}: {message}",
                box=NormalizedBox(x=0.03, y=0.94, width=0.94, height=0.04),
                font_size_pt=10,
                color="#7A4F01",
                fill_color="#FFF3CD",
                line_color="#F0AD4E",
                alignment="left",
                z_index=100,
            )
        ]

    def _panel_rectangles_for_candidate(self, candidate: ChartCandidate) -> list[RectangleElement]:
        if candidate.panel_box is None:
            return []
        return [
            RectangleElement(
                box=candidate.panel_box,
                line_color="#D9D9D9",
                line_width_pt=1.0,
                source_region=candidate.panel_box,
            )
        ]

    def _combined_confidence(self, heuristic_confidence: float, vision_confidence: float) -> float:
        return round((heuristic_confidence * 0.4) + (vision_confidence * 0.6), 3)

    def _rebase_chart(self, chart: ChartSpec, region: NormalizedBox) -> ChartSpec:
        rebased = chart.model_copy(deep=True)
        rebased.box = self._rebase_box(chart.box, region)
        return rebased

    def _rebase_text(self, item: TextElement, region: NormalizedBox) -> TextElement:
        rebased = item.model_copy(deep=True)
        rebased.box = self._rebase_box(item.box, region)
        rebased.source_region = region
        return rebased

    def _rebase_rectangle(self, item: RectangleElement, region: NormalizedBox) -> RectangleElement:
        rebased = item.model_copy(deep=True)
        rebased.box = self._rebase_box(item.box, region)
        rebased.source_region = region
        return rebased

    def _rebase_line(self, item: LineElement, region: NormalizedBox) -> LineElement:
        rebased = item.model_copy(deep=True)
        rebased.start = self._rebase_point(item.start, region)
        rebased.end = self._rebase_point(item.end, region)
        rebased.source_region = region
        return rebased

    def _rebase_box(self, box: NormalizedBox, region: NormalizedBox) -> NormalizedBox:
        return NormalizedBox(
            x=region.x + box.x * region.width,
            y=region.y + box.y * region.height,
            width=box.width * region.width,
            height=box.height * region.height,
        )

    def _rebase_point(self, point: NormalizedPoint, region: NormalizedBox) -> NormalizedPoint:
        return NormalizedPoint(
            x=region.x + point.x * region.width,
            y=region.y + point.y * region.height,
        )

    def _zip_bundle(self, job_dir: Path, bundle_path: Path) -> None:
        with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(job_dir.rglob("*")):
                if item == bundle_path or item.is_dir():
                    continue
                archive.write(item, item.relative_to(job_dir))

    def cleanup(self, bundle: ConversionBundle) -> None:
        shutil.rmtree(bundle.working_dir, ignore_errors=True)
