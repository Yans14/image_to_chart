from __future__ import annotations

import base64
import mimetypes
import os
from pathlib import Path
from typing import Any

from PIL import Image
from azure.identity import CertificateCredential, get_bearer_token_provider
from openai import OpenAI

from .layout import ChartCandidate, PageLayout
from .schema import SlideSpec
from .vision import ChartVisionResult, SharedVisionResult

AZURE_OPENAI_DEFAULT_SCOPE = "https://ai.azure.com/.default"

FULL_SLIDE_INSTRUCTIONS = """You convert a chart-heavy image into a structured slide spec for editable PowerPoint reconstruction.

Rules:
- Return only content that matches the provided schema.
- Capture all meaningful elements around the charts too: titles, subtitles, legends, labels, footnotes, separators, highlight boxes.
- Prefer native charts whenever the image contains a recognizable chart. Estimate the underlying values from axes and labels when needed.
- Use normalized coordinates between 0 and 1 for all positions and sizes.
- Put chart-internal content inside chart fields whenever possible.
- Confidence should reflect how certain you are about the data reconstruction.
"""

SHARED_ELEMENT_INSTRUCTIONS = """You extract only the page-level elements that should be duplicated across chart-specific slides.

Rules:
- Return only shared elements outside the individual chart regions.
- Prefer titles, subtitles and global header text.
- Do not return local chart labels, legends or axes that belong to a single chart.
- Coordinates must be normalized against the full source image.
- Keep the output small and faithful.
"""

CHART_REGION_INSTRUCTIONS = """You extract one chart region for reconstruction as an editable PowerPoint slide.

Rules:
- Return one chart when the region contains a supported business chart: column, bar, line, pie, doughnut.
- Use coordinates normalized against the cropped region only.
- Put chart title, legend, series, categories and axes inside the chart object whenever possible.
- Put only non-native local annotations or decorative local labels in text_elements, rectangle_elements and line_elements.
- If the crop is not a supported chart, return chart=null and set unsupported_reason.
- Confidence must reflect data reconstruction certainty.
"""


class OpenAIVisionBackend:
    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        provider: str | None = None,
        base_url: str | None = None,
        azure_endpoint: str | None = None,
        azure_tenant_id: str | None = None,
        azure_client_id: str | None = None,
        azure_client_certificate_path: str | Path | None = None,
        azure_client_certificate_password: str | None = None,
        azure_client_send_certificate_chain: bool | None = None,
        azure_authority_host: str | None = None,
    ) -> None:
        self.provider = self._resolve_provider(provider, base_url, azure_endpoint)
        self.model = self._resolve_model(model)
        self.client = self._build_client(
            api_key=api_key,
            base_url=base_url,
            azure_endpoint=azure_endpoint,
            azure_tenant_id=azure_tenant_id,
            azure_client_id=azure_client_id,
            azure_client_certificate_path=azure_client_certificate_path,
            azure_client_certificate_password=azure_client_certificate_password,
            azure_client_send_certificate_chain=azure_client_send_certificate_chain,
            azure_authority_host=azure_authority_host,
        )

    def _build_client(
        self,
        *,
        api_key: str | None,
        base_url: str | None,
        azure_endpoint: str | None,
        azure_tenant_id: str | None,
        azure_client_id: str | None,
        azure_client_certificate_path: str | Path | None,
        azure_client_certificate_password: str | None,
        azure_client_send_certificate_chain: bool | None,
        azure_authority_host: str | None,
    ) -> OpenAI:
        if self.provider == "azure":
            resolved_base_url = self._resolve_azure_base_url(base_url, azure_endpoint)
            resolved_api_key = api_key or os.getenv("AZURE_OPENAI_API_KEY")
            if resolved_api_key:
                return OpenAI(api_key=resolved_api_key, base_url=resolved_base_url)

            tenant_id = azure_tenant_id or os.getenv("AZURE_TENANT_ID")
            client_id = azure_client_id or os.getenv("AZURE_CLIENT_ID")
            certificate_path = (
                str(azure_client_certificate_path)
                if azure_client_certificate_path is not None
                else os.getenv("AZURE_CLIENT_CERTIFICATE_PATH")
            )
            certificate_password = azure_client_certificate_password or os.getenv(
                "AZURE_CLIENT_CERTIFICATE_PASSWORD"
            )
            send_certificate_chain = (
                azure_client_send_certificate_chain
                if azure_client_send_certificate_chain is not None
                else self._env_flag("AZURE_CLIENT_SEND_CERTIFICATE_CHAIN")
            )
            authority = azure_authority_host or os.getenv("AZURE_AUTHORITY_HOST")

            missing = [
                name
                for name, value in {
                    "AZURE_TENANT_ID": tenant_id,
                    "AZURE_CLIENT_ID": client_id,
                    "AZURE_CLIENT_CERTIFICATE_PATH": certificate_path,
                }.items()
                if not value
            ]
            if missing:
                raise RuntimeError(
                    "Azure certificate authentication requires "
                    + ", ".join(missing)
                    + ". Alternatively set AZURE_OPENAI_API_KEY."
                )

            credential_kwargs: dict[str, Any] = {}
            if certificate_password:
                credential_kwargs["password"] = certificate_password
            if send_certificate_chain:
                credential_kwargs["send_certificate_chain"] = True
            if authority:
                credential_kwargs["authority"] = authority

            credential = CertificateCredential(
                tenant_id=tenant_id,
                client_id=client_id,
                certificate_path=certificate_path,
                **credential_kwargs,
            )
            token_provider = get_bearer_token_provider(
                credential,
                os.getenv("AZURE_OPENAI_SCOPE", AZURE_OPENAI_DEFAULT_SCOPE),
            )
            return OpenAI(api_key=token_provider, base_url=resolved_base_url)

        resolved_api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not resolved_api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is missing. Set it in the environment or pass api_key explicitly."
            )
        resolved_base_url = base_url or os.getenv("OPENAI_BASE_URL")
        if resolved_base_url:
            return OpenAI(api_key=resolved_api_key, base_url=resolved_base_url)
        return OpenAI(api_key=resolved_api_key)

    def extract_shared_elements(
        self,
        image_path: str | Path,
        layout: PageLayout,
    ) -> SharedVisionResult:
        image_file = Path(image_path)
        prompt = (
            f"The source image is {layout.width_px}px by {layout.height_px}px.\n"
            f"Chart regions to ignore for shared extraction: {layout.model_dump_json(exclude={'panel_elements'})}\n"
            "Extract only the shared page-level elements that should be duplicated across split slides."
        )

        response = self.client.responses.parse(
            model=self.model,
            instructions=SHARED_ELEMENT_INSTRUCTIONS,
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {"type": "input_image", "image_url": self._image_to_data_url(image_file)},
                    ],
                }
            ],
            text_format=SharedVisionResult,
            temperature=0,
            max_output_tokens=2500,
        )

        parsed = response.output_parsed
        if parsed is None:
            raise RuntimeError("The model did not return shared elements")
        return parsed

    def extract_chart_region(
        self,
        image_path: str | Path,
        layout: PageLayout,
        candidate: ChartCandidate,
    ) -> ChartVisionResult:
        image_file = Path(image_path)
        prompt = (
            f"The source image is {layout.width_px}px by {layout.height_px}px.\n"
            f"The cropped region corresponds to candidate {candidate.chart_id}.\n"
            f"Detected hint type: {candidate.detected_type} with confidence {candidate.confidence:.2f}.\n"
            "Extract one supported chart and any local annotations around it."
        )

        response = self.client.responses.parse(
            model=self.model,
            instructions=CHART_REGION_INSTRUCTIONS,
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {
                            "type": "input_image",
                            "image_url": self._crop_to_data_url(image_file, candidate.box),
                        },
                    ],
                }
            ],
            text_format=ChartVisionResult,
            temperature=0,
            max_output_tokens=3500,
        )

        parsed = response.output_parsed
        if parsed is None:
            raise RuntimeError(f"The model did not return chart content for {candidate.chart_id}")
        return parsed

    def extract_full_slide(self, image_path: str | Path) -> SlideSpec:
        image_file = Path(image_path)
        if not image_file.is_file():
            raise FileNotFoundError(f"Image not found: {image_file}")

        with Image.open(image_file) as image:
            width_px, height_px = image.size

        prompt = (
            f"The source image is {width_px}px wide by {height_px}px high.\n"
            "Reconstruct the slide faithfully and make it editable in PowerPoint.\n"
            "If data points are not explicit, estimate them from the chart geometry and axis labels."
        )

        response = self.client.responses.parse(
            model=self.model,
            instructions=FULL_SLIDE_INSTRUCTIONS,
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {"type": "input_image", "image_url": self._image_to_data_url(image_file)},
                    ],
                }
            ],
            text_format=SlideSpec,
            temperature=0,
            max_output_tokens=4000,
        )

        spec = response.output_parsed
        if spec is None:
            raise RuntimeError("The model did not return a parseable SlideSpec")

        spec.source_image = str(image_file)
        return spec

    @staticmethod
    def _image_to_data_url(image_path: Path) -> str:
        mime_type, _ = mimetypes.guess_type(image_path.name)
        resolved_mime_type = mime_type or "image/png"
        raw = image_path.read_bytes()
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:{resolved_mime_type};base64,{encoded}"

    def _crop_to_data_url(self, image_path: Path, box) -> str:
        with Image.open(image_path) as image:
            width, height = image.size
            left = int(box.x * width)
            top = int(box.y * height)
            right = int((box.x + box.width) * width)
            bottom = int((box.y + box.height) * height)
            crop = image.crop((left, top, right, bottom))

        mime_type, _ = mimetypes.guess_type(image_path.name)
        resolved_mime_type = mime_type or "image/png"
        from io import BytesIO

        buffer = BytesIO()
        save_format = "PNG" if resolved_mime_type.endswith("png") else "JPEG"
        crop.save(buffer, format=save_format)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:{resolved_mime_type};base64,{encoded}"

    @staticmethod
    def _resolve_provider(
        provider: str | None,
        base_url: str | None,
        azure_endpoint: str | None,
    ) -> str:
        if provider:
            return provider
        env_provider = os.getenv("IMAGE_TO_CHART_PROVIDER")
        if env_provider:
            return env_provider
        if (
            base_url
            or azure_endpoint
            or os.getenv("AZURE_OPENAI_BASE_URL")
            or os.getenv("AZURE_OPENAI_ENDPOINT")
        ):
            return "azure"
        return "openai"

    @staticmethod
    def _resolve_model(model: str | None) -> str:
        return (
            model
            or os.getenv("AZURE_OPENAI_DEPLOYMENT")
            or os.getenv("OPENAI_MODEL")
            or os.getenv("IMAGE_TO_CHART_MODEL")
            or "gpt-4.1"
        )

    @staticmethod
    def _resolve_azure_base_url(base_url: str | None, azure_endpoint: str | None) -> str:
        resolved = (
            base_url
            or azure_endpoint
            or os.getenv("AZURE_OPENAI_BASE_URL")
            or os.getenv("AZURE_OPENAI_ENDPOINT")
        )
        if not resolved:
            raise RuntimeError(
                "Azure mode requires AZURE_OPENAI_BASE_URL or AZURE_OPENAI_ENDPOINT."
            )
        normalized = resolved.rstrip("/")
        if normalized.endswith("/openai/v1"):
            return normalized + "/"
        return normalized + "/openai/v1/"

    @staticmethod
    def _env_flag(name: str) -> bool:
        value = os.getenv(name)
        if value is None:
            return False
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}


class OpenAIExtractor:
    """Backward-compatible wrapper around the full-slide extraction path."""

    def __init__(self, model: str | None = None, **kwargs: Any) -> None:
        self.backend = OpenAIVisionBackend(model=model, **kwargs)

    def extract(self, image_path: str | Path) -> SlideSpec:
        return self.backend.extract_full_slide(image_path)
