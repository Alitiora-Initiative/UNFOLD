"""Authentication and configuration tests for the MCP agent gateway."""
import asyncio

import pytest

from app import agent_gateway, auth


def test_supabase_token_verifier_maps_verified_subject_to_mcp_access_token(monkeypatch):
    def verify(token):
        assert token == "signed-test-token"
        return "owner-123"

    monkeypatch.setattr(auth, "verify_access_token", verify)
    verifier = agent_gateway.SupabaseTokenVerifier("https://unfold.example/mcp/")
    result = asyncio.run(verifier.verify_token("signed-test-token"))
    assert result is not None
    assert result.subject == "owner-123"
    assert result.resource == "https://unfold.example/mcp/"
    assert result.scopes == ["unfold:workspace"]
    assert result.token == "signed-test-token"


def test_invalid_supabase_session_is_rejected_by_mcp_verifier(monkeypatch):
    def reject(_token):
        raise auth.PyJWTError("invalid session")

    monkeypatch.setattr(auth, "verify_access_token", reject)
    verifier = agent_gateway.SupabaseTokenVerifier("https://unfold.example/mcp/")
    assert asyncio.run(verifier.verify_token("bad-token")) is None


def test_mcp_gateway_is_disabled_without_real_supabase_and_resource_url(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    monkeypatch.delenv("UNFOLD_MCP_RESOURCE_URL", raising=False)
    assert agent_gateway.build_server() is None


def test_mcp_gateway_rejects_http_resource_url(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    monkeypatch.setenv("UNFOLD_MCP_RESOURCE_URL", "http://unfold.example/mcp")
    with pytest.raises(RuntimeError, match="HTTPS"):
        agent_gateway.build_server()


def test_configured_mcp_gateway_builds_streamable_http_application(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    monkeypatch.setenv("UNFOLD_MCP_RESOURCE_URL", "https://unfold.example/mcp")
    built = agent_gateway.build_server()
    assert built is not None
    server, asgi_app = built
    assert server.name == "UNFOLD Agent Gateway"
    assert asgi_app is not None


def test_hosted_mcp_transport_is_disabled_in_desktop_mode(monkeypatch):
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    monkeypatch.setenv("UNFOLD_MCP_RESOURCE_URL", "https://unfold.example/mcp")
    assert agent_gateway.build_server() is None
