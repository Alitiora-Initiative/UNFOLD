"""Supabase JWT verification and request-level tenant identity for UNFOLD."""
from functools import lru_cache
import os
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError, PyJWTError


TRUTHY = {"1", "true", "yes", "on"}


def _enabled(value: str | None) -> bool:
    return bool(value and value.strip().lower() in TRUTHY)


def auth_required() -> bool:
    # A production deploy must never be switched into shared/local mode by an
    # accidental AUTH_REQUIRED=false environment setting.
    if os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}:
        return True
    configured = os.getenv("AUTH_REQUIRED")
    return _enabled(configured) if configured is not None else False


def supabase_settings() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    return url, key


def public_auth_config() -> dict:
    url, key = supabase_settings()
    return {
        "provider": "supabase" if url and key else None,
        "required": auth_required(),
        "configured": bool(url and key),
        "supabase_url": url or None,
        "publishable_key": key or None,
    }



def validate_configuration() -> None:
    """Fail application startup when required authentication settings are unsafe."""
    if not auth_required():
        return

    supabase_url, publishable_key = supabase_settings()
    if not supabase_url or not publishable_key:
        raise RuntimeError(
            "Authentication is required but SUPABASE_URL and "
            "SUPABASE_PUBLISHABLE_KEY must both be configured."
        )

    parsed = urlsplit(supabase_url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise RuntimeError(
            "SUPABASE_URL must be a clean absolute HTTP(S) project URL."
        )

    production = os.getenv("APP_ENV", "development").strip().lower() in {
        "production", "prod"
    }
    if production and parsed.scheme != "https":
        raise RuntimeError("Production Supabase authentication requires HTTPS.")


@lru_cache(maxsize=8)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(
        jwks_url,
        cache_jwk_set=True,
        lifespan=300,
        timeout=5,
    )


def _verify_with_supabase_auth_server(
    token: str,
    issuer: str,
    publishable_key: str,
) -> str:
    """Ask Supabase Auth to verify legacy HS256 tokens that have no JWKS key."""
    try:
        response = httpx.get(
            issuer + "/user",
            headers={
                "apikey": publishable_key,
                "Authorization": "Bearer " + token,
            },
            timeout=httpx.Timeout(5.0, connect=2.0),
        )
    except httpx.RequestError as exc:
        raise RuntimeError("Supabase Auth could not be reached to verify this session.") from exc

    if response.status_code in {401, 403}:
        raise PyJWTError("Supabase Auth rejected the access token.")
    try:
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError("Supabase Auth returned an invalid token-verification response.") from exc

    user = payload.get("user") if isinstance(payload, dict) and isinstance(payload.get("user"), dict) else payload
    if not isinstance(user, dict):
        raise PyJWTError("Supabase Auth did not return a user identity.")
    if user.get("role") not in {None, "authenticated"}:
        raise PyJWTError("The token does not represent an authenticated user.")
    if user.get("aud") not in {None, "authenticated"}:
        raise PyJWTError("The token has an invalid audience.")
    subject = user.get("id")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 128:
        raise PyJWTError("Supabase Auth returned no valid user identity.")
    return subject


def verify_access_token(token: str) -> str:
    """Verify a Supabase access token and return its immutable subject UUID."""
    supabase_url, publishable_key = supabase_settings()
    if not supabase_url or not publishable_key:
        raise RuntimeError("Supabase Auth is required but not configured.")

    parsed = urlsplit(supabase_url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise RuntimeError("SUPABASE_URL must be a clean absolute HTTP(S) project URL.")
    if (
        os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}
        and parsed.scheme != "https"
    ):
        raise RuntimeError("Production Supabase authentication requires HTTPS.")

    issuer = supabase_url + "/auth/v1"
    jwks_url = issuer + "/.well-known/jwks.json"
    try:
        header = jwt.get_unverified_header(token)
    except PyJWTError:
        raise
    algorithm = header.get("alg")
    if algorithm == "HS256":
        # Supabase recommends server-side Auth verification for legacy projects
        # using the shared JWT secret. Never attempt to verify HS256 with the
        # public JWKS or expose the shared signing secret to this application.
        return _verify_with_supabase_auth_server(token, issuer, publishable_key)
    if algorithm not in {"ES256", "RS256", "EdDSA"}:
        raise PyJWTError("The Supabase access token uses an unsupported algorithm.")

    try:
        signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token)
    except PyJWKClientError:
        # Supports legacy signing configurations and temporary key-set
        # publication gaps without trusting the unverified token itself.
        return _verify_with_supabase_auth_server(token, issuer, publishable_key)

    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=["ES256", "RS256", "EdDSA"],
        audience="authenticated",
        issuer=issuer,
        leeway=30,
        options={"require": ["exp", "sub", "iss", "aud"]},
    )

    subject = claims.get("sub")
    if claims.get("role") != "authenticated":
        raise PyJWTError("The token does not represent an authenticated user.")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 128:
        raise PyJWTError("The access token has no valid user subject.")
    return subject


def current_owner_id(authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency used by every user-owned data endpoint."""
    if not auth_required():
        return "local"

    supabase_url, publishable_key = supabase_settings()
    if not supabase_url or not publishable_key:
        raise HTTPException(
            status_code=503,
            detail="Authentication is required but Supabase is not configured on this server.",
        )

    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Sign in is required to access this resource.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verify_access_token(token.strip())
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="The authentication verification service is temporarily unavailable.",
            headers={"Retry-After": "5"},
        ) from exc
    except (PyJWTError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Your session is invalid or expired. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
