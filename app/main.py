"""FastAPI application and HTTP API for UNFOLD."""
import asyncio
import base64
import hashlib
import json
import os
import re
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import agent_gateway, agent_proposals, auth, build_bundle, build_jobs, build_manifest, capabilities, database, db_migrations, desktop_security, embedding_engine, engine, extensions as extension_catalog, llm_client, project_engine, project_import, rate_limit, storage, usage
from app.bootstrap.fault_traps import install_global_fault_handlers
from app.bootstrap.graceful_shutdown import GracefulShutdownManager, ShutdownStage
from app.bootstrap.preflight import run_startup_preflight
from app.core.result import Failure
from app.observability.telemetry_logger import configure_logging, flush_handlers
from app.extract import MAX_UPLOAD_BYTES, extract_source
from app.project_schema import CodeProjectDocument, CodeProjectRefineRequest, CodeProjectRequest
from app.project_export import build_project_archive
from app.extensions import ExtensionCommandRequest, ExtensionCreateRequest, ExtensionFormulaRequest, ExtensionReviewRequest
from app.schema import AppDocument, RefineRequest


ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"

@asynccontextmanager
async def lifespan(application):
    logger = configure_logging()
    shutdown = GracefulShutdownManager()
    shutdown.register("flush-telemetry", flush_handlers, stage=ShutdownStage.FLUSH_TELEMETRY)
    shutdown.register("close-database-pool", database.close_postgres_pool,
                      stage=ShutdownStage.CLOSE_CONNECTIONS)
    application.state.shutdown_manager = shutdown
    mcp_stack = AsyncExitStack()
    try:
        preflight = run_startup_preflight()
        if isinstance(preflight, Failure):
            raise RuntimeError(preflight.error.message)
        auth.validate_configuration()
        database.validate_configuration()
        if os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}:
            installed = install_global_fault_handlers()
            if isinstance(installed, Failure):
                raise RuntimeError(installed.error.message)
        if database.is_postgres_configured():
            db_migrations.apply_migrations()
        if AGENT_MCP_SERVER is not None:
            await mcp_stack.enter_async_context(AGENT_MCP_SERVER.session_manager.run())
        yield
    finally:
        await mcp_stack.aclose()
        shutdown_result = await shutdown.shutdown()
        if isinstance(shutdown_result, Failure):
            logger.error("Graceful shutdown completed with failures",
                         extra={"unfold_fields": {"error_code": shutdown_result.error.code}})


app = FastAPI(
    title="UNFOLD",
    description="Turn source material into small, useful software.",
    version="0.7.0",
    lifespan=lifespan,
)

# The remote MCP surface is enabled only when a real Supabase issuer and exact
# public HTTPS resource URL are configured. Missing settings disable it safely.
_AGENT_MCP = agent_gateway.build_server()
AGENT_MCP_SERVER = _AGENT_MCP[0] if _AGENT_MCP else None
AGENT_MCP_ASGI = _AGENT_MCP[1] if _AGENT_MCP else None
@app.middleware("http")
async def desktop_local_api_guard(request: Request, call_next):
    """Require the native host's launch-scoped secret for local desktop API calls."""
    if desktop_security.desktop_mode_enabled() and request.url.path.startswith("/api/"):
        if request.url.path == "/api/desktop/handshake":
            # The host proves that it reached its own backend without sending
            # the launch secret to a process that may have hijacked the port.
            try:
                expected_port, _expected_token = desktop_security.validate_desktop_configuration()
            except RuntimeError:
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    {"detail": "The local desktop security boundary is not configured."},
                    status_code=503,
                    headers={"Cache-Control": "no-store"},
                )
            expected_host = f"127.0.0.1:{expected_port}"
            expected_origin = f"http://{expected_host}"
            origin = request.headers.get("origin")
            if request.headers.get("host", "").lower() != expected_host or (
                origin is not None and origin.rstrip("/") != expected_origin
            ):
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    {"detail": "The desktop handshake must use the configured loopback origin."},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        # /api/ready remains a generic read-only health endpoint. The native
        # host uses the HMAC handshake above to establish backend identity.
        if request.url.path != "/api/ready":
            try:
                expected_port, expected_token = desktop_security.validate_desktop_configuration()
            except RuntimeError:
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    {"detail": "The local desktop security boundary is not configured."},
                    status_code=503,
                    headers={"Cache-Control": "no-store"},
                )
            authorized = desktop_security.request_is_authorized(
                host=request.headers.get("host"),
                origin=request.headers.get("origin"),
                token=request.headers.get("x-unfold-local-token"),
                expected_port=expected_port,
                expected_token=expected_token,
            )
            if not authorized:
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    {"detail": "This local API request was not authorized by the UNFOLD desktop host."},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
    return await call_next(request)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    supabase_url, _publishable_key = auth.supabase_settings()
    supabase_origin = ""
    if supabase_url:
        parsed = urlsplit(supabase_url)
        if parsed.scheme in {"https", "http"} and parsed.netloc:
            supabase_origin = f"{parsed.scheme}://{parsed.netloc}"
    connect_sources = "'self'" + (f" {supabase_origin}" if supabase_origin else "")
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
        "style-src 'self' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob:; connect-src " + connect_sources + "; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "unfold", "version": "0.7.0", "database_backend": database.backend_name()}


@app.get("/api/ready")
def readiness() -> dict:
    try:
        database.check_connection()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="The configured database is not ready.") from exc
    return {"status": "ready", "database_backend": database.backend_name()}

@app.get("/api/desktop/handshake", include_in_schema=False)
def desktop_handshake(request: Request) -> dict:
    challenge = request.headers.get("x-unfold-desktop-challenge", "")
    try:
        proof = desktop_security.desktop_readiness_proof(challenge)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Desktop handshake is unavailable.") from exc
    return {"proof": proof}


@app.get("/api/config")
def config() -> dict:
    result = engine.runtime_config()
    result["auth"] = auth.public_auth_config()
    return result


@app.get("/api/models/health")
async def models_health() -> dict:
    return await llm_client.check_health()


async def enforce_request_limit(owner_id: str, action: str, request: Request) -> None:
    client_ip = request.client.host if request.client else "unknown"
    try:
        allowed, retry_after = await asyncio.to_thread(
            rate_limit.check_user_request,
            owner_id,
            action,
            client_ip,
        )
    except rate_limit.RateLimitBackendUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="The configured shared request-limiter is unavailable. Please retry shortly.",
            headers={"Retry-After": "5"},
        ) from exc
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached. Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )


@app.get("/api/capabilities")
def list_capabilities() -> dict:
    """Public, non-secret description of trusted orchestration capabilities."""
    return capabilities.public_capabilities()


@app.get("/api/usage/me")
def get_my_usage(owner_id: str = Depends(auth.current_owner_id)) -> dict:
    try:
        return usage.summary(owner_id)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="The usage ledger is temporarily unavailable.",
        ) from exc


@app.get("/api/apps")
def list_apps(owner_id: str = Depends(auth.current_owner_id)) -> dict:
    return {"items": storage.list_apps(owner_id)}


def _image_mime(suffix: str, content: bytes) -> str | None:
    signatures = {
        ".png": (b"\x89PNG\r\n\x1a\n", "image/png"),
        ".jpg": (b"\xff\xd8\xff", "image/jpeg"),
        ".jpeg": (b"\xff\xd8\xff", "image/jpeg"),
    }
    if suffix == ".webp":
        if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
            return "image/webp"
        return None
    signature = signatures.get(suffix)
    if signature and content.startswith(signature[0]):
        return signature[1]
    return None


@app.post("/api/materialize")
async def materialize(
    request: Request,
    prompt: str = Form(default=""),
    file: UploadFile | None = File(default=None),
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    await enforce_request_limit(owner_id, "materialize", request)
    prompt = prompt.strip()
    if len(prompt) > 2400:
        raise HTTPException(status_code=422, detail="Prompt is longer than 2,400 characters.")

    source_text = ""
    source_type = ""
    source_name = ""
    image_data_uri = None

    if file is not None and file.filename:
        source_name = Path(file.filename.replace("\\", "/")).name[:180]
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="File is larger than the 5 MB upload limit.")
        try:
            suffix = Path(source_name).suffix.lower()
            if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
                mime_type = _image_mime(suffix, content)
                if not mime_type:
                    raise ValueError("The file extension and image content do not match.")
                image_data_uri = "data:" + mime_type + ";base64," + base64.b64encode(content).decode("ascii")
                source_type = "image"
            else:
                source_text, source_type = extract_source(source_name, content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            await file.close()

    if not prompt and not source_text and not image_data_uri:
        raise HTTPException(status_code=422, detail="Describe what you want to create or upload a supported source file.")

    try:
        with usage.owner_context(owner_id):
            document = await engine.materialize(
                prompt=prompt,
                source_text=source_text,
                source_type=source_type,
                source_name=source_name,
                image_data_uri=image_data_uri,
            )
    except engine.MaterializationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return await asyncio.to_thread(storage.store_app, document, owner_id)


@app.get("/api/apps/{app_id}")
def get_app(app_id: str, owner_id: str = Depends(auth.current_owner_id)) -> dict:
    record = storage.get_app(app_id, owner_id=owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return record


@app.post("/api/apps/{app_id}/refine")
async def refine_app(
    app_id: str,
    request: RefineRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    record = await asyncio.to_thread(storage.get_app, app_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    try:
        document = AppDocument.model_validate(record["document"])
        with usage.owner_context(owner_id):
            updated = await engine.refine(document, request.prompt)
    except engine.MaterializationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Saved workspace could not be validated.") from exc
    result = await asyncio.to_thread(storage.update_app, app_id, updated, owner_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Workspace no longer exists.")
    return result


@app.get("/api/apps/{app_id}/versions")
def list_app_versions(
    app_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if storage.get_app(app_id, owner_id=owner_id) is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return {"items": storage.list_app_versions(app_id, owner_id=owner_id)}


@app.post("/api/apps/{app_id}/restore/{version_number}")
def restore_app_version(
    app_id: str,
    version_number: int,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if version_number < 1:
        raise HTTPException(status_code=422, detail="Version number must be positive.")
    restored = storage.restore_app_version(app_id, version_number, owner_id=owner_id)
    if restored is None:
        raise HTTPException(status_code=404, detail="Workspace or version not found.")
    return restored


@app.delete("/api/apps/{app_id}")
def delete_app(app_id: str, owner_id: str = Depends(auth.current_owner_id)) -> dict:
    if not storage.delete_app(app_id, owner_id=owner_id):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return {"deleted": True, "id": app_id}


@app.get("/api/search")
async def search_saved_apps(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    await enforce_request_limit(owner_id, "search", request)
    return await embedding_engine.search_apps(q.strip(), owner_id=owner_id)


@app.get("/api/projects")
def list_code_projects(owner_id: str = Depends(auth.current_owner_id)) -> dict:
    return {"items": storage.list_code_projects(owner_id)}


@app.get("/api/projects/{project_id}")
def get_code_project(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    record = storage.get_code_project(project_id, owner_id=owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    return record


@app.post("/api/projects/generate")
async def generate_code_project(
    request: Request,
    body: CodeProjectRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    await enforce_request_limit(owner_id, "code_generate", request)
    try:
        with usage.owner_context(owner_id):
            document = await project_engine.generate_project(body.prompt, body.stack)
    except project_engine.ProjectGenerationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return await asyncio.to_thread(storage.store_code_project, document, owner_id)


@app.post("/api/projects/import")
async def import_code_project_archive(
    request: Request,
    file: UploadFile = File(...),
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    await enforce_request_limit(owner_id, "project-import", request)
    source_name = Path((file.filename or "").replace("\\\\", "/")).name
    if Path(source_name).suffix.lower() != ".zip":
        await file.close()
        raise HTTPException(status_code=400, detail="Import a UNFOLD source-project .zip archive.")
    try:
        content = await file.read(project_import.MAX_ARCHIVE_BYTES + 1)
    finally:
        await file.close()
    if len(content) > project_import.MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="Project archive exceeds the 1 MB import limit.")
    try:
        document = project_import.parse_project_archive(content)
    except project_import.ProjectImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await asyncio.to_thread(storage.store_code_project, document, owner_id)


@app.get("/api/projects/{project_id}/environment-lock")
async def download_project_environment_lock(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> StreamingResponse:
    record = await asyncio.to_thread(storage.get_code_project, project_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    try:
        document = CodeProjectDocument(
            name=record["name"],
            summary=record["summary"],
            stack=record["stack"],
            files=record["files"],
        )
        source = json.dumps(
            {
                "name": document.name,
                "summary": document.summary,
                "stack": document.stack,
                "files": [file.model_dump(mode="json") for file in document.files],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        manifest, _ = build_manifest.create_build_manifest(
            project_id=project_id,
            project_version=int(record["version_number"]),
            source_json=source,
        )
    except (KeyError, TypeError, ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail="The saved project or its environment descriptor is invalid.",
        ) from exc

    environment = manifest.get("environment")
    if not isinstance(environment, dict) or not isinstance(environment.get("lock"), dict):
        raise HTTPException(
            status_code=409,
            detail="Add a valid unfold.project.toml descriptor before requesting an environment lock.",
        )
    lock = environment["lock"].get("document")
    if not isinstance(lock, dict):
        raise HTTPException(status_code=500, detail="The trusted environment lock could not be generated.")
    payload = (
        json.dumps(lock, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    semantic_digest = environment["lock"]["sha256"]
    archive_digest = hashlib.sha256(payload).hexdigest()
    return StreamingResponse(
        iter([payload]),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="unfold.environment.lock.json"',
            "X-UNFOLD-Environment-Lock-SHA256": semantic_digest,
            "X-UNFOLD-Environment-Lock-File-SHA256": archive_digest,
        },
    )


@app.post("/api/projects/{project_id}/build")
async def queue_build_job(
    project_id: str,
    request: Request,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not database.is_postgres_configured():
        raise HTTPException(
            status_code=503,
            detail="Build & Verify requires PostgreSQL. Configure DATABASE_URL before queueing builds.",
        )
    await enforce_request_limit(owner_id, "build", request)
    record = await asyncio.to_thread(storage.get_code_project, project_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    try:
        return await asyncio.to_thread(
            build_jobs.create_job,
            owner_id=owner_id,
            project_id=project_id,
            project=record,
        )
    except build_jobs.BuildQueueLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": "30"},
        ) from exc
    except (ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail="The saved source snapshot could not be validated for Build & Verify.",
        ) from exc


@app.get("/api/projects/{project_id}/builds")
async def list_project_builds(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not database.is_postgres_configured():
        raise HTTPException(
            status_code=503,
            detail="Build history requires PostgreSQL. Configure DATABASE_URL first.",
        )
    record = await asyncio.to_thread(storage.get_code_project, project_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    return {
        "items": await asyncio.to_thread(
            build_jobs.list_project_jobs, project_id, owner_id, 10
        )
    }


@app.get("/api/build-jobs/{job_id}")
async def get_build_job(
    job_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not database.is_postgres_configured():
        raise HTTPException(status_code=503, detail="Build status requires PostgreSQL.")
    record = await asyncio.to_thread(build_jobs.get_job, job_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Build job not found.")
    return record


@app.get("/api/build-jobs/{job_id}/download")
async def download_build_result_bundle(
    job_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> StreamingResponse:
    if not database.is_postgres_configured():
        raise HTTPException(status_code=503, detail="Build result downloads require PostgreSQL.")
    record = await asyncio.to_thread(build_jobs.get_job_bundle_record, job_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Build job not found.")
    if record["status"] in {"queued", "running"}:
        raise HTTPException(
            status_code=409,
            detail="The build result bundle is available only after the job finishes.",
        )
    try:
        archive = await asyncio.to_thread(build_bundle.build_build_result_bundle, record)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(
            status_code=409,
            detail="The saved build record failed export validation; no result bundle was created.",
        ) from exc
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(record["project_name"])).strip("-").lower() or "unfold-build"
    safe_job_id = re.sub(r"[^a-zA-Z0-9_-]+", "", str(record["id"]))[:36] or "result"
    archive_sha256 = hashlib.sha256(archive).hexdigest()
    return StreamingResponse(
        iter([archive]),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}-{safe_job_id}-build.zip"',
            "X-UNFOLD-Bundle-Format": "unfold.build-result.v1",
            "X-UNFOLD-Bundle-SHA256": archive_sha256,
        },
    )


@app.post("/api/build-jobs/{job_id}/cancel")
async def cancel_build_job(
    job_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not database.is_postgres_configured():
        raise HTTPException(status_code=503, detail="Build cancellation requires PostgreSQL.")
    record = await asyncio.to_thread(build_jobs.cancel_job, job_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Build job not found.")
    return record


# Community extension catalogue. Packages are declarative data and are never
# imported or executed as arbitrary Python modules.
@app.get("/api/extensions")
def list_extensions(owner_id: str = Depends(auth.current_owner_id)) -> dict:
    return {
        "items": extension_catalog.list_extensions(owner_id),
        "owned": extension_catalog.list_owned_extensions(owner_id),
        "installed": extension_catalog.list_installed(owner_id),
        "can_review": extension_catalog.is_reviewer(owner_id),
    }


@app.get("/api/extensions/review-queue")
def extension_review_queue(owner_id: str = Depends(auth.current_owner_id)) -> dict:
    if not extension_catalog.is_reviewer(owner_id):
        raise HTTPException(status_code=403, detail="Extension reviewer permission is required.")
    return {"items": extension_catalog.list_review_queue(owner_id)}


@app.post("/api/extensions")
def create_extension(
    body: ExtensionCreateRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    try:
        return extension_catalog.create_extension(owner_id, body.manifest)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/extensions/{extension_id}")
def delete_extension(
    extension_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not extension_catalog.delete_extension(extension_id, owner_id):
        raise HTTPException(status_code=404, detail="Only your draft or rejected extension can be deleted.")
    return {"deleted": True, "id": extension_id}


@app.post("/api/extensions/{extension_id}/submit")
def submit_extension(
    extension_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    result = extension_catalog.submit_extension(extension_id, owner_id)
    if result is None or result.get("status") != "submitted":
        raise HTTPException(status_code=409, detail="Only your draft or rejected extension can be submitted.")
    return result


@app.post("/api/extensions/{extension_id}/review")
def review_extension(
    extension_id: str,
    body: ExtensionReviewRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not extension_catalog.is_reviewer(owner_id):
        raise HTTPException(status_code=403, detail="Extension reviewer permission is required.")
    result = extension_catalog.review_extension(
        extension_id, owner_id, body.decision, body.note
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Submitted extension not found.")
    if result.get("status") not in {"published", "rejected"}:
        raise HTTPException(status_code=409, detail="Extension is not awaiting review.")
    return result


@app.post("/api/extensions/{extension_id}/install")
def install_extension(
    extension_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not extension_catalog.install_extension(extension_id, owner_id):
        raise HTTPException(status_code=404, detail="Published extension not found.")
    return {"installed": True, "id": extension_id}


@app.post("/api/extensions/{extension_id}/uninstall")
def uninstall_extension(
    extension_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not extension_catalog.uninstall_extension(extension_id, owner_id):
        raise HTTPException(status_code=404, detail="Installed extension not found.")
    return {"installed": False, "id": extension_id}


@app.post("/api/extensions/{extension_id}/evaluate")
def evaluate_extension_formula(
    extension_id: str,
    body: ExtensionFormulaRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    try:
        return extension_catalog.evaluate_formula(extension_id, owner_id, body.values)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/extensions/{extension_id}/instantiate")
def instantiate_extension_template(
    extension_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    try:
        return extension_catalog.instantiate_template(extension_id, owner_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/extensions/{extension_id}/run")
async def run_extension_command(
    extension_id: str,
    body: ExtensionCommandRequest,
    request: Request,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    extension = extension_catalog.get_usable_extension(extension_id, owner_id)
    if extension is None:
        raise HTTPException(status_code=404, detail="Installed extension not found.")
    manifest = extension["manifest"]
    if manifest["kind"] != "command" or manifest["payload"]["operation"] != "project.run_checks":
        raise HTTPException(status_code=422, detail="This extension does not use a supported runnable command.")
    project_id = body.inputs.get("project_id", "").strip()
    if not project_id or set(body.inputs) != {"project_id"}:
        raise HTTPException(status_code=422, detail="The project.run_checks command needs only a project_id input.")
    if not database.is_postgres_configured():
        raise HTTPException(status_code=503, detail="Command execution requires PostgreSQL and an active Build & Verify queue.")
    await enforce_request_limit(owner_id, "build", request)
    record = await asyncio.to_thread(storage.get_code_project, project_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    try:
        return await asyncio.to_thread(
            build_jobs.create_job,
            owner_id=owner_id,
            project_id=project_id,
            project=record,
        )
    except build_jobs.BuildQueueLimitExceeded as exc:
        raise HTTPException(status_code=429, detail=str(exc), headers={"Retry-After": "30"}) from exc
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail="The source project could not be queued.") from exc


@app.delete("/api/projects/{project_id}")
def delete_code_project(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if not storage.delete_code_project(project_id, owner_id=owner_id):
        raise HTTPException(status_code=404, detail="Code project not found.")
    return {"deleted": True, "id": project_id}


@app.get("/api/projects/{project_id}/download")
def download_code_project(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> StreamingResponse:
    record = storage.get_code_project(project_id, owner_id=owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    try:
        archive = build_project_archive(record)
    except ValidationError as exc:
        raise HTTPException(
            status_code=409,
            detail="The saved project no longer passes source validation, so no export was created.",
        ) from exc
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", record["name"]).strip("-").lower() or "unfold-project"
    return StreamingResponse(
        iter([archive]),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.zip"'},
    )


@app.post("/api/projects/{project_id}/refine")
async def refine_code_project(
    project_id: str,
    body: CodeProjectRefineRequest,
    request: Request,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    await enforce_request_limit(owner_id, "code_refine", request)
    record = await asyncio.to_thread(storage.get_code_project, project_id, owner_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    current = CodeProjectDocument(
        name=record["name"],
        summary=record["summary"],
        stack=record["stack"],
        files=record["files"],
    )
    try:
        with usage.owner_context(owner_id):
            document = await project_engine.refine_project(current, body.prompt)
    except project_engine.ProjectGenerationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    updated = await asyncio.to_thread(storage.update_code_project, project_id, document, owner_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Code project no longer exists.")
    return updated


@app.get("/api/projects/{project_id}/versions")
def list_code_project_versions(
    project_id: str,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if storage.get_code_project(project_id, owner_id=owner_id) is None:
        raise HTTPException(status_code=404, detail="Code project not found.")
    return {"items": storage.list_code_project_versions(project_id, owner_id=owner_id)}


@app.post("/api/projects/{project_id}/restore/{version_number}")
def restore_code_project_version(
    project_id: str,
    version_number: int,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if version_number < 1:
        raise HTTPException(status_code=422, detail="Version number must be positive.")
    restored = storage.restore_code_project_version(
        project_id,
        version_number,
        owner_id=owner_id,
    )
    if restored is None:
        raise HTTPException(status_code=404, detail="Code project or version not found.")
    return restored



class AgentProposalReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "reject"]
    note: str = Field(default="", max_length=500)


@app.get("/api/agents/status")
def agent_gateway_status() -> dict:
    """Expose only non-secret information about the MCP gateway configuration."""
    return {
        "enabled": AGENT_MCP_SERVER is not None,
        "transport": "MCP Streamable HTTP" if AGENT_MCP_SERVER is not None else None,
        "endpoint": "/mcp/" if AGENT_MCP_SERVER is not None else None,
        "capabilities": [
            "list_projects",
            "read_project",
            "list_installed_mechanics",
            "create_mechanic_draft",
            "submit_mechanic_draft",
            "propose_project_snapshot",
            "queue_project_checks",
            "read_build_status",
        ] if AGENT_MCP_SERVER is not None else [],
        "reason": None if AGENT_MCP_SERVER is not None else
            "Configure Supabase Auth and UNFOLD_MCP_RESOURCE_URL to enable remote agent access.",
    }


@app.get("/api/agent-proposals")
def list_agent_proposals(
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    try:
        return {"items": agent_proposals.list_proposals(owner_id)}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/agent-proposals/{proposal_id}/review")
def review_agent_proposal(
    proposal_id: str,
    body: AgentProposalReviewRequest,
    owner_id: str = Depends(auth.current_owner_id),
) -> dict:
    if body.decision not in {"accept", "reject"}:
        raise HTTPException(status_code=422, detail="Decision must be accept or reject.")
    if len(body.note) > 500:
        raise HTTPException(status_code=422, detail="Review note must be 500 characters or fewer.")
    try:
        result = agent_proposals.review_proposal(
            owner_id, proposal_id, body.decision, body.note
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Pending proposal not found.")
    return result


# Mount last so existing FastAPI routes win, while MCP discovery remains at the public root.
if AGENT_MCP_ASGI is not None:
    app.mount("/", AGENT_MCP_ASGI)
