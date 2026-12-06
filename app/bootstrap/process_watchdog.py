"""Bounded child supervisor with loopback health probes and forensic crash records."""
from __future__ import annotations

import ipaddress
import logging
import random
import signal
import subprocess  # nosec B404 - supervised execution is argv-only with shell disabled
import threading
import time
from typing import Callable, Sequence
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.core.result import Failure
from app.observability.flight_recorder import get_flight_recorder
from app.observability.telemetry_logger import log_event

_LOGGER = logging.getLogger("unfold.watchdog")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def local_http_health_check(url: str, *, timeout_seconds: float = 2.0) -> Callable[[], bool]:
    """Create a bounded HTTP probe that cannot contact a non-loopback host."""
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise ValueError("A bounded loopback health URL is required.")
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        parsed.port
    except ValueError as exc:
        raise ValueError("The health URL is malformed.") from exc
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise ValueError("The health URL must use HTTP(S) and name a loopback host.")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Health URLs cannot contain credentials or fragments.")
    if hostname != "localhost":
        try:
            if not ipaddress.ip_address(hostname).is_loopback:
                raise ValueError("Health checks are restricted to loopback addresses.")
        except ValueError as exc:
            raise ValueError("Health checks are restricted to loopback addresses.") from exc
    timeout = max(0.2, min(float(timeout_seconds), 10.0))
    opener = build_opener(ProxyHandler({}), _NoRedirect())

    def check() -> bool:
        try:
            request = Request(url, headers={"Accept": "application/json"})
            with opener.open(request, timeout=timeout) as response:
                return 200 <= response.status < 300
        except (OSError, URLError, TimeoutError, ValueError):
            return False

    return check


class ProcessWatchdog:
    """Restart a child after abnormal exit or repeated failed health probes.

    ASGI servers still own their own listeners and signal lifecycle. For an ASGI
    process, pass a loopback /api/health URL and run this supervisor as its parent.
    """

    def __init__(
        self,
        *,
        max_restarts: int = 5,
        base_delay_seconds: float = 1.0,
        maximum_delay_seconds: float = 30.0,
        shutdown_grace_seconds: float = 8.0,
        heartbeat_check: Callable[[], bool] | None = None,
        heartbeat_interval_seconds: float = 5.0,
        max_missed_heartbeats: int = 3,
        startup_grace_seconds: float = 30.0,
    ) -> None:
        self.max_restarts = max(0, min(int(max_restarts), 100))
        self.base_delay = max(0.1, min(float(base_delay_seconds), 30.0))
        self.maximum_delay = max(self.base_delay, min(float(maximum_delay_seconds), 120.0))
        self.shutdown_grace = max(1.0, min(float(shutdown_grace_seconds), 60.0))
        self.heartbeat_check = heartbeat_check
        self.heartbeat_interval = max(0.2, min(float(heartbeat_interval_seconds), 60.0))
        self.max_missed_heartbeats = max(1, min(int(max_missed_heartbeats), 20))
        self.startup_grace = max(0.0, min(float(startup_grace_seconds), 300.0))
        self._stop = threading.Event()

    def _terminate_child(self, child: subprocess.Popen) -> None:
        if child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=self.shutdown_grace)
        except subprocess.TimeoutExpired:
            child.kill()
            try:
                child.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                log_event(_LOGGER, logging.ERROR, "Child did not exit after forced termination")

    def _record_crash(self, fault_kind: str, message: str, *, exit_code: int, restart_count: int) -> None:
        recorder = get_flight_recorder()
        recorder.record(
            "critical",
            "process-watchdog",
            message,
            metadata={"exit_code": exit_code, "restart_count": restart_count},
        )
        report = recorder.dump_crash_report(fault_kind, message)
        if isinstance(report, Failure):
            log_event(_LOGGER, logging.ERROR, "Forensic child report could not be written", error_code=report.error.code)

    def run(self, command: Sequence[str], *, cwd: str | None = None) -> int:
        argv = [str(value) for value in command]
        if not argv or any(not value or "\x00" in value for value in argv):
            raise ValueError("A non-empty argv array without NUL bytes is required.")
        old_handlers = {}

        def request_stop(signum, _frame):
            self._stop.set()
            get_flight_recorder().record(
                "shutdown",
                "process-watchdog",
                "Parent stop requested",
                metadata={"signal": signum},
            )

        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                old_handlers[signum] = signal.signal(signum, request_stop)
            except (ValueError, OSError):
                continue

        restarts = 0
        try:
            while not self._stop.is_set():
                try:
                    child = subprocess.Popen(
                        argv,
                        cwd=cwd,
                        shell=False,
                        stdin=subprocess.DEVNULL,
                        close_fds=True,
                    )  # nosec B603 - explicit argv, shell disabled
                except OSError as exc:
                    self._record_crash(
                        "child_start_failed",
                        "The supervised child could not be started.",
                        exit_code=127,
                        restart_count=restarts,
                    )
                    log_event(_LOGGER, logging.ERROR, "Child process could not be started", exception_type=type(exc).__name__)
                    return 127

                started = time.monotonic()
                last_probe = started
                missed = 0
                fault_kind = ""
                fault_message = ""

                while child.poll() is None and not self._stop.wait(0.2):
                    now = time.monotonic()
                    if self.heartbeat_check is None:
                        continue
                    if now - started < self.startup_grace or now - last_probe < self.heartbeat_interval:
                        continue
                    last_probe = now
                    try:
                        healthy = bool(self.heartbeat_check())
                    except Exception as exc:
                        healthy = False
                        log_event(_LOGGER, logging.WARNING, "Health probe raised an error", exception_type=type(exc).__name__)
                    if healthy:
                        if missed:
                            get_flight_recorder().record("heartbeat-restored", "process-watchdog", "Child health probe recovered")
                        missed = 0
                        continue
                    missed += 1
                    get_flight_recorder().record(
                        "heartbeat-missed",
                        "process-watchdog",
                        "Child health probe did not return a successful status.",
                        metadata={"missed_count": missed},
                    )
                    if missed >= self.max_missed_heartbeats:
                        fault_kind = "child_heartbeat_lost"
                        fault_message = "The supervised child missed its health-probe allowance."
                        self._terminate_child(child)
                        break

                if self._stop.is_set():
                    self._terminate_child(child)
                    return 128 + int(signal.SIGTERM)

                raw_code = child.poll()
                code = int(raw_code if raw_code is not None else 1)
                if fault_kind:
                    code = 1
                    self._record_crash(fault_kind, fault_message, exit_code=code, restart_count=restarts)
                elif code != 0:
                    self._record_crash(
                        "child_abnormal_exit",
                        "The supervised child exited unsuccessfully.",
                        exit_code=code,
                        restart_count=restarts,
                    )
                if code == 0:
                    return 0
                if restarts >= self.max_restarts:
                    log_event(_LOGGER, logging.ERROR, "Child restart limit reached", exit_code=code, restart_count=restarts)
                    return code if code > 0 else 128 + abs(code)

                ceiling = min(self.maximum_delay, self.base_delay * (2 ** restarts))
                delay = random.SystemRandom().uniform(ceiling * 0.5, ceiling)
                restarts += 1
                log_event(_LOGGER, logging.WARNING, "Restarting failed child", restart_count=restarts, delay_seconds=round(delay, 3))
                self._stop.wait(delay)
            return 128 + int(signal.SIGTERM)
        finally:
            for signum, previous in old_handlers.items():
                signal.signal(signum, previous)
