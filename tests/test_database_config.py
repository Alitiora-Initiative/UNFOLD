from app import database


def test_database_defaults_to_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    assert database.is_postgres_configured() is False
    assert database.backend_name() == "sqlite"
    database.validate_configuration()


def test_database_selects_postgres_when_url_is_configured(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://unfold:secret@example.test:5432/unfold?sslmode=require")
    assert database.is_postgres_configured() is True
    assert database.backend_name() == "postgresql"


def test_unsupported_database_url_fails_instead_of_silently_using_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "mysql://localhost/unfold")
    try:
        database.is_postgres_configured()
        assert False, "unsupported database URL must fail"
    except RuntimeError as exc:
        assert "postgres://" in str(exc)


def test_production_requires_postgres(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    try:
        database.validate_configuration()
        assert False, "production must not start against an ephemeral SQLite file"
    except RuntimeError as exc:
        assert "DATABASE_URL" in str(exc)


def test_production_postgres_requires_tls(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@example.test:5432/unfold")
    try:
        database.validate_configuration()
        assert False, "remote production Postgres must require TLS"
    except RuntimeError as exc:
        assert "sslmode" in str(exc).lower()


def test_production_postgres_accepts_tls_required_url(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@example.test:5432/unfold?sslmode=require")
    database.validate_configuration()
