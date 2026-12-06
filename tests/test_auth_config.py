from app import auth


def test_auth_is_optional_for_local_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    auth.validate_configuration()


def test_production_requires_supabase_auth_configuration(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    try:
        auth.validate_configuration()
        assert False, "production must fail closed without Supabase Auth"
    except RuntimeError as exc:
        assert "SUPABASE_URL" in str(exc)


def test_production_rejects_http_supabase_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "http://project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    try:
        auth.validate_configuration()
        assert False, "production Supabase URL must use HTTPS"
    except RuntimeError as exc:
        assert "HTTPS" in str(exc)


def test_production_accepts_valid_https_supabase_configuration(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    auth.validate_configuration()


def test_auth_rejects_supabase_url_with_userinfo(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://user:pass@project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    try:
        auth.validate_configuration()
        assert False, "Supabase URL userinfo is not allowed"
    except RuntimeError as exc:
        assert "clean absolute" in str(exc)
