"""Ordered, bounded and idempotent application shutdown coordination."""
from __future__ import annotations
import asyncio, inspect, logging
from dataclasses import dataclass
from enum import IntEnum
from typing import Callable
from app.core.result import Failure, Result, failure, success

_LOGGER = logging.getLogger("unfold.shutdown")

class ShutdownStage(IntEnum):
    STOP_ACCEPTING = 10
    DRAIN_WORK = 20
    FLUSH_TELEMETRY = 30
    CLOSE_CONNECTIONS = 40

@dataclass(frozen=True, slots=True)
class ShutdownOutcome:
    name: str
    completed: bool
    message: str

@dataclass(frozen=True, slots=True)
class ShutdownReport:
    outcomes: tuple[ShutdownOutcome, ...]
    @property
    def completed(self) -> bool: return all(item.completed for item in self.outcomes)

@dataclass(frozen=True, slots=True)
class _Hook:
    name: str
    callback: Callable[[], object]
    stage: ShutdownStage

class GracefulShutdownManager:
    """ASGI servers own OS signals; call shutdown from their lifespan finalizer."""
    def __init__(self, grace_timeout_seconds: float = 20.0) -> None:
        self._timeout = max(1.0, min(float(grace_timeout_seconds), 120.0))
        self._hooks: list[_Hook] = []
        self._names: set[str] = set()
        self._lock = asyncio.Lock()
        self._report: ShutdownReport | None = None

    def register(self, name: str, callback: Callable[[], object], *,
                 stage: ShutdownStage = ShutdownStage.CLOSE_CONNECTIONS) -> Result[str]:
        if not name or len(name) > 80 or not callable(callback):
            return failure("INVALID_SHUTDOWN_HOOK", "A hook needs a name and callable cleanup function.")
        if name in self._names:
            return failure("DUPLICATE_SHUTDOWN_HOOK", "A shutdown hook with that name already exists.")
        self._names.add(name); self._hooks.append(_Hook(name, callback, stage))
        return success(name)

    async def _invoke(self, callback: Callable[[], object]) -> object:
        if inspect.iscoroutinefunction(callback): return await callback()
        return await asyncio.to_thread(callback)

    async def shutdown(self) -> Result[ShutdownReport]:
        async with self._lock:
            if self._report is not None:
                return success(self._report) if self._report.completed else failure("SHUTDOWN_INCOMPLETE", "Shutdown was incomplete.")
            outcomes: list[ShutdownOutcome] = []
            deadline = asyncio.get_running_loop().time() + self._timeout
            for hook in sorted(self._hooks, key=lambda item: (item.stage, item.name)):
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    outcomes.append(ShutdownOutcome(hook.name, False, "Grace period expired.")); continue
                try:
                    value = await asyncio.wait_for(self._invoke(hook.callback), timeout=remaining)
                    outcomes.append(ShutdownOutcome(hook.name, not isinstance(value, Failure),
                                                    value.error.code if isinstance(value, Failure) else "Completed."))
                except asyncio.TimeoutError:
                    outcomes.append(ShutdownOutcome(hook.name, False, "Cleanup exceeded the grace period."))
                except Exception as exc:
                    outcomes.append(ShutdownOutcome(hook.name, False, type(exc).__name__))
                    _LOGGER.exception("Shutdown hook failed", extra={"unfold_fields": {"hook": hook.name}})
            self._report = ShutdownReport(tuple(outcomes))
            if not self._report.completed:
                return failure("SHUTDOWN_INCOMPLETE", "One or more cleanup hooks failed.", severity="critical",
                               details={x.name: x.message for x in outcomes if not x.completed})
            return success(self._report)
