"""Fatal exception hooks that persist bounded crash evidence then defer to defaults."""
from __future__ import annotations
import asyncio, logging, sys, threading
from types import TracebackType
from typing import Any
from app.core.result import Result, success
from app.observability.flight_recorder import get_flight_recorder

_LOGGER = logging.getLogger("unfold.faults")
_LOCK = threading.Lock()
_INSTALLED = False

def _capture(kind: str, message: str, exc_info=None) -> None:
    recorder = get_flight_recorder()
    recorder.record("critical", "fault-trap", message, metadata={"fault_kind": kind})
    result = recorder.dump_crash_report(kind, message, exc_info=exc_info)
    if not hasattr(result, "value"):
        _LOGGER.critical("Could not persist crash evidence", extra={"unfold_fields": {"fault_kind": kind}})

def install_global_fault_handlers(loop: asyncio.AbstractEventLoop | None = None) -> Result[bool]:
    global _INSTALLED
    with _LOCK:
        if _INSTALLED: return success(False)
        old_sys, old_thread = sys.excepthook, threading.excepthook
        def system_hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
            _capture("uncaught_exception", type(exc).__name__, (exc_type, exc, tb))
            old_sys(exc_type, exc, tb)
        def thread_hook(args: threading.ExceptHookArgs) -> None:
            _capture("uncaught_thread_exception", args.exc_type.__name__,
                     (args.exc_type, args.exc_value, args.exc_traceback))
            old_thread(args)
        sys.excepthook = system_hook; threading.excepthook = thread_hook
        selected = loop
        if selected is None:
            try: selected = asyncio.get_running_loop()
            except RuntimeError: selected = None
        if selected is not None:
            old_async = selected.get_exception_handler()
            def async_hook(current: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
                exc = context.get("exception")
                _capture("unhandled_asyncio_exception", type(exc).__name__ if exc else "asyncio_error")
                if old_async: old_async(current, context)
                else: current.default_exception_handler(context)
            selected.set_exception_handler(async_hook)
        _INSTALLED = True
        return success(True)
