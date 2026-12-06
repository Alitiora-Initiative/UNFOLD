import pytest
from pydantic import ValidationError

from app import extensions, storage
from app.project_schema import CodeProjectDocument, ProjectFile


def formula_manifest(slug="net-margin"):
    return {
        "schema_version": 1,
        "slug": slug,
        "name": "Net Margin",
        "version": "1.0.0",
        "summary": "Calculates the difference between revenue and costs.",
        "kind": "formula",
        "payload": {
            "expression": "revenue - costs",
            "inputs": ["revenue", "costs"],
        },
    }


def prepare_database(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "extensions.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    with storage._connect():
        pass


def test_extension_formula_owner_draft_submit_publish_install_and_evaluate(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    monkeypatch.setenv("UNFOLD_EXTENSION_REVIEWER_IDS", "trusted-reviewer")

    draft = extensions.create_extension("alice", formula_manifest())
    assert draft["status"] == "draft"
    assert draft["manifest"]["payload"]["expression"] == "revenue - costs"
    assert extensions.get_extension(draft["id"], "bob") is None

    submitted = extensions.submit_extension(draft["id"], "alice")
    assert submitted["status"] == "submitted"
    assert len(extensions.list_review_queue("trusted-reviewer")) == 1

    published = extensions.review_extension(
        draft["id"], "trusted-reviewer", "publish", "Formula reviewed."
    )
    assert published["status"] == "published"
    assert extensions.get_extension(draft["id"], "bob")["status"] == "published"

    assert extensions.install_extension(draft["id"], "bob") is True
    result = extensions.evaluate_formula(
        draft["id"], "bob", {"revenue": 100, "costs": 55}
    )
    assert result["result"] == 45
    assert extensions.uninstall_extension(draft["id"], "bob") is True
    with pytest.raises(LookupError):
        extensions.evaluate_formula(draft["id"], "bob", {"revenue": 100, "costs": 55})


def test_formula_rejects_imports_attributes_and_undeclared_names(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    for expression in (
        "__import__('os').system('id')",
        "math.sqrt(amount)",
        "amount + secret",
        "[x for x in (1, 2)]",
    ):
        manifest = formula_manifest("unsafe-formula")
        manifest["payload"]["expression"] = expression
        with pytest.raises(ValueError):
            extensions.validate_manifest(manifest)


def test_formula_rejects_boolean_and_non_finite_inputs(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    draft = extensions.create_extension("alice", formula_manifest())
    monkeypatch.setenv("UNFOLD_EXTENSION_REVIEWER_IDS", "reviewer")
    extensions.submit_extension(draft["id"], "alice")
    extensions.review_extension(draft["id"], "reviewer", "publish")
    extensions.install_extension(draft["id"], "alice")
    with pytest.raises(ValueError):
        extensions.evaluate_formula(draft["id"], "alice", {"revenue": True, "costs": 1})
    with pytest.raises(ValueError):
        extensions.evaluate_formula(draft["id"], "alice", {"revenue": float("inf"), "costs": 1})


def test_only_allowlisted_command_can_be_published(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    manifest = {
        "schema_version": 1,
        "slug": "run-build-checks",
        "name": "Run build checks",
        "version": "1.0.0",
        "summary": "Queues the selected project in the isolated Build and Verify worker.",
        "kind": "command",
        "payload": {
            "operation": "project.run_checks",
            "inputs": [{"name": "project_id", "type": "string"}],
        },
    }
    draft = extensions.create_extension("alice", manifest)
    assert draft["status"] == "draft"
    manifest["payload"]["operation"] = "run_shell"
    with pytest.raises(ValueError):
        extensions.validate_manifest(manifest)


def test_template_extensions_create_owner_scoped_code_projects(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    manifest = {
        "schema_version": 1,
        "slug": "native-c-starter",
        "name": "C starter",
        "version": "1.0.0",
        "summary": "A minimal C starter for a native project using the offline runner.",
        "kind": "template",
        "payload": {
            "template_type": "code_project",
            "project": {
                "name": "C starter",
                "summary": "A minimal native source project.",
                "stack": "C17",
                "files": [
                    {"path": "main.c", "content": "int main(void) { return 0; }"},
                    {"path": "README.md", "content": "# C starter\n"},
                ],
            },
        },
    }
    draft = extensions.create_extension("alice", manifest)
    monkeypatch.setenv("UNFOLD_EXTENSION_REVIEWER_IDS", "reviewer")
    extensions.submit_extension(draft["id"], "alice")
    extensions.review_extension(draft["id"], "reviewer", "publish")
    extensions.install_extension(draft["id"], "bob")
    project = extensions.instantiate_template(draft["id"], "bob")
    assert project["name"] == "C starter"
    assert storage.get_code_project(project["id"], "bob") is not None
    assert storage.get_code_project(project["id"], "alice") is None


def test_mechanics_are_validated_declarations_not_executable_code():
    manifest = {
        "schema_version": 1,
        "slug": "notify-on-success",
        "name": "Notify on success",
        "version": "1.0.0",
        "summary": "Notifies an owner when an isolated project build succeeds.",
        "kind": "mechanic",
        "payload": {
            "trigger": "project.build.completed",
            "conditions": [{"field": "status", "operator": "equals", "value": "succeeded"}],
            "actions": [{"type": "notify_owner", "value": "Your build completed."}],
        },
    }
    _, _, digest = extensions.validate_manifest(manifest)
    assert len(digest) == 64
    manifest["payload"]["actions"] = [{"type": "execute_python", "value": "import os"}]
    with pytest.raises(ValueError):
        extensions.validate_manifest(manifest)


def test_owned_extension_list_includes_published_packages(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    draft = extensions.create_extension("alice", formula_manifest())
    monkeypatch.setenv("UNFOLD_EXTENSION_REVIEWER_IDS", "reviewer")
    extensions.submit_extension(draft["id"], "alice")
    extensions.review_extension(draft["id"], "reviewer", "publish")
    assert [item["id"] for item in extensions.list_owned_extensions("alice")] == [draft["id"]]



def test_formula_limits_intermediate_values_and_round_precision(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    manifest = formula_manifest("bounded-formula")
    manifest["payload"] = {
        "expression": "amount * amount",
        "inputs": ["amount"],
    }
    draft = extensions.create_extension("alice", manifest)
    monkeypatch.setenv("UNFOLD_EXTENSION_REVIEWER_IDS", "reviewer")
    extensions.submit_extension(draft["id"], "alice")
    extensions.review_extension(draft["id"], "reviewer", "publish")
    extensions.install_extension(draft["id"], "alice")
    with pytest.raises(ValueError):
        extensions.evaluate_formula(draft["id"], "alice", {"amount": 1000001})

    manifest["payload"] = {
        "expression": "round(amount, 100000000)",
        "inputs": ["amount"],
    }
    with pytest.raises(ValueError):
        extensions.validate_manifest(manifest)
