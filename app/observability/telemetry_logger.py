"""Structured JSON logging with recursive credential redaction."""
from __future__ import annotations
import json, logging, os, re, sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_SECRET_KEYS = re.compile(r"(?i)(password|passwd|secret|token|api.?key|authorization|cookie|private.?key|database.?url|email|phone)")
_BEARER = re.compile(r"(?i)(bearer\\s+)[A-Za-z0-9._~+/-]+=*")
_ASSIGNMENT = re.compile(r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)(\\s*[:=]\\s*)[^\\s,;]+")

def redact_text(value: str) -> str:
    value = _BEARER.sub(r"\\1[REDACTED]", value)
    return _ASSIGNMENT.sub(r"\\1\\2[REDACTED]", value)

def redact_value(value: Any, key: str = "") -> Any:
    if key and _SECRET_KEYS.search(key): return "[REDACTED]"
    if isinstance(value, dict): return {str(k): redact_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [redact_value(v) for v in value]
    if isinstance(value, str): return redact_text(value[:8192])
    if value is None or isinstance(value, (bool, int, float)): return value
    return redact_text(str(value)[:1024])

class JsonRedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname, "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        fields = getattr(record, "unfold_fields", {})
        if isinstance(fields, dict): payload.update(redact_value(fields))
        if record.exc_info and record.exc_info[0]: payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

def configure_logging(name: str = "unfold", log_directory: str | Path | None = None, *,
                      max_bytes: int = 5 * 1024 * 1024, backup_count: int = 5) -> logging.Logger:
    logger = logging.getLogger(name); logger.setLevel(logging.INFO); logger.propagate = False
    if getattr(logger, "_unfold_configured", False): return logger
    try:
        directory = Path(log_directory or os.getenv("UNFOLD_LOG_DIR", "logs")).expanduser()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        handler: logging.Handler = RotatingFileHandler(
            directory / "unfold.jsonl", maxBytes=max(65_536, int(max_bytes)),
            backupCount=max(1, min(int(backup_count), 20)), encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonRedactingFormatter()); logger.addHandler(handler)
    setattr(logger, "_unfold_configured", True)
    return logger

def flush_handlers(name: str = "unfold") -> None:
    for handler in tuple(logging.getLogger(name).handlers): handler.flush()

def log_event(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    logger.log(level, message, extra={"unfold_fields": fields})
