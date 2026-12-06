import httpx

from scripts import supabase_auth_smoke_test


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {
            "external": {"email": True},
            "disable_signup": False,
            "mailer_autoconfirm": False,
        }

    def json(self):
        return self._payload


def test_supabase_auth_check_skips_when_secrets_are_not_available(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)

    assert supabase_auth_smoke_test.verify() == 0
    assert "SKIP" in capsys.readouterr().out


def test_supabase_auth_check_uses_publishable_key_without_printing_it(monkeypatch, capsys):
    calls = {}
    key = "sb_publishable_test_key_never_print"

    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    def fake_get(url, headers, timeout, follow_redirects):
        calls.update(url=url, headers=headers, timeout=timeout, follow_redirects=follow_redirects)
        return FakeResponse()

    monkeypatch.setattr(supabase_auth_smoke_test.httpx, "get", fake_get)
    assert supabase_auth_smoke_test.verify() == 0
    output = capsys.readouterr().out
    assert "PASS" in output
    assert key not in output
    assert calls["url"] == "https://unfold-test.supabase.co/auth/v1/settings"
    assert calls["headers"]["apikey"] == key
    assert calls["follow_redirects"] is False


def test_supabase_auth_check_fails_when_email_provider_is_disabled(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(
        supabase_auth_smoke_test.httpx,
        "get",
        lambda *_args, **_kwargs: FakeResponse(payload={"external": {"email": False}}),
    )

    assert supabase_auth_smoke_test.verify() == 1
    assert "Email provider is not enabled" in capsys.readouterr().out


def test_supabase_auth_check_rejects_non_https_url(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_URL", "http://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    assert supabase_auth_smoke_test.verify() == 1
    assert "HTTPS" in capsys.readouterr().out


def test_supabase_auth_check_fails_on_http_errors_without_echoing_body(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    monkeypatch.setattr(
        supabase_auth_smoke_test.httpx,
        "get",
        lambda *_args, **_kwargs: FakeResponse(status_code=401),
    )
    assert supabase_auth_smoke_test.verify() == 1
    assert "HTTP 401" in capsys.readouterr().out


def test_supabase_auth_check_fails_when_email_auto_confirm_is_on(monkeypatch, capsys):
    monkeypatch.setenv("SUPABASE_URL", "https://unfold-test.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setattr(
        supabase_auth_smoke_test.httpx,
        "get",
        lambda *_args, **_kwargs: FakeResponse(payload={
            "external": {"email": True},
            "disable_signup": False,
            "mailer_autoconfirm": True,
        }),
    )

    assert supabase_auth_smoke_test.verify() == 1
    assert "automatic confirmation is on" in capsys.readouterr().out
