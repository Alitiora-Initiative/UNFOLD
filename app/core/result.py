"""Typed Result values for expected domain and infrastructure failures."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Generic, Mapping, TypeAlias, TypeVar
from uuid import uuid4

T = TypeVar("T")
U = TypeVar("U")

@dataclass(frozen=True, slots=True)
class DomainError:
    code: str
    message: str
    severity: str
    correlation_id: str
    details: tuple[tuple[str, str], ...] = ()

@dataclass(frozen=True, slots=True)
class Success(Generic[T]):
    value: T

@dataclass(frozen=True, slots=True)
class Failure:
    error: DomainError

Result: TypeAlias = Success[T] | Failure

def success(value: T) -> Success[T]:
    return Success(value)

def failure(code: str, message: str, *, severity: str = "error",
            correlation_id: str | None = None,
            details: Mapping[str, object] | None = None) -> Failure:
    pairs = tuple(sorted((str(k)[:64], str(v)[:256]) for k, v in (details or {}).items()))
    return Failure(DomainError(code, message, severity, correlation_id or uuid4().hex, pairs))

def is_success(result: Result[T]) -> bool:
    return isinstance(result, Success)

def map_result(result: Result[T], transform: Callable[[T], U]) -> Result[U]:
    if isinstance(result, Failure):
        return result
    try:
        return success(transform(result.value))
    except Exception as exc:
        return failure("RESULT_TRANSFORM_FAILED", "A result transformation failed.",
                       details={"exception_type": type(exc).__name__})

def bind_result(result: Result[T], transform: Callable[[T], Result[U]]) -> Result[U]:
    if isinstance(result, Failure):
        return result
    try:
        return transform(result.value)
    except Exception as exc:
        return failure("RESULT_BIND_FAILED", "A result operation failed.",
                       details={"exception_type": type(exc).__name__})
