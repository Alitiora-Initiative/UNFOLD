"""Acyclic domain discovery and registration contracts."""
from __future__ import annotations

import ast
import importlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from app.core.result import Failure, Result, failure, success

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


def _domain_import(module_name: str, current_domain: str) -> Result[str | None]:
    parts = module_name.split(".")
    if parts[:2] != ["app", "domains"]:
        return success(None)
    if len(parts) != 4 or parts[3] != "index":
        return failure(
            "PRIVATE_CROSS_DOMAIN_IMPORT",
            "Domains may import another domain's public index only.",
            details={"source_domain": current_domain, "module": module_name},
        )
    target = parts[2]
    if target == current_domain:
        return failure(
            "DOMAIN_SELF_BARREL_IMPORT",
            "A domain implementation cannot import its own public barrel.",
            details={"domain": current_domain},
        )
    return success(target)


def validate_dependency_graph(domains_root: Path | None = None) -> Result[tuple[str, ...]]:
    """Validate public-barrel-only imports and return dependencies-first order."""
    root = (domains_root or Path(__file__).resolve().parent).resolve()
    if not root.is_dir():
        return failure("DOMAIN_ROOT_MISSING", "The domain package directory is unavailable.")
    packages = {
        item.name: item
        for item in root.iterdir()
        if item.is_dir() and not item.name.startswith("_") and (item / "index.py").is_file()
    }
    dependencies: dict[str, set[str]] = {name: set() for name in packages}

    for domain, directory in sorted(packages.items()):
        for source in sorted(directory.rglob("*.py")):
            try:
                tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
            except (OSError, SyntaxError, UnicodeError) as exc:
                return failure(
                    "DOMAIN_SOURCE_INVALID",
                    "A domain source file could not be parsed for dependency validation.",
                    details={"domain": domain, "file": source.name, "exception_type": type(exc).__name__},
                )
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.level > 1:
                        return failure(
                            "RELATIVE_CROSS_DOMAIN_IMPORT",
                            "Domain code cannot use relative imports outside its own package.",
                            details={"domain": domain, "file": source.name},
                        )
                    if not node.module:
                        continue
                    imported = _domain_import(node.module, domain)
                    if isinstance(imported, Failure):
                        return imported
                    target = imported.value
                    if target:
                        if target not in packages:
                            return failure(
                                "UNKNOWN_DOMAIN_DEPENDENCY",
                                "A domain imports a domain that has not been registered.",
                                details={"domain": domain, "dependency": target},
                            )
                        dependencies[domain].add(target)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imported = _domain_import(alias.name, domain)
                        if isinstance(imported, Failure):
                            return imported
                        target = imported.value
                        if target:
                            if target not in packages:
                                return failure(
                                    "UNKNOWN_DOMAIN_DEPENDENCY",
                                    "A domain imports a domain that has not been registered.",
                                    details={"domain": domain, "dependency": target},
                                )
                            dependencies[domain].add(target)

    visiting: set[str] = set()
    visited: set[str] = set()
    ordered: list[str] = []

    def visit(domain: str) -> Result[bool]:
        if domain in visiting:
            return failure(
                "DOMAIN_DEPENDENCY_CYCLE",
                "The domain dependency graph must be acyclic.",
                details={"domain": domain},
            )
        if domain in visited:
            return success(True)
        visiting.add(domain)
        for dependency in sorted(dependencies[domain]):
            result = visit(dependency)
            if isinstance(result, Failure):
                return result
        visiting.remove(domain)
        visited.add(domain)
        ordered.append(domain)
        return success(True)

    for domain in sorted(packages):
        result = visit(domain)
        if isinstance(result, Failure):
            return result
    return success(tuple(ordered))


def discover_and_register(runtime: DomainRuntime, domains_root: Path | None = None) -> Result[tuple[str, ...]]:
    required = ("migrations", "dispatcher", "events", "doctor", "connection_factory")
    if any(not hasattr(runtime, name) for name in required):
        return failure("INVALID_DOMAIN_RUNTIME", "Domain runtime is missing one or more registries.")
    root = (domains_root or Path(__file__).resolve().parent).resolve()
    graph = validate_dependency_graph(root)
    if isinstance(graph, Failure):
        return graph
    registered = []
    for domain in graph.value:
        try:
            module = importlib.import_module(f"app.domains.{domain}.index")
            hook = getattr(module, "register_domain", None)
            if not callable(hook):
                return failure("DOMAIN_REGISTRATION_MISSING", "A domain has no public registration hook.", details={"domain": domain})
            result = hook(runtime)
            if isinstance(result, Failure):
                return result
            registered.append(domain)
        except Exception as exc:
            _LOGGER.exception("Domain registration failed", extra={"unfold_fields": {"domain": domain}})
            return failure(
                "DOMAIN_REGISTRATION_FAILED",
                "Domain registration failed safely.",
                severity="critical",
                details={"domain": domain, "exception_type": type(exc).__name__},
            )
    return success(tuple(registered))
