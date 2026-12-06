import json

import pytest

from app.build_worker import _stage_snapshot


def snapshot():
    return {
        "name": "Fixture",
        "summary": "A build worker source fixture.",
        "stack": "Python",
        "files": [
            {"path": "app/main.py", "content": "def answer():\n    return 42\n"},
            {"path": "README.md", "content": "# Fixture\n"},
        ],
    }


def test_stage_snapshot_writes_only_validated_relative_files(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()

    _stage_snapshot(json.dumps(snapshot()), target)

    assert (target / "app" / "main.py").read_text() == "def answer():\n    return 42\n"
    assert (target / "README.md").read_text() == "# Fixture\n"


def test_stage_snapshot_rejects_path_traversal(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()
    invalid = snapshot()
    invalid["files"][0]["path"] = "../escape.py"

    with pytest.raises(ValueError):
        _stage_snapshot(json.dumps(invalid), target)

    assert not (tmp_path / "escape.py").exists()


def test_stage_snapshot_rejects_existing_path_collisions(tmp_path):
    target = tmp_path / "workspace"
    target.mkdir()
    (target / "README.md").write_text("pre-existing")

    with pytest.raises(ValueError):
        _stage_snapshot(json.dumps(snapshot()), target)
