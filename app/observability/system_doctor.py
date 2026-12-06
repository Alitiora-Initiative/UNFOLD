"""Composable self-diagnostics with a machine-readable health scorecard."""
from __future__ import annotations
import json, logging, os, shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable
from app.core.result import Failure, Success, Result, failure, success

_LOGGER = logging.getLogger("unfold.doctor")
HealthCheck = Callable[[], Result[bool] | bool]

@dataclass(frozen=True, slots=True)
class HealthCheckResult:
    name: str
    healthy: bool
    message: str

@dataclass(frozen=True, slots=True)
class SystemHealthReport:
    score: int
    healthy: bool
    checks: tuple[HealthCheckResult, ...]

class SystemDoctorRunner:
    def __init__(self) -> None: self._checks: dict[str, HealthCheck] = {}

    def register(self, name: str, check: HealthCheck) -> Result[str]:
        if not name or len(name) > 80 or not callable(check):
            return failure("INVALID_HEALTH_CHECK", "A health check requires a name and callable.")
        if name in self._checks: return failure("DUPLICATE_HEALTH_CHECK", "Health check is already registered.")
        self._checks[name] = check; return success(name)

    def run(self) -> SystemHealthReport:
        results = []
        for name, check in sorted(self._checks.items()):
            try:
                outcome = check()
                if isinstance(outcome, Failure): results.append(HealthCheckResult(name, False, outcome.error.code))
                elif isinstance(outcome, Success): results.append(HealthCheckResult(name, bool(outcome.value), "Healthy." if outcome.value else "Check returned unhealthy."))
                else: results.append(HealthCheckResult(name, bool(outcome), "Healthy." if outcome else "Check returned unhealthy."))
            except Exception as exc:
                results.append(HealthCheckResult(name, False, type(exc).__name__))
                _LOGGER.exception("System doctor check failed", extra={"unfold_fields": {"check": name}})
        score = 100 if not results else round(100 * sum(item.healthy for item in results) / len(results))
        return SystemHealthReport(score, bool(results) and all(item.healthy for item in results), tuple(results))

def build_default_doctor() -> SystemDoctorRunner:
    runner = SystemDoctorRunner(); data_dir = Path(os.getenv("UNFOLD_DATA_DIR", "data")).expanduser()
    def storage_check() -> bool:
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        return os.access(data_dir, os.W_OK) and shutil.disk_usage(data_dir).free >= 16 * 1024 * 1024
    def database_check() -> Result[bool]:
        try:
            from app import database
            database.check_connection(); return success(True)
        except Exception as exc:
            return failure("DATABASE_UNAVAILABLE", "Configured database did not pass health check.",
                           details={"exception_type": type(exc).__name__})
    runner.register("application-storage", storage_check); runner.register("database", database_check)
    return runner

def main() -> int:
    report = build_default_doctor().run()
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 0 if report.healthy else 1

if __name__ == "__main__": raise SystemExit(main())
