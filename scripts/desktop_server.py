"""Local-only API entrypoint used by the UNFOLD desktop host."""
from __future__ import annotations
import os
import sys
import traceback

def _port() -> int:
    raw = os.environ.get("UNFOLD_DESKTOP_PORT", "")
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("UNFOLD_DESKTOP_PORT must be an integer.") from exc
    if not 1024 <= value <= 65535:
        raise RuntimeError("UNFOLD_DESKTOP_PORT must be between 1024 and 65535.")
    return value

def main() -> int:
    """Run the existing FastAPI product on loopback for the native shell."""
    from app.desktop_security import validate_desktop_configuration
    validate_desktop_configuration()
    os.environ["APP_ENV"] = "desktop"
    os.environ.setdefault("AUTH_REQUIRED", "false")
    os.environ.setdefault("UNFOLD_DESKTOP_MODE", "1")
    port = _port()
    try:
        import uvicorn
        # Import the ASGI object directly so PyInstaller can discover the
        # application module instead of relying on a string-based import path.
        from app.main import app
        uvicorn.run(app, host="127.0.0.1", port=port,
                    log_level="warning", access_log=False, workers=1)
    except Exception as exc:
        print(f"UNFOLD local service failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
