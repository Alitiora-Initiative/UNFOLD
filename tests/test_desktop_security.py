import pytest

from app.desktop_security import request_is_authorized, validate_desktop_configuration


TOKEN = "a" * 64


def test_desktop_request_accepts_matching_loopback_host_origin_and_token():
    assert request_is_authorized(
        host="127.0.0.1:43127",
        origin="http://127.0.0.1:43127",
        token=TOKEN,
        expected_port="43127",
        expected_token=TOKEN,
    )


@pytest.mark.parametrize(
    "host,origin,token",
    [
        ("localhost:43127", "http://127.0.0.1:43127", TOKEN),
        ("127.0.0.1:43127", "https://127.0.0.1:43127", TOKEN),
        ("127.0.0.1:43127", "http://evil.example", TOKEN),
        ("127.0.0.1:43127", "http://127.0.0.1:43127", "b" * 64),
        ("127.0.0.1:43128", "http://127.0.0.1:43127", TOKEN),
        (None, "http://127.0.0.1:43127", TOKEN),
    ],
)
def test_desktop_request_rejects_invalid_host_origin_or_token(host, origin, token):
    assert not request_is_authorized(
        host=host,
        origin=origin,
        token=token,
        expected_port="43127",
        expected_token=TOKEN,
    )


def test_desktop_configuration_requires_random_token(monkeypatch):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", TOKEN)
    assert validate_desktop_configuration() == ("43127", TOKEN)


@pytest.mark.parametrize("token", ["", "short", "g" * 64])
def test_desktop_configuration_fails_closed_for_invalid_token(monkeypatch, token):
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", token)
    with pytest.raises(RuntimeError):
        validate_desktop_configuration()


def _desktop_client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import storage
    from app.main import app

    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "desktop-test.sqlite3")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    monkeypatch.delenv("UNFOLD_MCP_RESOURCE_URL", raising=False)
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", TOKEN)
    return TestClient(app, base_url="http://127.0.0.1:43127")


def test_desktop_api_middleware_rejects_missing_local_token(monkeypatch, tmp_path):
    with _desktop_client(monkeypatch, tmp_path) as client:
        response = client.get("/api/config")
    assert response.status_code == 403


def test_desktop_api_middleware_accepts_native_host_token(monkeypatch, tmp_path):
    with _desktop_client(monkeypatch, tmp_path) as client:
        response = client.get("/api/config", headers={"X-UNFOLD-Local-Token": TOKEN})
    assert response.status_code == 200


def test_desktop_api_middleware_rejects_cross_origin_requests(monkeypatch, tmp_path):
    with _desktop_client(monkeypatch, tmp_path) as client:
        response = client.get(
            "/api/config",
            headers={
                "X-UNFOLD-Local-Token": TOKEN,
                "Origin": "http://attacker.invalid",
            },
        )
    assert response.status_code == 403


def test_desktop_readiness_probe_is_available_before_webview_bootstrap(monkeypatch, tmp_path):
    with _desktop_client(monkeypatch, tmp_path) as client:
        response = client.get("/api/ready")
    assert response.status_code == 200


def test_desktop_readiness_proof_is_hmac_bound_to_challenge(monkeypatch):
    import hashlib
    import hmac
    from app.desktop_security import desktop_readiness_proof

    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")
    monkeypatch.setenv("UNFOLD_DESKTOP_PORT", "43127")
    monkeypatch.setenv("UNFOLD_LOCAL_AUTH_TOKEN", TOKEN)
    challenge = "b" * 64
    expected = hmac.new(TOKEN.encode(), challenge.encode(), hashlib.sha256).hexdigest()
    assert desktop_readiness_proof(challenge) == expected
    assert desktop_readiness_proof("c" * 64) != expected


def test_desktop_handshake_route_is_not_published_in_the_public_openapi_schema():
    from app.main import app

    assert "/api/desktop/handshake" not in app.openapi()["paths"]


def test_desktop_handshake_endpoint_returns_proof_without_exposing_launch_secret(monkeypatch, tmp_path):
    challenge = "b" * 64
    with _desktop_client(monkeypatch, tmp_path) as client:
        response = client.get(
            "/api/desktop/handshake",
            headers={"X-UNFOLD-Desktop-Challenge": challenge},
        )
    assert response.status_code == 200
    assert response.json()["proof"] != TOKEN
    assert len(response.json()["proof"]) == 64


def test_desktop_handshake_endpoint_rejects_invalid_host_origin_and_challenge(monkeypatch, tmp_path):
    with _desktop_client(monkeypatch, tmp_path) as client:
        bad_origin = client.get(
            "/api/desktop/handshake",
            headers={
                "X-UNFOLD-Desktop-Challenge": "b" * 64,
                "Origin": "http://attacker.invalid",
            },
        )
        bad_host = client.get(
            "/api/desktop/handshake",
            headers={
                "X-UNFOLD-Desktop-Challenge": "b" * 64,
                "Host": "127.0.0.1:43128",
            },
        )
        bad_challenge = client.get(
            "/api/desktop/handshake",
            headers={"X-UNFOLD-Desktop-Challenge": "not-a-nonce"},
        )
    assert bad_origin.status_code == 403
    assert bad_host.status_code == 403
    assert bad_challenge.status_code == 400

