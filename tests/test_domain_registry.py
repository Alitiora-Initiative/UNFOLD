from app.core.result import Failure
from app.domains.registry import discover_and_register


def test_domain_discovery_rejects_incomplete_runtime():
    class IncompleteRuntime:
        pass
    assert isinstance(discover_and_register(IncompleteRuntime()), Failure)
