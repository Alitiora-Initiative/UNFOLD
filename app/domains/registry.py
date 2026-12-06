"""Acyclic domain discovery and registration contracts."""
from __future__ import annotations
import importlib, logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from app.core.result import Result, failure, success

_LOGGER = logging.getLogger("unfold.domain-registry")

class MigrationRegistry(Protocol):
    def register(self, migration: object) -> object: ...
class CommandRegistry(Protocol):
    def register(self, name: str, schema: type, handler: Callable[..., object]) -> object: ...
class EventRegistry(Protocol):
    def subscribe(self, event_name: str, handler: Callable[..., object]) -> Callable[[], None]: ...
class HealthRegistry(Protocol):
    def register(self, name: str, check: Callable[[], object]) -> object: ...

@dataclass(frozen=True, slots=True)
class DomainRuntime:
    migrations: MigrationRegistry
    dispatcher: CommandRegistry
    events: EventRegistry
    doctor: HealthRegistry
    connection_factory: Callable[[], Any]

def discover_and_register(runtime: DomainRuntime) -> Result[tuple[str, ...]]:
    required = ("migrations", "dispatcher", "events", "doctor", "connection_factory")
    if any(not hasattr(runtime, name) for name in required):
        return failure("INVALID_DOMAIN_RUNTIME", "The domain runtime is missing one or more registries.")
    root = Path(__file__).resolve().parent
    registered: list[str] = []
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        if not path.is_dir() or path.name.startswith("_") or not (path / "index.py").is_file():
            continue
        try:
            module = importlib.import_module(f"app.domains.{path.name}.index")
            hook = getattr(module, "register_domain", None)
            if not callable(hook):
                return failure("DOMAIN_REGISTRATION_MISSING", "A domain has no public registration hook.",
                               details={"domain": path.name})
            hook(runtime)
            registered.append(path.name)
        except Exception as exc:
            _LOGGER.exception("Domain registration failed", extra={"unfold_fields": {"domain": path.name}})
            return failure("DOMAIN_REGISTRATION_FAILED", "Domain registration failed safely.", severity="critical",
                           details={"domain": path.name, "exception_type": type(exc).__name__})
    return success(tuple(registered))
