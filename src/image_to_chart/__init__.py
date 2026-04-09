"""Hybrid conversion of chart images into editable PowerPoint presentations."""

from .converter import ConversionBundle, HybridConverter
from .layout import LayoutDetector
from .openai_extractor import OpenAIExtractor, OpenAIVisionBackend
from .ppt_builder import PowerPointBuilder
from .schema import (
    PresentationSpec,
    SlideSpec,
    load_presentation_spec,
    load_slide_spec,
    save_presentation_spec,
    save_slide_spec,
)

__all__ = [
    "ConversionBundle",
    "HybridConverter",
    "LayoutDetector",
    "OpenAIExtractor",
    "OpenAIVisionBackend",
    "PowerPointBuilder",
    "PresentationSpec",
    "SlideSpec",
    "load_presentation_spec",
    "load_slide_spec",
    "save_presentation_spec",
    "save_slide_spec",
]
