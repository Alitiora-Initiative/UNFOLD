# UNFOLD Agent Gateway

## Purpose

UNFOLD exposes an authenticated Model Context Protocol (MCP) Streamable HTTP endpoint so compatible agent clients can inspect an owner's Code Studio projects, inspect installed declarative mechanics, submit source proposals and queue isolated verification.

This is an integration surface, not unrestricted access to the host operating system or production Git repository.

## Enablement

The gateway is mounted at `/mcp/` only when all three settings are present:

- `SUPABASE_URL`: the dedicated UNFOLD Supabase project URL
- `SUPABASE_PUBLISHABLE_KEY`: its public/publishable key
- `UNFOLD_MCP_RESOURCE_URL`: the exact public HTTPS MCP resource URL, including the `/mcp/` path

The resource URL is mandatory. The application does not guess its public hostname. MCP host and origin checks are derived from this configured URL. The server uses the existing Supabase JWT verifier and advertises the Supabase Auth issuer as the authorization server. Each tool call derives its owner from the verified token subject; a model-supplied owner ID is never trusted.

A configured resource URL must match the URL clients use. Set TLS at the public edge and forward the original public Host header. Do not disable DNS-rebinding protection to make a misconfigured deployment work.

## Available tools

| Tool | Access |
|---|---|
| `list_projects` | List the authenticated owner's projects |
| `read_project` | Read one owned project and its validated source files |
| `list_installed_mechanics` | Read mechanics installed by that owner |
| `create_mechanic_draft` | Create a validated, non-executable mechanic draft |
| `submit_mechanic_draft` | Submit an owned draft for maintainer review |
| `propose_project_snapshot` | Submit a complete candidate project snapshot |
| `queue_project_checks` | Queue the current source for the isolated offline verifier |
| `read_build_status` | Read a build result belonging to the caller |

The `agent_id` supplied with a source proposal is an attribution label supplied by the client, not cryptographic proof of which model or vendor ran it.

## Write and approval model

Agents do not receive direct mutation access to a saved project. A source proposal records:

- The owning account and project
- The exact base project version
- The self-reported agent label
- A bounded change summary
- A fully validated candidate source snapshot

The owner reviews proposals at `GET /api/agent-proposals` and accepts or rejects one with `POST /api/agent-proposals/{proposal_id}/review`. Acceptance locks the project row, verifies the base version has not changed, and creates a new immutable project version in the same PostgreSQL transaction as the proposal decision. A stale proposal cannot overwrite a newer version.

Mechanic drafts use the existing declarative extension validator and reviewer workflow. They are data, not executable Python modules. Submitting a draft does not publish or run it.

## Agent client connection

Use the MCP Streamable HTTP endpoint `https://YOUR-UNFOLD-HOST/mcp/` in an MCP client that supports remote Streamable HTTP servers. Authenticate using a short-lived Supabase access token through the client's bearer-token configuration. Automatic OAuth discovery and sign-in interoperability with each client have not yet been verified.

Never paste a Supabase refresh token, service-role key, GitHub personal access token, HF token or database URL into a model prompt. Do not connect agents you do not trust to a session that can read private project source. Use a dedicated UNFOLD account for agent experimentation.

Claude Code, Cursor, Codex and other compatible clients can use the standard MCP transport, but each product's remote-server configuration and OAuth support must be verified separately. The gateway does not claim that every product is already connected or authenticated.

## Current boundary and remaining work

- MCP exposes the authenticated user's Code Studio projects and installed mechanics, not every file on the UNFOLD production host.
- There is no GitHub App installation yet. Agents cannot write directly to the UNFOLD core repository through this gateway.
- The current MCP bearer is a Supabase user session; per-agent revocable credentials, scoped tokens and cryptographic agent identity are still required before broad multi-agent rollout.
- Agents can queue the existing constrained Build & Verify job, not open an unrestricted shell.
- The terminal, GitHub branch writer, signed commits, automated safety-gate orchestration and automatic PR creation are subsequent delivery gates.
- A proposal is not automatically accepted, merged or deployed.

## Security requirements

- Require HTTPS for the public resource URL.
- Keep Supabase JWT verification enabled; production auth cannot be disabled.
- Never accept owner IDs from tool arguments.
- Keep source reads owner-scoped and candidate source schema-validated.
- Store proposals only in PostgreSQL; fail closed if the durable backend is unavailable.
- Keep RLS enabled and revoke direct public/anon/authenticated SQL access to proposal tables.
- Never execute generated code in the FastAPI process.
- Preserve human approval and immutable project versions.
