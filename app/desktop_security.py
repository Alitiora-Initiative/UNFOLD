"""Request authentication for the single-user desktop local API."""
from __future__ import annotations

import hashlib
import hmac
import os
import re


_TOKEN_RE = re.compile(r"^[0-9a-f]{64}$")
_CHALLENGE_RE = re.compile(r"^[0-9a-f]{64}$")


def desktop_mode_enabled() -> bool:
    return os.getenv("UNFOLD_DESKTOP_MODE", "").strip().lower() in {"1", "true", "yes"}


def validate_desktop_configuration() -> tuple[str, str]:
    """Return the configured port and launch-scoped secret or fail closed."""
    port = os.getenv("UNFOLD_DESKTOP_PORT", "").strip()
    token = os.getenv("UNFOLD_LOCAL_AUTH_TOKEN", "").strip()
    if not port.isdigit() or not 1024 <= int(port) <= 65535:
        raise RuntimeError("Desktop mode requires a valid UNFOLD_DESKTOP_PORT.")
    if not _TOKEN_RE.fullmatch(token):
        raise RuntimeError("Desktop mode requires a 256-bit launch-scoped local API token.")
    return port, token


def desktop_readiness_proof(challenge: str) -> str:
    """Return a nonce-bound proof without disclosing the desktop launch secret."""
    if not desktop_mode_enabled():
        raise RuntimeError("The desktop readiness handshake is only available in desktop mode.")
    if not _CHALLENGE_RE.fullmatch(challenge):
        raise ValueError("The desktop readiness challenge must be 256-bit lowercase hex.")
    _port, token = validate_desktop_configuration()
    return hmac.new(
        token.encode("ascii"),
        challenge.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def request_is_authorized(*, host: str | None, origin: str | None, token: str | None,
                          expected_port: str, expected_token: str) -> bool:
    """Authenticate local API calls and reject host/origin confusion."""
    expected_host = f"127.0.0.1:{expected_port}"
    expected_origin = f"http://{expected_host}"
    if not host or host.lower() != expected_host:
        return False
    if origin is not None and origin.rstrip("/") != expected_origin:
        return False
    if not token or len(token) != len(expected_token):
        return False
    return hmac.compare_digest(token, expected_token)
