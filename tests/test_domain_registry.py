from pathlib import Path

from app.core.result import Failure, Success
from app.domains.registry import discover_and_register, validate_dependency_graph


def _domain(root: Path, name: str, **files: str) -> None:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index.py").write_text(
        "def register_domain(runtime):\n    return None\n",
        encoding="utf-8",
    )
    for filename, content in files.items():
        (directory / filename).write_text(content, encoding="utf-8")


def test_domain_registry_rejects_incomplete_runtime():
    class IncompleteRuntime:
        pass

    assert isinstance(discover_and_register(IncompleteRuntime()), Failure)


def test_dependency_graph_orders_public_dependencies_first(tmp_path):
    _domain(tmp_path, "identity")
    _domain(
        tmp_path,
        "workspaces",
        **{"domain_service.py": "from app.domains.identity.index import IdentityService\n"},
    )
    result = validate_dependency_graph(tmp_path)
    assert isinstance(result, Success)
    assert result.value == ("identity", "workspaces")


def test_dependency_graph_rejects_private_cross_domain_imports(tmp_path):
    _domain(tmp_path, "identity", **{"domain_service.py": "class Repository: pass\n"})
    _domain(
        tmp_path,
        "workspaces",
        **{"domain_service.py": "from app.domains.identity.domain_repository import DomainRepository\n"},
    )
    result = validate_dependency_graph(tmp_path)
    assert isinstance(result, Failure)
    assert result.error.code == "PRIVATE_CROSS_DOMAIN_IMPORT"


def test_dependency_graph_rejects_cycles(tmp_path):
    _domain(
        tmp_path,
        "identity",
        **{"domain_service.py": "from app.domains.workspaces.index import WorkspaceService\n"},
    )
    _domain(
        tmp_path,
        "workspaces",
        **{"domain_service.py": "from app.domains.identity.index import IdentityService\n"},
    )
    result = validate_dependency_graph(tmp_path)
    assert isinstance(result, Failure)
    assert result.error.code == "DOMAIN_DEPENDENCY_CYCLE"


def test_dependency_graph_rejects_missing_domain_dependencies(tmp_path):
    _domain(
        tmp_path,
        "workspaces",
        **{"domain_service.py": "from app.domains.identity.index import IdentityService\n"},
    )
    result = validate_dependency_graph(tmp_path)
    assert isinstance(result, Failure)
    assert result.error.code == "UNKNOWN_DOMAIN_DEPENDENCY"
