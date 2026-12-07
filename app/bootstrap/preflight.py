"""Fail-fast validation for runtime settings and application storage."""
from __future__ import annotations
import os, re, shutil, tempfile
from dataclasses import dataclass
from pathlib import Path
from app.core.result import Result, failure, success
_ALLOWED = {"development", "dev", "test", "testing", "staging", "production", "prod"}
_DESKTOP_TRUE = {"1", "true", "yes"}


def _environment_is_allowed(environment: str) -> bool:
    if environment in _ALLOWED:
        return True
    if environment != "desktop":
        return False
    if os.getenv("UNFOLD_DESKTOP_MODE", "").strip().lower() not in _DESKTOP_TRUE:
        return False
    try:
        port = int(os.getenv("UNFOLD_DESKTOP_PORT", ""))
    except ValueError:
        return False
    return 1024 <= port <= 65535
_INTEGER_SETTINGS = {"PORT": (1, 65535), "DB_POOL_MAX_SIZE": (2, 40), "UNFOLD_MONTHLY_MAX_REQUESTS": (0, 1000000), "UNFOLD_MONTHLY_MAX_TOKENS": (0, 10000000000), "UNFOLD_BUILD_TIMEOUT_SECONDS": (1, 3600)}
@dataclass(frozen=True, slots=True)
class PreflightCheck:
    name: str
    passed: bool
    message: str
@dataclass(frozen=True, slots=True)
class PreflightReport:
    environment: str
    data_directory: str
    free_bytes: int
    checks: tuple[PreflightCheck, ...]
def run_startup_preflight(data_directory: str | Path | None = None, *, minimum_free_bytes: int = 16 * 1024 * 1024) -> Result[PreflightReport]:
    checks: list[PreflightCheck] = []
    environment = os.getenv("APP_ENV", "development").strip().lower()
    environment_valid = _environment_is_allowed(environment)
    checks.append(PreflightCheck("APP_ENV", environment_valid, "Runtime environment is recognized." if environment_valid else "APP_ENV is not recognized or desktop mode is not configured."))
    for name, (minimum, maximum) in _INTEGER_SETTINGS.items():
        raw = os.getenv(name)
        if raw is None or not raw.strip(): continue
        try: value = int(raw); valid = minimum <= value <= maximum
        except ValueError: valid = False
        checks.append(PreflightCheck(name, valid, f"{name} is within its permitted range." if valid else f"{name} must be an integer from {minimum} to {maximum}."))
    key = os.getenv("ENCRYPTION_KEY", "").strip()
    if key:
        valid = bool(re.fullmatch(r"[0-9a-fA-F]{64}", key)) or len(key.encode("utf-8")) >= 32
        checks.append(PreflightCheck("ENCRYPTION_KEY", valid, "Configured key has sufficient length." if valid else "ENCRYPTION_KEY must contain at least 32 bytes or 64 hex characters."))
    configured = data_directory or os.getenv("UNFOLD_DATA_DIR", "data")
    try:
        directory = Path(configured).expanduser().resolve(); directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, name = tempfile.mkstemp(prefix=".unfold-preflight-", dir=directory)
        try: os.write(fd, b"unfold-preflight"); os.fsync(fd)
        finally: os.close(fd); Path(name).unlink(missing_ok=True)
        free_bytes = shutil.disk_usage(directory).free; enough = free_bytes >= max(0, int(minimum_free_bytes))
        checks.extend((PreflightCheck("data_directory", True, "Application data directory is writable."), PreflightCheck("disk_space", enough, "Application storage has sufficient free space." if enough else "Application storage is below the free-space threshold.")))
    except (OSError, ValueError, TypeError):
        directory = Path(configured).expanduser(); free_bytes = 0
        checks.append(PreflightCheck("data_directory", False, "Application data directory cannot be created or written."))
    report = PreflightReport(environment, str(directory), free_bytes, tuple(checks)); failed = [item for item in checks if not item.passed]
    if failed: return failure("STARTUP_PREFLIGHT_FAILED", "Startup preflight failed: " + "; ".join(x.name for x in failed), severity="critical", details={x.name: x.message for x in failed})
    return success(report)
