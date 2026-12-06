"""MCP gateway for authenticated AI-agent access to UNFOLD workspaces.

The gateway is mounted only when Supabase and UNFOLD_MCP_RESOURCE_URL are
configured. All tools derive owner identity from a verified Supabase JWT.
"""
from __future__ import annotations

import asyncio
import os
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings

from app import auth, build_jobs, database, extensions, storage
from app.agent_proposals import create_proposal


class SupabaseTokenVerifier(TokenVerifier):
    """Verify MCP bearer tokens with UNFOLD's existing Supabase JWT verifier."""

    def __init__(self, resource_url: str):
        self.resource_url = resource_url

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            owner_id = await asyncio.to_thread(auth.verify_access_token, token)
        except auth.PyJWTError:
            return None
        return AccessToken(
            token=token,
            client_id="unfold-supabase-session",
            scopes=["unfold:workspace"],
            resource=self.resource_url,
            subject=owner_id,
        )


def _owner_id() -> str:
    token = get_access_token()
    if token is None or not isinstance(token.subject, str) or not token.subject:
        raise PermissionError("A verified UNFOLD account session is required.")
    return token.subject


def build_server() -> tuple[MCPServer, object] | None:
    # The desktop build uses its native local API bridge. Do not accidentally
    # expose the hosted remote MCP transport on a user's loopback listener.
    if os.getenv("UNFOLD_DESKTOP_MODE", "").strip().lower() in {"1", "true", "yes"}:
        return None

    supabase_url, publishable_key = auth.supabase_settings()
    resource_url = os.getenv("UNFOLD_MCP_RESOURCE_URL", "").strip()
    if not supabase_url or not publishable_key or not resource_url:
        return None

    parsed_resource = urlsplit(resource_url)
    parsed_issuer = urlsplit(supabase_url)
    if (
        parsed_resource.scheme != "https"
        or not parsed_resource.hostname
        or parsed_resource.username
        or parsed_resource.password
        or parsed_resource.query
        or parsed_resource.fragment
        or not parsed_issuer.hostname
    ):
        raise RuntimeError("UNFOLD_MCP_RESOURCE_URL must be a clean HTTPS endpoint URL.")

    issuer_url = supabase_url.rstrip("/") + "/auth/v1"
    resource_host = parsed_resource.netloc
    origin = f"{parsed_resource.scheme}://{resource_host}"
    server = MCPServer(
        "UNFOLD Agent Gateway",
        instructions=(
            "UNFOLD provides owner-scoped project source and declarative mechanics. "
            "Read tools never expose another account's data. Source changes must be "
            "submitted as proposals; only the owner can accept a proposal. Build checks "
            "run in UNFOLD's isolated offline verifier, not in the API process. "
            "Never request, reveal, or store user secrets."
        ),
        token_verifier=SupabaseTokenVerifier(resource_url),
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(issuer_url),
            resource_server_url=AnyHttpUrl(resource_url),
            required_scopes=["unfold:workspace"],
            validate_token_resource=True,
        ),
    )

    @server.tool()
    def list_projects() -> list[dict]:
        """List only the authenticated owner's UNFOLD code projects."""
        owner = _owner_id()
        return storage.list_code_projects(owner)

    @server.tool()
    def read_project(project_id: str) -> dict:
        """Read all validated source files and metadata for one owned project."""
        owner = _owner_id()
        record = storage.get_code_project(project_id, owner_id=owner)
        if record is None:
            raise LookupError("Project not found.")
        return record

    @server.tool()
    def list_installed_mechanics() -> list[dict]:
        """Read declarative mechanics installed by the authenticated owner."""
        owner = _owner_id()
        return [
            {
                "id": item["id"],
                "name": item["name"],
                "version": item["version"],
                "digest": item["digest"],
                "manifest": item["manifest"],
            }
            for item in extensions.list_installed(owner)
            if item.get("kind") == "mechanic"
        ]

    @server.tool()
    def create_mechanic_draft(manifest_json: str) -> dict:
        """Create a validated, non-executable mechanic draft for owner review."""
        import json

        owner = _owner_id()
        if len(manifest_json) > 24_000:
            raise ValueError("Mechanic manifest exceeds 24 KB.")
        try:
            manifest = json.loads(manifest_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Mechanic manifest must be valid JSON.") from exc
        if not isinstance(manifest, dict) or manifest.get("kind") != "mechanic":
            raise ValueError("Only declarative mechanic manifests are accepted.")
        return extensions.create_extension(owner, manifest)

    @server.tool()
    def submit_mechanic_draft(extension_id: str) -> dict:
        """Submit an owned mechanic draft to the existing maintainer review queue."""
        owner = _owner_id()
        existing = extensions.get_extension(extension_id, owner)
        if existing is None or existing.get("kind") != "mechanic":
            raise LookupError("An owned mechanic draft was not found.")
        result = extensions.submit_extension(extension_id, owner)
        if result is None:
            raise LookupError("An owned draft or rejected mechanic was not found.")
        return result

    @server.tool()
    def propose_project_snapshot(
        project_id: str,
        base_version: int,
        agent_id: str,
        summary: str,
        files_json: str,
    ) -> dict:
        """Submit a complete candidate source snapshot. It never overwrites the live project."""
        import json

        owner = _owner_id()
        if len(files_json) > 260_000:
            raise ValueError("Candidate source snapshot exceeds 260 KB.")
        try:
            files = json.loads(files_json)
        except json.JSONDecodeError as exc:
            raise ValueError("files_json must be a JSON array of project files.") from exc
        if not isinstance(files, list):
            raise ValueError("files_json must contain a JSON array.")
        return create_proposal(
            owner, project_id, base_version, agent_id, summary, files
        )

    @server.tool()
    def queue_project_checks(project_id: str) -> dict:
        """Queue the owner's current source snapshot for isolated offline Build & Verify."""
        owner = _owner_id()
        if not database.is_postgres_configured():
            raise RuntimeError("Build checks require the shared PostgreSQL queue.")
        record = storage.get_code_project(project_id, owner_id=owner)
        if record is None:
            raise LookupError("Project not found.")
        return build_jobs.create_job(owner_id=owner, project_id=project_id, project=record)

    @server.tool()
    def read_build_status(job_id: str) -> dict:
        """Read a build job only when it belongs to the authenticated owner."""
        owner = _owner_id()
        if not database.is_postgres_configured():
            raise RuntimeError("Build status requires the shared PostgreSQL backend.")
        record = build_jobs.get_job(job_id, owner)
        if record is None:
            raise LookupError("Build job not found.")
        return record

    security = TransportSecuritySettings(
        allowed_hosts=[resource_host, f"{parsed_resource.hostname}:*"],
        allowed_origins=[origin],
    )
    asgi_app = server.streamable_http_app(
        json_response=True,
        transport_security=security,
    )
    return server, asgi_app
