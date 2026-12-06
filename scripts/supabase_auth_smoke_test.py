"""Read-only verification of the configured Supabase Auth public settings.

This script never creates accounts, sends email, prints API keys, or returns
the settings payload. It is safe to run in normal CI and skips cleanly when
GitHub does not expose the organization secrets to this repository.
"""
import os
import sys
from urllib.parse import urlsplit

import httpx


def verify() -> int:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not url or not key:
        print("SKIP: SUPABASE_URL or SUPABASE_PUBLISHABLE_KEY is unavailable to this workflow.")
        return 0

    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        print("FAIL: SUPABASE_URL must be a clean HTTPS project origin.")
        return 1

    try:
        response = httpx.get(
            url + "/auth/v1/settings",
            headers={"apikey": key},
            timeout=httpx.Timeout(10.0, connect=4.0),
            follow_redirects=False,
        )
    except httpx.RequestError as exc:
        print("FAIL: Supabase Auth settings could not be reached (" + exc.__class__.__name__ + ").")
        return 1

    if response.status_code != 200:
        print("FAIL: Supabase Auth settings returned HTTP " + str(response.status_code) + ".")
        return 1

    try:
        payload = response.json()
    except ValueError:
        print("FAIL: Supabase Auth settings did not return JSON.")
        return 1

    if not isinstance(payload, dict) or not isinstance(payload.get("external"), dict):
        print("FAIL: Supabase Auth settings response has an unexpected shape.")
        return 1

    if payload["external"].get("email") is not True:
        print("FAIL: The Email provider is not enabled for this Supabase project.")
        return 1

    if payload.get("disable_signup") is True:
        print("FAIL: Supabase Auth has account sign-ups disabled.")
        return 1

    if payload.get("mailer_autoconfirm") is True:
        print("FAIL: Email is enabled, but automatic confirmation is on. Disable email auto-confirm for verified accounts.")
        return 1

    print("PASS: Supabase Email Auth is enabled, sign-ups are allowed, and email confirmation is required.")

    print("NOTE: This is a read-only provider-settings check, not a real signup, SMTP delivery, or JWT test.")
    return 0


if __name__ == "__main__":
    sys.exit(verify())
