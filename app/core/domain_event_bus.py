"""Bounded, typed in-process event fan-out; durable events belong in an outbox."""
from __future__ import annotations
import json, logging, math, re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Callable
from uuid import uuid4
from app.core.result import Failure, Result, failure, success
_EVENT_NAME = re.compile(r"^[a-z][a-z0-9_.-]{1,127}$")
_LOGGER = logging.getLogger("unfold.events")
def _normalize_json(value: Any, depth: int = 0) -> Any:
    if depth > 16:
        raise ValueError("Event payload nesting exceeds the 16-level limit.")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Event payload numbers must be finite.")
        return value
    if isinstance(value, Mapping):
        normalized = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("Event payload object keys must be strings.")
            normalized[key] = _normalize_json(item, depth + 1)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize_json(item, depth + 1) for item in value]
    raise ValueError("Event payload must contain JSON-compatible values.")


def _freeze(value: Any) -> Any:
    if isinstance(value, dict): return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list): return tuple(_freeze(v) for v in value)
    return value
@dataclass(frozen=True, slots=True)
class DomainEvent:
    event_id: str
    name: str
    aggregate_id: str
    occurred_at: str
    correlation_id: str
    schema_version: int
    payload: Mapping[str, Any]
    @classmethod
    def create(cls, name: str, aggregate_id: str, payload: Mapping[str, Any], *, correlation_id: str | None = None, schema_version: int = 1) -> Result["DomainEvent"]:
        if not isinstance(name, str) or not _EVENT_NAME.fullmatch(name): return failure("INVALID_EVENT_NAME", "The domain event name is invalid.")
        if not isinstance(aggregate_id, str) or not aggregate_id.strip() or len(aggregate_id) > 128 or any(ord(char) < 32 for char in aggregate_id):
            return failure("INVALID_AGGREGATE_ID", "The event aggregate identifier is invalid.")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int) or not 1 <= schema_version <= 2_147_483_647:
            return failure("INVALID_EVENT_VERSION", "The event schema version must be a positive 32-bit integer.")
        if correlation_id is not None and (
            not isinstance(correlation_id, str)
            or not correlation_id.strip()
            or len(correlation_id) > 128
            or any(ord(char) < 32 for char in correlation_id)
        ):
            return failure("INVALID_CORRELATION_ID", "The event correlation identifier is invalid.")
        if not isinstance(payload, Mapping):
            return failure("INVALID_EVENT_PAYLOAD", "The event payload must be a JSON object.")
        try:
            normalized = _normalize_json(payload)
            encoded = json.dumps(normalized, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(encoded) > 65536: return failure("EVENT_TOO_LARGE", "The domain event exceeds the 64 KiB limit.")
        except (TypeError, ValueError, UnicodeError, RecursionError):
            return failure("INVALID_EVENT_PAYLOAD", "The event payload must be bounded JSON data.")
        return success(cls(uuid4().hex, name, aggregate_id, datetime.now(timezone.utc).isoformat(), correlation_id or uuid4().hex, schema_version, _freeze(normalized)))
EventHandler = Callable[[DomainEvent], object]
@dataclass(frozen=True, slots=True)
class EventDelivery:
    event_id: str
    delivered: int
    failed: int
class DomainEventBus:
    def __init__(self, max_listeners_per_event: int = 128) -> None:
        self._lock = RLock(); self._listeners: dict[str, list[EventHandler]] = {}; self._max_listeners = max(1, min(int(max_listeners_per_event), 1024))
    def subscribe(self, event_name: str, handler: EventHandler) -> Callable[[], None]:
        if (
            not isinstance(event_name, str)
            or (event_name != "*" and not _EVENT_NAME.fullmatch(event_name))
            or not callable(handler)
        ):
            raise ValueError("A valid event name and callable handler are required.")
        with self._lock:
            listeners = self._listeners.setdefault(event_name, [])
            if handler in listeners or len(listeners) >= self._max_listeners: raise ValueError("The event handler is duplicated or the listener limit was reached.")
            listeners.append(handler)
        def unsubscribe() -> None:
            with self._lock:
                current = self._listeners.get(event_name, [])
                if handler in current: current.remove(handler)
                if not current: self._listeners.pop(event_name, None)
        return unsubscribe
    def publish(self, event: DomainEvent) -> Result[EventDelivery]:
        if not isinstance(event, DomainEvent): return failure("INVALID_EVENT", "Only validated DomainEvent values can be published.")
        with self._lock: listeners = tuple(self._listeners.get(event.name, ())) + tuple(self._listeners.get("*", ()))
        delivered = failed = 0
        for handler in listeners:
            try:
                outcome = handler(event)
                if hasattr(outcome, "__await__"):
                    close = getattr(outcome, "close", None)
                    if callable(close): close()
                    raise TypeError("Async handlers must run in a background worker.")
                if isinstance(outcome, Failure): failed += 1
                else: delivered += 1
            except Exception as exc:
                failed += 1
                _LOGGER.exception("Domain event handler failed", extra={"unfold_fields": {"event_id": event.event_id, "event_name": event.name, "correlation_id": event.correlation_id, "exception_type": type(exc).__name__}})
        receipt = EventDelivery(event.event_id, delivered, failed)
        if failed: return failure("EVENT_DELIVERY_PARTIAL", "One or more listeners failed; publisher was isolated.", severity="warning", correlation_id=event.correlation_id, details={"delivered": delivered, "failed": failed})
        return success(receipt)
    def listener_count(self, event_name: str | None = None) -> int:
        with self._lock: return len(self._listeners.get(event_name, ())) if event_name else sum(map(len, self._listeners.values()))
