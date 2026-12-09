"""Production deployment preflight for UNFOLD.

This command checks configuration and infrastructure without printing secrets or
sending billable model requests. It can optionally apply pending PostgreSQL
migrations as an explicit release step.
"""
import argparse
import os
import shutil
import subprocess
import sys

from app import auth, database


EXPECTED_TABLES = (
    "applications",
    "application_versions",
    "code_projects",
    "project_versions",
    "embedding_cache",
    "usage_events",
    "build_jobs",
    "extension_packages",
    "extension_installs",
    "schema_migrations",
)
EXPECTED_BUILD_JOB_COLUMNS = (
    "source_json",
    "evidence_json",
    "build_manifest_json",
    "build_manifest_sha256",
    "runner_profile",
    "runner_image_reference",
)


def _valid_docker_image_id(value: str) -> bool:
    return (
        isinstance(value, str)
        and value.startswith("sha256:")
        and len(value) == 71
        and all(character in "0123456789abcdef" for character in value[7:])
    )


class Preflight:
    def __init__(self, role: str, apply_migrations: bool, strict_warnings: bool):
        self.role = role
        self.apply_migrations = apply_migrations
        self.strict_warnings = strict_warnings
        self.results: list[tuple[str, str, str]] = []

    def add(self, status: str, name: str, message: str) -> None:
        self.results.append((status, name, message))
        print(f"{status}: {name}: {message}")

    def fail(self, name: str, message: str) -> None:
        self.add("FAIL", name, message)

    def warn(self, name: str, message: str) -> None:
        self.add("WARN", name, message)

    def passed(self, name: str, message: str) -> None:
        self.add("PASS", name, message)

    def run(self) -> int:
        if os.getenv("APP_ENV", "").strip().lower() not in {"production", "prod"}:
            self.fail("APP_ENV", "Set APP_ENV=production on the deployment host.")
            return self.finish()

        # The isolated worker uses PostgreSQL and Docker only. It must not
        # receive the API's Supabase Auth or model-provider credentials.
        if self.role in {"api", "both"}:
            try:
                auth.validate_configuration()
                self.passed("Supabase Auth configuration", "Required settings are present and the production URL uses HTTPS.")
            except Exception as exc:
                self.fail("Supabase Auth configuration", str(exc))

        try:
            database.validate_configuration()
            if not database.is_postgres_configured():
                raise RuntimeError("Production requires PostgreSQL; SQLite is not accepted.")
            database.check_connection()
            self.passed("PostgreSQL connection", "The API/worker can connect to the configured database.")
            self.check_schema()
        except Exception as exc:
            self.fail("PostgreSQL", str(exc))

        if self.role in {"api", "both"}:
            redis_url = os.getenv("REDIS_URL", "").strip()
            if redis_url:
                try:
                    import redis
                    client = redis.Redis.from_url(
                        redis_url,
                        socket_connect_timeout=4,
                        socket_timeout=4,
                        decode_responses=True,
                    )
                    client.ping()
                    client.close()
                    self.passed("Redis", "The configured shared rate-limit service responds to PING.")
                except Exception as exc:
                    self.fail("Redis", "The configured shared rate-limit service did not respond (" + exc.__class__.__name__ + ").")
            else:
                self.warn("Redis", "REDIS_URL is not configured; rate limits are process-local and are unsuitable for multi-instance production.")

            provider = os.getenv("LLM_PROVIDER", "hf_router").strip().lower()
            if provider in {"hf", "hf_router", "huggingface"} and not os.getenv("HF_TOKEN", "").strip():
                self.warn("Model access", "HF_TOKEN is not configured. This check does not call a model or verify provider billing.")
            elif provider in {"hf", "hf_router", "huggingface"}:
                self.passed("Model access configuration", "HF_TOKEN is present; live inference remains unverified and is not called.")
            elif provider in {"llama_cpp", "local"}:
                self.warn("Model access", "Local model mode selected; verify llama.cpp health separately. No inference request was sent.")
            else:
                self.warn("Model access", "A non-default model provider is selected; verify its health separately.")

        if self.role in {"worker", "both"}:
            self.check_worker()

        return self.finish()

    def check_schema(self) -> None:
        from app import db_migrations

        if self.apply_migrations:
            applied = db_migrations.apply_migrations()
            self.passed("PostgreSQL migrations", "Applied pending migrations: " + (", ".join(map(str, applied)) if applied else "none"))
        with database.connect_postgres() as connection:
            rows = connection.execute(
                "SELECT c.relname, c.relrowsecurity "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' "
                "AND c.relname IN (" + ",".join("'" + name + "'" for name in EXPECTED_TABLES) + ")"
            ).fetchall()
            versions = connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
            build_job_columns = connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'build_jobs'"
            ).fetchall()

        actual = {row["relname"]: bool(row["relrowsecurity"]) for row in rows}
        missing = sorted(set(EXPECTED_TABLES) - set(actual))
        if missing:
            raise RuntimeError("Missing application tables: " + ", ".join(missing))
        unprotected = sorted(name for name, enabled in actual.items() if not enabled)
        if unprotected:
            raise RuntimeError("Row Level Security is not enabled on: " + ", ".join(unprotected))
        with database.connect_postgres() as connection:
            table_grants = connection.execute(
                "SELECT grantee, table_name, privilege_type "
                "FROM information_schema.role_table_grants "
                "WHERE table_schema = 'public' "
                "AND grantee IN ('anon', 'authenticated', 'PUBLIC')"
            ).fetchall()
        if table_grants:
            raise RuntimeError(
                "Untrusted public roles still have table privileges in public schema; "
                "apply the public-access revocation migration."
            )
        actual_columns = {row["column_name"] for row in build_job_columns}
        missing_columns = sorted(set(EXPECTED_BUILD_JOB_COLUMNS) - actual_columns)
        if missing_columns:
            raise RuntimeError(
                "Build & Verify schema is missing required build_jobs columns: " + ", ".join(missing_columns)
            )
        applied_versions = {int(row["version"]) for row in versions}
        expected_versions = {
            int(path.name.split("_", 1)[0])
            for path in db_migrations.MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")
        }
        missing_versions = sorted(expected_versions - applied_versions)
        if missing_versions:
            raise RuntimeError(
                "Application migration ledger is missing checked-in versions: "
                + ", ".join(f"{version:03d}" for version in missing_versions)
            )
        self.passed(
            "Schema and RLS",
            "All expected tables and build manifest/evidence columns exist, RLS is enabled, and all checked-in migrations are recorded.",
        )

    def check_worker(self) -> None:
        docker_bin = shutil.which("docker")
        if not docker_bin:
            self.fail("Worker Docker", "Docker CLI was not found on PATH.")
            return
        try:
            subprocess.run(
                [docker_bin, "info"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=True,
            )
            from app.capabilities import RUNNER_PROFILES, runner_image
            for profile in RUNNER_PROFILES:
                image = runner_image(profile)
                inspected = subprocess.run(
                    [docker_bin, "image", "inspect", "--format", "{{.Id}}", image],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=10,
                    check=True,
                )
                image_id = (inspected.stdout or "").strip()
                if not _valid_docker_image_id(image_id):
                    raise RuntimeError(
                        f"Runner image for profile {profile!r} did not resolve to a valid local immutable Docker image ID."
                    )
            self.passed("Worker Docker", "Docker daemon responds and every trusted runner reference resolves locally to an immutable image ID; no image is pulled.")
        except (OSError, subprocess.SubprocessError) as exc:
            self.fail("Worker Docker", "Docker daemon or runner image check failed (" + exc.__class__.__name__ + ").")

    def finish(self) -> int:
        failures = sum(1 for status, _, _ in self.results if status == "FAIL")
        warnings = sum(1 for status, _, _ in self.results if status == "WARN")
        print(f"\nPreflight result: {failures} failure(s), {warnings} warning(s).")
        if failures or (warnings and self.strict_warnings):
            return 1
        print("Configuration checks passed. This is not proof of live authentication, email delivery, model inference, backups, or end-to-end builds.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check UNFOLD production infrastructure without exposing secrets.")
    parser.add_argument("--role", choices=("api", "worker", "both"), default="api")
    parser.add_argument("--apply-migrations", action="store_true", help="Apply pending checked-in PostgreSQL migrations.")
    parser.add_argument("--strict-warnings", action="store_true", help="Return a failing exit code when optional production services are not configured.")
    args = parser.parse_args()
    return Preflight(args.role, args.apply_migrations, args.strict_warnings).run()


if __name__ == "__main__":
    sys.exit(main())
