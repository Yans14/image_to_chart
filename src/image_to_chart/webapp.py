from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .converter import HybridConverter
from .openai_extractor import OpenAIVisionBackend

HOME_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Image to Chart</title>
    <style>
      :root {
        --bg: #f4efe5;
        --panel: #fffdf8;
        --ink: #1f2937;
        --accent: #0f766e;
        --accent-2: #d97706;
        --line: #e7dfd0;
      }
      body {
        margin: 0;
        font-family: Georgia, "Iowan Old Style", "Palatino Linotype", serif;
        color: var(--ink);
        background:
          radial-gradient(circle at top left, rgba(15,118,110,0.14), transparent 28%),
          radial-gradient(circle at bottom right, rgba(217,119,6,0.12), transparent 24%),
          linear-gradient(180deg, #f8f4ec, var(--bg));
      }
      .wrap {
        max-width: 760px;
        margin: 48px auto;
        padding: 24px;
      }
      .panel {
        background: var(--panel);
        border: 1px solid var(--line);
        border-radius: 24px;
        padding: 32px;
        box-shadow: 0 14px 60px rgba(31, 41, 55, 0.08);
      }
      h1 {
        margin: 0 0 12px;
        font-size: clamp(2rem, 5vw, 3.4rem);
        line-height: 0.95;
      }
      p {
        margin: 0 0 20px;
        font-size: 1.02rem;
      }
      form {
        display: grid;
        gap: 16px;
        margin-top: 24px;
      }
      input[type="file"] {
        border: 1px dashed var(--line);
        border-radius: 16px;
        padding: 18px;
        background: white;
      }
      button {
        width: fit-content;
        border: 0;
        border-radius: 999px;
        padding: 14px 22px;
        background: var(--accent);
        color: white;
        font-size: 1rem;
        cursor: pointer;
      }
      button[disabled] {
        opacity: 0.6;
        cursor: wait;
      }
      .status {
        min-height: 1.4em;
        color: var(--accent-2);
        font-weight: 600;
      }
      .hint {
        color: #6b7280;
        font-size: 0.95rem;
      }
    </style>
  </head>
  <body>
    <div class="wrap">
      <div class="panel">
        <h1>Image to editable PowerPoint</h1>
        <p>Upload a clean chart screenshot and get a ZIP bundle with the generated <code>.pptx</code>, the structured spec, and machine-readable warnings.</p>
        <form id="convert-form" action="/convert" method="post" enctype="multipart/form-data">
          <input type="file" name="image" accept="image/png,image/jpeg,image/webp" required />
          <button type="submit" id="submit-btn">Convert image</button>
          <div class="status" id="status"></div>
          <div class="hint">The response is synchronous. Keep this page open until the download starts.</div>
        </form>
      </div>
    </div>
    <script>
      const form = document.getElementById("convert-form");
      const button = document.getElementById("submit-btn");
      const status = document.getElementById("status");
      form.addEventListener("submit", () => {
        button.disabled = true;
        status.textContent = "Processing image and building bundle...";
      });
    </script>
  </body>
</html>
"""


def create_app(converter: HybridConverter | None = None, model: str | None = None) -> FastAPI:
    app = FastAPI(title="Image to Chart", version="0.1.0")

    resolved_converter = converter
    if resolved_converter is None:
        resolved_converter = HybridConverter(vision_backend=OpenAIVisionBackend(model=model))

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return HOME_HTML

    @app.get("/health")
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.post("/convert")
    async def convert(image: UploadFile = File(...)) -> FileResponse:
        suffix = Path(image.filename or "upload.png").suffix or ".png"
        temp_dir = Path(tempfile.mkdtemp(prefix="image_to_chart_upload_"))
        input_path = temp_dir / f"input{suffix}"

        try:
            with input_path.open("wb") as handle:
                shutil.copyfileobj(image.file, handle)

            bundle = resolved_converter.convert(input_path, working_dir=temp_dir)
            return FileResponse(
                bundle.bundle_path,
                media_type="application/zip",
                filename=bundle.bundle_path.name,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        finally:
            await image.close()

    return app
