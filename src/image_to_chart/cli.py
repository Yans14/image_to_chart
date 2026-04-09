from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import uvicorn

from .converter import HybridConverter
from .openai_extractor import OpenAIExtractor, OpenAIVisionBackend
from .ppt_builder import PowerPointBuilder
from .schema import (
    load_presentation_spec,
    save_presentation_spec,
    save_slide_spec,
)
from .webapp import create_app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="image-to-chart",
        description="Convert chart images into editable PowerPoint slides.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract_parser = subparsers.add_parser(
        "extract",
        help="Extract a structured single-slide spec from an image with the direct model path.",
    )
    extract_parser.add_argument("image", type=Path)
    extract_parser.add_argument("output_json", type=Path)
    extract_parser.add_argument("--model", default=None)
    extract_parser.add_argument("--api-key", default=None)
    _add_provider_args(extract_parser)

    render_parser = subparsers.add_parser(
        "render",
        help="Render a PowerPoint from a slide spec or presentation spec JSON.",
    )
    render_parser.add_argument("input_json", type=Path)
    render_parser.add_argument("output_pptx", type=Path)

    convert_parser = subparsers.add_parser(
        "convert",
        help="Run the hybrid conversion pipeline and output a PowerPoint.",
    )
    convert_parser.add_argument("image", type=Path)
    convert_parser.add_argument("output_pptx", type=Path)
    convert_parser.add_argument("--json", dest="output_json", type=Path, default=None)
    convert_parser.add_argument("--warnings", dest="output_warnings", type=Path, default=None)
    convert_parser.add_argument("--model", default=None)
    convert_parser.add_argument("--api-key", default=None)
    _add_provider_args(convert_parser)

    bundle_parser = subparsers.add_parser(
        "bundle",
        help="Run the hybrid conversion pipeline and emit the official ZIP bundle.",
    )
    bundle_parser.add_argument("image", type=Path)
    bundle_parser.add_argument("output_zip", type=Path)
    bundle_parser.add_argument("--model", default=None)
    bundle_parser.add_argument("--api-key", default=None)
    _add_provider_args(bundle_parser)

    serve_parser = subparsers.add_parser(
        "serve",
        help="Run the simple synchronous web app.",
    )
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", default=8000, type=int)
    serve_parser.add_argument("--model", default=None)
    serve_parser.add_argument("--api-key", default=None)
    _add_provider_args(serve_parser)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    try:
        if args.command == "extract":
            extractor = OpenAIExtractor(
                model=args.model,
                api_key=args.api_key,
                provider=args.provider,
                base_url=args.base_url,
                azure_endpoint=args.azure_endpoint,
                azure_tenant_id=args.tenant_id,
                azure_client_id=args.client_id,
                azure_client_certificate_path=args.certificate_path,
                azure_client_certificate_password=args.certificate_password,
                azure_client_send_certificate_chain=args.send_certificate_chain,
                azure_authority_host=args.authority_host,
            )
            spec = extractor.extract(args.image)
            save_slide_spec(spec, args.output_json)
            print(f"Slide spec written to {args.output_json}")
            return

        if args.command == "render":
            presentation_spec = load_presentation_spec(args.input_json)
            builder = PowerPointBuilder()
            output = builder.save_presentation(
                presentation_spec,
                args.output_pptx,
                asset_root=args.input_json.parent,
            )
            print(f"PowerPoint written to {output}")
            return

        if args.command == "convert":
            converter = _build_converter(args)
            bundle = converter.convert(args.image)
            args.output_pptx.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundle.pptx_path, args.output_pptx)
            print(f"PowerPoint written to {args.output_pptx.resolve()}")
            if args.output_json:
                args.output_json.parent.mkdir(parents=True, exist_ok=True)
                save_presentation_spec(bundle.presentation_spec, args.output_json)
                print(f"Presentation spec written to {args.output_json.resolve()}")
            if args.output_warnings:
                args.output_warnings.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(bundle.warnings_path, args.output_warnings)
                print(f"Warnings written to {args.output_warnings.resolve()}")
            return

        if args.command == "bundle":
            converter = _build_converter(args)
            bundle = converter.convert(args.image, output_bundle_path=args.output_zip)
            print(f"Bundle written to {bundle.bundle_path}")
            return

        if args.command == "serve":
            app = create_app(
                converter=_build_converter(args),
                model=args.model,
            )
            uvicorn.run(app, host=args.host, port=args.port)
            return
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        parser.exit(status=1, message=f"Error: {exc}\n")

    parser.error(f"Unknown command: {args.command}")


def _build_converter(args: argparse.Namespace) -> HybridConverter:
    return HybridConverter(
        vision_backend=OpenAIVisionBackend(
            model=args.model,
            api_key=args.api_key,
            provider=args.provider,
            base_url=args.base_url,
            azure_endpoint=args.azure_endpoint,
            azure_tenant_id=args.tenant_id,
            azure_client_id=args.client_id,
            azure_client_certificate_path=args.certificate_path,
            azure_client_certificate_password=args.certificate_password,
            azure_client_send_certificate_chain=args.send_certificate_chain,
            azure_authority_host=args.authority_host,
        )
    )


def _add_provider_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--provider",
        choices=["openai", "azure"],
        default=None,
        help="Inference provider. If omitted, Azure is selected automatically when Azure base URL or endpoint is configured.",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Base URL for the provider. For Azure Responses API use https://<resource>.openai.azure.com/openai/v1/.",
    )
    parser.add_argument(
        "--azure-endpoint",
        default=None,
        help="Azure resource endpoint. If provided, /openai/v1/ is appended automatically.",
    )
    parser.add_argument("--tenant-id", default=None, help="Azure tenant ID for certificate authentication.")
    parser.add_argument("--client-id", default=None, help="Azure app registration client ID for certificate authentication.")
    parser.add_argument(
        "--certificate-path",
        default=None,
        help="Path to a PEM or PKCS12 certificate including the private key.",
    )
    parser.add_argument(
        "--certificate-password",
        default=None,
        help="Optional password for the certificate file.",
    )
    parser.add_argument(
        "--send-certificate-chain",
        action="store_true",
        help="Send x5c certificate chain when acquiring Microsoft Entra tokens.",
    )
    parser.add_argument(
        "--authority-host",
        default=None,
        help="Optional Microsoft Entra authority host, for example login.microsoftonline.com.",
    )


if __name__ == "__main__":
    main()
