"""Bounded in-memory flight recorder and atomic forensic report writer."""
from __future__ import annotations
import json, os, platform, re, tempfile, threading, traceback
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from app.core.result import Result, failure, success
from app.observability.telemetry_logger import redact_text, redact_value

class FlightRecorder:
    def __init__(self, capacity: int = 500) -> None:
        self._records: deque[dict[str, Any]] = deque(maxlen=max(10, min(int(capacity), 5000)))
        self._lock = threading.RLock()

    def record(self, kind: str, component: str, message: str, *,
               correlation_id: str | None = None, metadata: dict[str, Any] | None = None) -> None:
        safe = redact_value(metadata or {})
        try:
            if len(json.dumps(safe, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 8192:
                safe = {"metadata_truncated": True}
        except (TypeError, ValueError): safe = {"metadata_invalid": True}
        entry = {"timestamp": datetime.now(timezone.utc).isoformat(),
                 "kind": redact_text(str(kind)[:48]), "component": redact_text(str(component)[:96]),
                 "message": redact_text(str(message)[:512]), "correlation_id": str(correlation_id or "")[:64],
                 "metadata": safe}
        with self._lock: self._records.append(entry)

    def snapshot(self) -> tuple[dict[str, Any], ...]:
        with self._lock: return tuple(dict(item) for item in self._records)

    def dump_crash_report(self, fault_kind: str, message: str, *, exc_info=None,
                           directory: str | Path | None = None) -> Result[str]:
        target = Path(directory or os.getenv("UNFOLD_CRASH_DIR", "data/crash-reports")).expanduser()
        temporary = None
        try:
            target.mkdir(parents=True, exist_ok=True, mode=0o700)
            stack = redact_text("".join(traceback.format_exception(*exc_info))[-24000:]) if exc_info else ""
            payload = {"created_at": datetime.now(timezone.utc).isoformat(),
                       "fault_kind": redact_text(str(fault_kind)[:80]),
                       "message": redact_text(str(message)[:1024]),
                       "runtime": {"python": platform.python_version(), "platform": platform.platform()},
                       "flight_recorder": list(self.snapshot()), "stack": stack}
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(data) > 4 * 1024 * 1024:
                return failure("CRASH_REPORT_TOO_LARGE", "The bounded crash report exceeded its size ceiling.")
            fd, temporary = tempfile.mkstemp(prefix=".unfold-crash-", suffix=".tmp", dir=target)
            destination = target / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:12] + ".json")
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, destination); temporary = None
            if hasattr(os, "O_DIRECTORY"):
                directory_fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
                try: os.fsync(directory_fd)
                finally: os.close(directory_fd)
            return success(str(destination))
        except (OSError, ValueError, TypeError) as exc:
            return failure("CRASH_REPORT_WRITE_FAILED", "Forensic crash evidence could not be persisted.",
                           severity="critical", details={"exception_type": type(exc).__name__})
        finally:
            if temporary and os.path.exists(temporary): os.unlink(temporary)

_RECORDER = FlightRecorder()
def get_flight_recorder() -> FlightRecorder:
    return _RECORDER
