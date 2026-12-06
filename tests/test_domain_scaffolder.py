import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "scripts" / "generate-domain"
ATOMIC_FILES = {
    "domain_types.py", "domain_enums.py", "domain_constants.py", "domain_schema.py",
    "domain_entity.py", "domain_migration.py", "domain_repository.py", "domain_mapper.py",
    "domain_policy.py", "domain_state_machine.py", "domain_service.py", "domain_commands.py",
    "domain_events.py", "domain_handlers.py", "test_domain_unit.py", "test_domain_chaos.py",
}

def run_generator(root: Path, name: str):
    return subprocess.run(
        [sys.executable, str(GENERATOR), name, "--root", str(root)],
        capture_output=True, text=True, check=False,
    )

def test_generator_creates_all_atomic_modules_and_support_files(tmp_path):
    result = run_generator(tmp_path, "sample_domain")
    assert result.returncode == 0, result.stderr
    package = tmp_path / "app" / "domains" / "sample_domain"
    files = {item.name for item in package.iterdir() if item.is_file()}
    assert ATOMIC_FILES.issubset(files)
    assert {"index.py", "__init__.py", "README.md"}.issubset(files)
    for path in package.iterdir():
        if path.is_file():
            assert len(path.read_text(encoding="utf-8").splitlines()) <= 250
            if path.suffix == ".py":
                compile(path.read_text(encoding="utf-8"), str(path), "exec")

def test_generator_never_overwrites_an_existing_domain(tmp_path):
    assert run_generator(tmp_path, "sample_domain").returncode == 0
    rejected = run_generator(tmp_path, "sample_domain")
    assert rejected.returncode == 2
    assert "will not be overwritten" in rejected.stderr

def test_generator_rejects_non_package_names(tmp_path):
    rejected = run_generator(tmp_path, "../outside")
    assert rejected.returncode == 2
