from __future__ import annotations

from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from PIL import Image
from pydantic import Field

from .schema import NormalizedBox, RectangleElement, StrictModel

SupportedCandidateType = Literal["column", "bar", "line", "pie", "doughnut", "unsupported"]


class SharedRegionHint(StrictModel):
    kind: Literal["title", "subtitle", "header"] = "header"
    box: NormalizedBox


class ChartCandidate(StrictModel):
    chart_id: str
    box: NormalizedBox
    detected_type: SupportedCandidateType = "unsupported"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    panel_box: NormalizedBox | None = None


class PageLayout(StrictModel):
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    background_color: str = "#FFFFFF"
    chart_candidates: list[ChartCandidate] = Field(default_factory=list)
    shared_regions: list[SharedRegionHint] = Field(default_factory=list)
    panel_elements: list[RectangleElement] = Field(default_factory=list)


class LayoutDetector:
    def detect(self, image_path: str | Path) -> PageLayout:
        image_file = Path(image_path)
        if not image_file.is_file():
            raise FileNotFoundError(f"Image not found: {image_file}")

        image = cv2.imread(str(image_file))
        if image is None:
            raise RuntimeError(f"Unable to load image: {image_file}")

        height, width = image.shape[:2]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        foreground_mask = self._foreground_mask(gray)
        boxes = self._candidate_boxes(foreground_mask, width, height)
        candidates = [self._candidate_from_box(index, box, image) for index, box in enumerate(boxes, start=1)]
        shared_regions = self._shared_regions(foreground_mask, candidates, width, height)
        background_color = self._background_color(image)
        panel_elements = [
            RectangleElement(
                box=candidate.panel_box or candidate.box,
                line_color="#D9D9D9",
                line_width_pt=1.0,
                fill_color=None,
                shared_element=False,
                source_region=candidate.panel_box or candidate.box,
            )
            for candidate in candidates
            if candidate.confidence >= 0.35
        ]

        return PageLayout(
            width_px=width,
            height_px=height,
            background_color=background_color,
            chart_candidates=candidates,
            shared_regions=shared_regions,
            panel_elements=panel_elements,
        )

    def _foreground_mask(self, gray: np.ndarray) -> np.ndarray:
        _, binary = cv2.threshold(gray, 245, 255, cv2.THRESH_BINARY_INV)
        kernel_width = max(5, gray.shape[1] // 80)
        kernel_height = max(5, gray.shape[0] // 80)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, kernel_height))
        closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        dilated = cv2.dilate(closed, kernel, iterations=1)
        return dilated

    def _candidate_boxes(self, mask: np.ndarray, width: int, height: int) -> list[tuple[int, int, int, int]]:
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_area = width * height * 0.025
        max_area = width * height * 0.85
        boxes: list[tuple[int, int, int, int]] = []

        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = w * h
            if area < min_area or area > max_area:
                continue
            if w < width * 0.12 or h < height * 0.12:
                continue
            boxes.append((x, y, w, h))

        if not boxes:
            fallback_y = int(height * 0.2)
            return [(int(width * 0.06), fallback_y, int(width * 0.88), int(height * 0.68))]

        merged = self._merge_boxes(boxes)
        merged.sort(key=lambda box: (box[1], box[0]))
        return merged

    def _merge_boxes(self, boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
        merged: list[tuple[int, int, int, int]] = []

        for box in sorted(boxes, key=lambda item: (item[1], item[0])):
            current = box
            did_merge = True
            while did_merge:
                did_merge = False
                next_merged: list[tuple[int, int, int, int]] = []
                for candidate in merged:
                    if self._boxes_overlap_or_close(current, candidate):
                        current = self._union_box(current, candidate)
                        did_merge = True
                    else:
                        next_merged.append(candidate)
                merged = next_merged
            merged.append(current)

        return merged

    def _boxes_overlap_or_close(
        self,
        left: tuple[int, int, int, int],
        right: tuple[int, int, int, int],
    ) -> bool:
        lx, ly, lw, lh = left
        rx, ry, rw, rh = right
        padding_x = max(lw, rw) * 0.08
        padding_y = max(lh, rh) * 0.08
        return not (
            lx + lw + padding_x < rx
            or rx + rw + padding_x < lx
            or ly + lh + padding_y < ry
            or ry + rh + padding_y < ly
        )

    def _union_box(
        self,
        left: tuple[int, int, int, int],
        right: tuple[int, int, int, int],
    ) -> tuple[int, int, int, int]:
        lx, ly, lw, lh = left
        rx, ry, rw, rh = right
        x1 = min(lx, rx)
        y1 = min(ly, ry)
        x2 = max(lx + lw, rx + rw)
        y2 = max(ly + lh, ry + rh)
        return (x1, y1, x2 - x1, y2 - y1)

    def _candidate_from_box(
        self,
        index: int,
        box: tuple[int, int, int, int],
        image: np.ndarray,
    ) -> ChartCandidate:
        x, y, w, h = box
        crop = image[y : y + h, x : x + w]
        chart_type, confidence = self._classify_crop(crop)
        normalized_box = self._normalize_box(box, image.shape[1], image.shape[0])
        return ChartCandidate(
            chart_id=f"chart-{index}",
            box=normalized_box,
            panel_box=normalized_box,
            detected_type=chart_type,
            confidence=confidence,
        )

    def _classify_crop(self, crop: np.ndarray) -> tuple[SupportedCandidateType, float]:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(gray, 240, 255, cv2.THRESH_BINARY_INV)
        contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

        rectangle_shapes = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < crop.shape[0] * crop.shape[1] * 0.003:
                continue
            perimeter = cv2.arcLength(contour, True)
            approximation = cv2.approxPolyDP(contour, 0.04 * perimeter, True)
            if len(approximation) == 4:
                x, y, w, h = cv2.boundingRect(approximation)
                rectangle_shapes.append((w, h))

        tall_rectangles = sum(1 for w, h in rectangle_shapes if h > w * 1.2)
        wide_rectangles = sum(1 for w, h in rectangle_shapes if w > h * 1.2)
        if tall_rectangles >= 3:
            return "column", min(0.95, 0.45 + 0.1 * tall_rectangles)
        if wide_rectangles >= 3:
            return "bar", min(0.95, 0.45 + 0.1 * wide_rectangles)

        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=max(20, min(crop.shape[:2]) // 3),
            param1=60,
            param2=25,
            minRadius=max(15, min(crop.shape[:2]) // 6),
            maxRadius=max(25, min(crop.shape[:2]) // 2),
        )
        if circles is not None and len(circles[0]) > 0:
            x_center, y_center, radius = circles[0][0]
            inner_radius = int(radius * 0.35)
            if inner_radius > 0:
                yy, xx = np.ogrid[: gray.shape[0], : gray.shape[1]]
                mask = (xx - x_center) ** 2 + (yy - y_center) ** 2 <= inner_radius**2
                foreground_ratio = float(np.mean(binary[mask] > 0)) if np.any(mask) else 1.0
            else:
                foreground_ratio = 1.0
            if foreground_ratio < 0.15:
                return "doughnut", 0.8
            return "pie", 0.8

        lines = cv2.HoughLinesP(
            binary,
            rho=1,
            theta=np.pi / 180,
            threshold=30,
            minLineLength=max(20, min(crop.shape[:2]) // 4),
            maxLineGap=10,
        )
        diagonal_lines = 0
        if lines is not None:
            for line in lines[:, 0]:
                x1, y1, x2, y2 = line
                dx = abs(x2 - x1)
                dy = abs(y2 - y1)
                if dx > 10 and dy > 10:
                    diagonal_lines += 1
        if diagonal_lines >= 2:
            return "line", min(0.85, 0.4 + 0.1 * diagonal_lines)

        return "unsupported", 0.3

    def _shared_regions(
        self,
        mask: np.ndarray,
        candidates: list[ChartCandidate],
        width: int,
        height: int,
    ) -> list[SharedRegionHint]:
        if candidates:
            top_limit = min(candidate.box.y for candidate in candidates)
        else:
            top_limit = 0.25

        if top_limit < 0.04:
            return []

        top_pixels = int(height * min(top_limit, 0.22))
        title_mask = mask[:top_pixels, :]
        row_activity = np.sum(title_mask > 0, axis=1)
        active_rows = row_activity > max(3, width * 0.015)
        segments = self._segments_from_mask(active_rows)

        if not segments:
            default_height = min(0.1, top_limit)
            return [
                SharedRegionHint(
                    kind="title",
                    box=NormalizedBox(x=0.05, y=0.02, width=0.9, height=default_height),
                )
            ]

        hints: list[SharedRegionHint] = []
        for index, (start, end) in enumerate(segments[:2]):
            segment_mask = title_mask[start:end, :]
            col_activity = np.sum(segment_mask > 0, axis=0)
            active_cols = np.where(col_activity > max(2, (end - start) * 0.05))[0]
            if active_cols.size == 0:
                x0, x1 = 0, width
            else:
                x0, x1 = int(active_cols[0]), int(active_cols[-1]) + 1
            hints.append(
                SharedRegionHint(
                    kind="title" if index == 0 else "subtitle",
                    box=self._normalize_box((x0, start, max(1, x1 - x0), max(1, end - start)), width, height),
                )
            )
        return hints

    def _segments_from_mask(self, mask: np.ndarray) -> list[tuple[int, int]]:
        segments: list[tuple[int, int]] = []
        start: int | None = None

        for index, active in enumerate(mask.tolist()):
            if active and start is None:
                start = index
            elif not active and start is not None:
                if index - start >= 4:
                    segments.append((start, index))
                start = None

        if start is not None and len(mask) - start >= 4:
            segments.append((start, len(mask)))
        return segments

    def _normalize_box(self, box: tuple[int, int, int, int], width: int, height: int) -> NormalizedBox:
        x, y, w, h = box
        return NormalizedBox(
            x=x / width,
            y=y / height,
            width=w / width,
            height=h / height,
        )

    def _background_color(self, image: np.ndarray) -> str:
        height, width = image.shape[:2]
        sample_size = max(5, min(height, width) // 20)
        samples = np.concatenate(
            [
                image[:sample_size, :sample_size].reshape(-1, 3),
                image[:sample_size, -sample_size:].reshape(-1, 3),
                image[-sample_size:, :sample_size].reshape(-1, 3),
                image[-sample_size:, -sample_size:].reshape(-1, 3),
            ],
            axis=0,
        )
        bgr = np.median(samples, axis=0).astype(int)
        rgb = (int(bgr[2]), int(bgr[1]), int(bgr[0]))
        return "#{:02X}{:02X}{:02X}".format(*rgb)

    def crop_region(self, image_path: str | Path, box: NormalizedBox) -> Image.Image:
        image = Image.open(image_path)
        width, height = image.size
        left = int(box.x * width)
        top = int(box.y * height)
        right = int((box.x + box.width) * width)
        bottom = int((box.y + box.height) * height)
        return image.crop((left, top, right, bottom))
