"""Bounded process supervisor using explicit argv and exponential backoff jitter."""
from __future__ import annotations
import logging, random, signal, subprocess, threading, time
from typing import Sequence
from app.observability.flight_recorder import get_flight_recorder
from app.observability.telemetry_logger import log_event

_LOGGER = logging.getLogger("unfold.watchdog")

class ProcessWatchdog:
    def __init__(self, *, max_restarts: int = 5, base_delay_seconds: float = 1.0,
                 maximum_delay_seconds: float = 30.0, shutdown_grace_seconds: float = 8.0) -> None:
        self.max_restarts = max(0, min(int(max_restarts), 100))
        self.base_delay = max(0.1, min(float(base_delay_seconds), 30.0))
        self.maximum_delay = max(self.base_delay, min(float(maximum_delay_seconds), 120.0))
        self.shutdown_grace = max(1.0, min(float(shutdown_grace_seconds), 60.0))
        self._stop = threading.Event()

    def run(self, command: Sequence[str], *, cwd: str | None = None) -> int:
        argv = [str(value) for value in command]
        if not argv or any(not value for value in argv): raise ValueError("A non-empty argv array is required.")
        old_handlers = {}
        def request_stop(signum, _frame):
            self._stop.set()
            get_flight_recorder().record("shutdown", "process-watchdog", "Parent stop requested", metadata={"signal": signum})
        for signum in (signal.SIGINT, signal.SIGTERM):
            try: old_handlers[signum] = signal.signal(signum, request_stop)
            except (ValueError, OSError): pass
        restarts = 0
        try:
            while not self._stop.is_set():
                try: child = subprocess.Popen(argv, cwd=cwd, shell=False, stdin=subprocess.DEVNULL)
                except OSError as exc:
                    log_event(_LOGGER, logging.ERROR, "Child process could not be started", exception_type=type(exc).__name__)
                    return 127
                while child.poll() is None and not self._stop.wait(0.25): time.sleep(0.05)
                if self._stop.is_set() and child.poll() is None:
                    child.terminate()
                    try: child.wait(timeout=self.shutdown_grace)
                    except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=2)
                    return 128 + int(signal.SIGTERM)
                code = int(child.returncode or 0)
                get_flight_recorder().record("process-exit", "process-watchdog", "Child process exited",
                                             metadata={"exit_code": code, "restart_count": restarts})
                if code == 0: return 0
                if restarts >= self.max_restarts:
                    log_event(_LOGGER, logging.ERROR, "Child restart limit reached", exit_code=code, restart_count=restarts)
                    return code
                ceiling = min(self.maximum_delay, self.base_delay * (2 ** restarts))
                delay = random.SystemRandom().uniform(ceiling * 0.5, ceiling)
                restarts += 1
                log_event(_LOGGER, logging.WARNING, "Restarting failed child", restart_count=restarts, delay_seconds=round(delay, 3))
                self._stop.wait(delay)
            return 128 + int(signal.SIGTERM)
        finally:
            for signum, previous in old_handlers.items(): signal.signal(signum, previous)
