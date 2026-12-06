"""FastAPI application and HTTP API for UNFOLD."""
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import engine, storage
from app.extract import MAX_UPLOAD_BYTES, extract_source
from app.schema import AppDocument, RefineRequest


ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"

app = FastAPI(
    title="UNFOLD",
    description="Turn source material into small, useful software.",
    version="0.1.0",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "unfold"}


@app.get("/api/config")
def config() -> dict:
    return engine.runtime_config()


@app.get("/api/apps")
def list_apps() -> dict:
    return {"items": storage.list_apps()}


@app.post("/api/materialize")
async def materialize(
    prompt: str = Form(default=""),
    file: UploadFile | None = File(default=None),
) -> dict:
    prompt = prompt.strip()
    if len(prompt) > 2400:
        raise HTTPException(status_code=422, detail="Prompt is longer than 2,400 characters.")

    source_text = ""
    source_type = ""
    source_name = ""
    if file is not None and file.filename:
        source_name = Path(file.filename).name[:180]
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            source_text, source_type = extract_source(source_name, content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not prompt and not source_text:
        raise HTTPException(
            status_code=422,
            detail="Describe what you want to create or upload a supported source file.",
        )

    try:
        document = await engine.materialize(
            prompt=prompt,
            source_text=source_text,
            source_type=source_type,
            source_name=source_name,
        )
    except engine.MaterializationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return storage.store_app(document)


@app.get("/api/apps/{app_id}")
def get_app(app_id: str) -> dict:
    record = storage.get_app(app_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return record


@app.post("/api/apps/{app_id}/refine")
async def refine_app(app_id: str, request: RefineRequest) -> dict:
    record = storage.get_app(app_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    try:
        document = AppDocument.model_validate(record["document"])
        updated = await engine.refine(document, request.prompt)
    except engine.MaterializationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Saved workspace could not be validated.") from exc
    result = storage.update_app(app_id, updated)
    if result is None:
        raise HTTPException(status_code=404, detail="Workspace no longer exists.")
    return result


@app.delete("/api/apps/{app_id}")
def delete_app(app_id: str) -> dict:
    if not storage.delete_app(app_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return {"deleted": True, "id": app_id}
