"""Apply checked-in PostgreSQL migrations for a deployment release."""
from app import database, db_migrations


def main() -> int:
    if not database.is_postgres_configured():
        raise SystemExit("DATABASE_URL must be set to a PostgreSQL connection URL.")
    applied = db_migrations.apply_migrations()
    if applied:
        print("Applied PostgreSQL migrations:", ", ".join(map(str, applied)))
    else:
        print("PostgreSQL schema is already up to date.")
    database.close_postgres_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
