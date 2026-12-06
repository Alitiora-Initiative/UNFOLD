"""Shared framework-independent primitives."""
from app.core.result import DomainError, Failure, Result, Success, failure, success

__all__ = ["DomainError", "Failure", "Result", "Success", "failure", "success"]
