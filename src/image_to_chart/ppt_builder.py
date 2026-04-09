from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_DATA_LABEL_POSITION,
    XL_LEGEND_POSITION,
)
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

from .schema import (
    AxisSpec,
    ChartSpec,
    ImageElement,
    LineElement,
    PresentationSpec,
    RectangleElement,
    SlideSpec,
    TextElement,
)

EMU_PER_INCH = 914400
DEFAULT_LONG_EDGE_INCHES = 13.333

ALIGNMENT_MAP = {
    "left": PP_ALIGN.LEFT,
    "center": PP_ALIGN.CENTER,
    "right": PP_ALIGN.RIGHT,
    "justify": PP_ALIGN.JUSTIFY,
}

LEGEND_POSITION_MAP = {
    "top": XL_LEGEND_POSITION.TOP,
    "bottom": XL_LEGEND_POSITION.BOTTOM,
    "left": XL_LEGEND_POSITION.LEFT,
    "right": XL_LEGEND_POSITION.RIGHT,
}

DATA_LABEL_POSITION_MAP = {
    "above": XL_DATA_LABEL_POSITION.ABOVE,
    "below": XL_DATA_LABEL_POSITION.BELOW,
    "center": XL_DATA_LABEL_POSITION.CENTER,
    "inside_base": XL_DATA_LABEL_POSITION.INSIDE_BASE,
    "inside_end": XL_DATA_LABEL_POSITION.INSIDE_END,
    "left": XL_DATA_LABEL_POSITION.LEFT,
    "outside_end": XL_DATA_LABEL_POSITION.OUTSIDE_END,
    "right": XL_DATA_LABEL_POSITION.RIGHT,
}

SHAPE_TYPE_MAP = {
    "rectangle": MSO_AUTO_SHAPE_TYPE.RECTANGLE,
    "rounded_rectangle": MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
    "ellipse": MSO_AUTO_SHAPE_TYPE.OVAL,
}


class PowerPointBuilder:
    def __init__(self, long_edge_inches: float = DEFAULT_LONG_EDGE_INCHES) -> None:
        self.long_edge_inches = long_edge_inches

    def build(self, spec: SlideSpec) -> Presentation:
        return self.build_presentation(PresentationSpec.from_slide(spec))

    def build_presentation(
        self,
        spec: PresentationSpec,
        asset_root: str | Path | None = None,
    ) -> Presentation:
        presentation = Presentation()
        slide_width, slide_height = self._slide_size(spec.width_px, spec.height_px)
        presentation.slide_width = slide_width
        presentation.slide_height = slide_height

        resolved_asset_root = Path(asset_root).expanduser().resolve() if asset_root is not None else None
        for slide_spec in spec.slides:
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            self._apply_background(slide, slide_spec.background_color)
            self._render_slide(slide, slide_spec, slide_width, slide_height, resolved_asset_root)
        return presentation

    def save(self, spec: SlideSpec, output_path: str | Path) -> Path:
        return self.save_presentation(PresentationSpec.from_slide(spec), output_path)

    def save_presentation(
        self,
        spec: PresentationSpec,
        output_path: str | Path,
        asset_root: str | Path | None = None,
    ) -> Path:
        destination = Path(output_path).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        presentation = self.build_presentation(spec, asset_root=asset_root)
        presentation.save(destination)
        return destination

    def _render_slide(
        self,
        slide,
        spec: SlideSpec,
        slide_width: Emu,
        slide_height: Emu,
        asset_root: Path | None,
    ) -> None:
        render_items: list[tuple[int, int, object]] = []
        render_items.extend((item.z_index, 0, item) for item in spec.rectangle_elements)
        render_items.extend((item.z_index, 1, item) for item in spec.line_elements)
        render_items.extend((item.z_index, 2, item) for item in spec.image_elements)
        render_items.extend((item.z_index, 3, item) for item in spec.chart_elements)
        render_items.extend((item.z_index, 4, item) for item in spec.text_elements)

        for _, _, item in sorted(render_items, key=lambda entry: (entry[0], entry[1])):
            if isinstance(item, RectangleElement):
                self._add_rectangle(slide, item, slide_width, slide_height)
            elif isinstance(item, LineElement):
                self._add_line(slide, item, slide_width, slide_height)
            elif isinstance(item, ImageElement):
                self._add_image(slide, item, slide_width, slide_height, asset_root)
            elif isinstance(item, ChartSpec):
                self._add_chart(slide, item, slide_width, slide_height)
            elif isinstance(item, TextElement):
                self._add_text(slide, item, slide_width, slide_height)

    def _apply_background(self, slide, color: str) -> None:
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = self._rgb(color)

    def _add_rectangle(self, slide, item: RectangleElement, slide_width: Emu, slide_height: Emu) -> None:
        left, top, width, height = self._box_to_emu(item.box.x, item.box.y, item.box.width, item.box.height, slide_width, slide_height)
        shape = slide.shapes.add_shape(SHAPE_TYPE_MAP[item.shape], left, top, width, height)
        shape.rotation = item.rotation_deg

        if item.fill_color:
            shape.fill.solid()
            shape.fill.fore_color.rgb = self._rgb(item.fill_color)
        else:
            shape.fill.background()

        if item.line_color:
            shape.line.color.rgb = self._rgb(item.line_color)
            shape.line.width = Pt(item.line_width_pt)
        else:
            shape.line.fill.background()

    def _add_line(self, slide, item: LineElement, slide_width: Emu, slide_height: Emu) -> None:
        x1 = self._scale_x(item.start.x, slide_width)
        y1 = self._scale_y(item.start.y, slide_height)
        x2 = self._scale_x(item.end.x, slide_width)
        y2 = self._scale_y(item.end.y, slide_height)
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
        connector.line.color.rgb = self._rgb(item.color)
        connector.line.width = Pt(item.width_pt)

    def _add_text(self, slide, item: TextElement, slide_width: Emu, slide_height: Emu) -> None:
        left, top, width, height = self._box_to_emu(item.box.x, item.box.y, item.box.width, item.box.height, slide_width, slide_height)
        shape = slide.shapes.add_textbox(left, top, width, height)
        shape.rotation = item.rotation_deg

        if item.fill_color:
            shape.fill.solid()
            shape.fill.fore_color.rgb = self._rgb(item.fill_color)
        else:
            shape.fill.background()

        if item.line_color:
            shape.line.color.rgb = self._rgb(item.line_color)
        else:
            shape.line.fill.background()

        text_frame = shape.text_frame
        text_frame.clear()
        text_frame.word_wrap = True
        text_frame.margin_left = 0
        text_frame.margin_right = 0
        text_frame.margin_top = 0
        text_frame.margin_bottom = 0

        paragraph = text_frame.paragraphs[0]
        paragraph.alignment = ALIGNMENT_MAP[item.alignment]
        paragraph.text = item.text
        for run in paragraph.runs:
            font = run.font
            font.size = Pt(item.font_size_pt)
            font.bold = item.bold
            font.italic = item.italic
            font.color.rgb = self._rgb(item.color)
            if item.font_family:
                font.name = item.font_family

    def _add_image(
        self,
        slide,
        item: ImageElement,
        slide_width: Emu,
        slide_height: Emu,
        asset_root: Path | None,
    ) -> None:
        left, top, width, height = self._box_to_emu(item.box.x, item.box.y, item.box.width, item.box.height, slide_width, slide_height)
        image_path = self._resolve_image_path(item.image_path, asset_root)
        picture = slide.shapes.add_picture(str(image_path), left, top, width=width, height=height)
        if item.line_color:
            picture.line.color.rgb = self._rgb(item.line_color)
            picture.line.width = Pt(item.line_width_pt)

    def _add_chart(self, slide, item: ChartSpec, slide_width: Emu, slide_height: Emu) -> None:
        left, top, width, height = self._box_to_emu(item.box.x, item.box.y, item.box.width, item.box.height, slide_width, slide_height)
        chart_type = self._chart_type(item)
        chart_data = self._chart_data(item)
        chart = slide.shapes.add_chart(chart_type, left, top, width, height, chart_data).chart

        if item.title:
            chart.has_title = True
            chart.chart_title.text_frame.text = item.title

        chart.has_legend = item.show_legend and item.legend_position != "none"
        if chart.has_legend:
            chart.legend.position = LEGEND_POSITION_MAP[item.legend_position]
            chart.legend.include_in_layout = False

        if item.show_data_labels:
            plot = chart.plots[0]
            plot.has_data_labels = True
            plot.data_labels.position = DATA_LABEL_POSITION_MAP[item.data_label_position]

        self._apply_chart_axes(chart, item)
        self._apply_series_formatting(chart, item)

    def _apply_chart_axes(self, chart, item: ChartSpec) -> None:
        if item.chart_type in {"pie", "doughnut"}:
            return

        x_axis_spec = item.x_axis
        y_axis_spec = item.y_axis

        if x_axis_spec:
            self._apply_axis_spec(chart.category_axis, x_axis_spec)
        if y_axis_spec:
            self._apply_axis_spec(chart.value_axis, y_axis_spec)

    def _apply_axis_spec(self, axis, spec: AxisSpec) -> None:
        axis.has_major_gridlines = spec.show_major_gridlines
        axis.has_minor_gridlines = spec.show_minor_gridlines

        if spec.title:
            axis.has_title = True
            axis.axis_title.text_frame.text = spec.title

        if spec.number_format:
            axis.tick_labels.number_format = spec.number_format

        if spec.min_value is not None:
            axis.minimum_scale = spec.min_value
        if spec.max_value is not None:
            axis.maximum_scale = spec.max_value

    def _apply_series_formatting(self, chart, item: ChartSpec) -> None:
        for series_object, series_spec in zip(chart.series, item.series, strict=False):
            if not series_spec.color:
                continue

            rgb = self._rgb(series_spec.color)
            try:
                series_object.format.fill.solid()
                series_object.format.fill.fore_color.rgb = rgb
            except AttributeError:
                pass

            try:
                series_object.format.line.color.rgb = rgb
                series_object.format.line.width = Pt(series_spec.line_width_pt)
            except AttributeError:
                pass

    def _chart_data(self, item: ChartSpec):
        if item.chart_type == "scatter":
            chart_data = XyChartData()
            for series in item.series:
                ppt_series = chart_data.add_series(series.name)
                for x_value, y_value in zip(series.x_values, series.values, strict=True):
                    ppt_series.add_data_point(x_value, y_value)
            return chart_data

        chart_data = CategoryChartData()
        chart_data.categories = item.categories
        for series in item.series:
            chart_data.add_series(series.name, tuple(series.values))
        return chart_data

    def _chart_type(self, item: ChartSpec):
        if item.chart_type == "column":
            if item.percent_stacked:
                return XL_CHART_TYPE.COLUMN_STACKED_100
            if item.stacked:
                return XL_CHART_TYPE.COLUMN_STACKED
            return XL_CHART_TYPE.COLUMN_CLUSTERED

        if item.chart_type == "bar":
            if item.percent_stacked:
                return XL_CHART_TYPE.BAR_STACKED_100
            if item.stacked:
                return XL_CHART_TYPE.BAR_STACKED
            return XL_CHART_TYPE.BAR_CLUSTERED

        if item.chart_type == "line":
            if item.percent_stacked:
                return XL_CHART_TYPE.LINE_STACKED_100
            if item.stacked:
                return XL_CHART_TYPE.LINE_STACKED
            return XL_CHART_TYPE.LINE_MARKERS

        if item.chart_type == "area":
            if item.percent_stacked:
                return XL_CHART_TYPE.AREA_STACKED_100
            if item.stacked:
                return XL_CHART_TYPE.AREA_STACKED
            return XL_CHART_TYPE.AREA

        if item.chart_type == "pie":
            return XL_CHART_TYPE.PIE
        if item.chart_type == "doughnut":
            return XL_CHART_TYPE.DOUGHNUT
        if item.chart_type == "scatter":
            return XL_CHART_TYPE.XY_SCATTER

        raise ValueError(f"Unsupported chart type: {item.chart_type}")

    def _slide_size(self, width_px: int, height_px: int) -> tuple[Emu, Emu]:
        if width_px >= height_px:
            width_inches = self.long_edge_inches
            height_inches = self.long_edge_inches * (height_px / width_px)
        else:
            height_inches = self.long_edge_inches
            width_inches = self.long_edge_inches * (width_px / height_px)

        return Emu(int(width_inches * EMU_PER_INCH)), Emu(int(height_inches * EMU_PER_INCH))

    def _box_to_emu(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        slide_width: Emu,
        slide_height: Emu,
    ) -> tuple[Emu, Emu, Emu, Emu]:
        return (
            self._scale_x(x, slide_width),
            self._scale_y(y, slide_height),
            Emu(int(slide_width * width)),
            Emu(int(slide_height * height)),
        )

    @staticmethod
    def _scale_x(value: float, slide_width: Emu) -> Emu:
        return Emu(int(slide_width * value))

    @staticmethod
    def _scale_y(value: float, slide_height: Emu) -> Emu:
        return Emu(int(slide_height * value))

    @staticmethod
    def _rgb(hex_color: str) -> RGBColor:
        return RGBColor.from_string(hex_color.removeprefix("#"))

    @staticmethod
    def _resolve_image_path(image_path: str, asset_root: Path | None) -> Path:
        candidate = Path(image_path).expanduser()
        if candidate.is_absolute():
            return candidate
        if asset_root is not None:
            return (asset_root / candidate).resolve()
        return candidate.resolve()
