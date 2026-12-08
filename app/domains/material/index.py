"""Public material-domain barrel. Profiling does not persist and does not call a model."""
from __future__ import annotations

from app.core.result import Failure, Result, failure, success

from .profile import ColumnProfile, MaterialProfile, profile_material

__all__ = ["ColumnProfile", "MaterialProfile", "profile_material", "register_domain"]


def register_domain(runtime: object) -> Result[str]:
    """Register a health check that profiles a fixed two-cell table."""
    doctor = getattr(runtime, "doctor", None)
    register = getattr(doctor, "register", None)
    if not callable(register):
        return failure("INVALID_DOMAIN_RUNTIME", "Material domain requires a health registry.")

    def health() -> str:
        result = profile_material("plot,count\nA,1\n")
        if isinstance(result, Failure):
            raise RuntimeError(result.error.code)
        return "ready"

    registered = register("material", health)
    if isinstance(registered, Failure):
        return registered
    return success("material")
