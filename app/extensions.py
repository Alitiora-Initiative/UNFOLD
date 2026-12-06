"""Versioned community extension catalogue for UNFOLD.

Community packages are declarative data, never imported Python modules or
unreviewed executable plugins. Their content is validated, hashed, owner-scoped,
reviewed before publication, and granted only a small fixed capability set.
"""
import ast
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import re
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator

from app import storage
from app.capabilities import COMMAND_OPERATIONS
from app.project_schema import CodeProjectDocument


SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_PATTERN = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?$")
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
MAX_MANIFEST_BYTES = 50_000
MAX_FORMULA_NODES = 100
MAX_FORMULA_ABS = 1_000_000_000_000

SAFE_FORMULA_FUNCTIONS = {"min", "max", "round", "abs"}
SAFE_FORMULA_NODES = (
    ast.Expression, ast.Constant, ast.Name, ast.BinOp, ast.UnaryOp,
    ast.Call, ast.List, ast.Tuple, ast.Load, ast.Add, ast.Sub, ast.Mult,
    ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.UAdd, ast.USub,
)
from app.capabilities import COMMAND_OPERATIONS
MECHANIC_TRIGGERS = {
    "project.created", "project.version.created", "project.build.completed",
    "workspace.saved",
}
MECHANIC_CONDITION_OPERATORS = {
    "equals", "not_equals", "greater_than", "greater_or_equal",
    "less_than", "less_or_equal", "contains",
}
MECHANIC_ACTIONS = {"notify_owner", "tag_project", "create_followup"}


class ExtensionManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    slug: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=64)
    version: str = Field(min_length=5, max_length=32)
    summary: str = Field(min_length=10, max_length=280)
    kind: Literal["command", "formula", "template", "mechanic"]
    payload: dict[str, Any]

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        if not SLUG_PATTERN.fullmatch(value):
            raise ValueError("Use a lowercase, hyphen-separated extension slug.")
        return value

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: str) -> str:
        if not VERSION_PATTERN.fullmatch(value):
            raise ValueError("Version must use semantic version format, for example 1.0.0.")
        return value


class ExtensionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest: dict[str, Any]


class ExtensionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["publish", "reject"]
    note: str = Field(default="", max_length=500)


class ExtensionFormulaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, StrictInt | StrictFloat]


class ExtensionCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inputs: dict[str, str]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def reviewer_ids() -> set[str]:
    raw = os.getenv("UNFOLD_EXTENSION_REVIEWER_IDS", "")
    return {item.strip() for item in re.split(r"[,;]", raw) if item.strip()}


def is_reviewer(owner_id: str) -> bool:
    return bool(owner_id and owner_id in reviewer_ids())


def _validate_formula(expression: str, inputs: list[str]) -> ast.Expression:
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 500:
        raise ValueError("Formula expression must contain 1 to 500 characters.")
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 20:
        raise ValueError("A formula must declare between 1 and 20 numeric inputs.")
    if any(not isinstance(item, str) or not IDENTIFIER_PATTERN.fullmatch(item) for item in inputs):
        raise ValueError("Formula inputs must be simple identifiers.")
    if len(inputs) != len(set(inputs)):
        raise ValueError("Formula input names must be unique.")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Formula expression has invalid syntax.") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_FORMULA_NODES:
        raise ValueError("Formula expression is too complex.")
    for node in nodes:
        if not isinstance(node, SAFE_FORMULA_NODES):
            raise ValueError("Formula contains an unsupported operation.")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ValueError("Formula constants must be numeric.")
            if not math.isfinite(float(node.value)) or abs(float(node.value)) > MAX_FORMULA_ABS:
                raise ValueError("Formula constants are outside the supported numeric range.")
        elif isinstance(node, ast.Name):
            if node.id not in inputs and node.id not in SAFE_FORMULA_FUNCTIONS:
                raise ValueError("Formula uses an undeclared input: " + node.id)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FORMULA_FUNCTIONS:
                raise ValueError("Formula calls are limited to min, max, round and abs.")
            if node.keywords:
                raise ValueError("Formula functions do not accept keyword arguments.")
            if node.func.id == "abs" and len(node.args) != 1:
                raise ValueError("abs() requires exactly one argument.")
            if node.func.id == "round":
                if not 1 <= len(node.args) <= 2:
                    raise ValueError("round() accepts one value and an optional precision.")
                if len(node.args) == 2 and (
                    not isinstance(node.args[1], ast.Constant)
                    or isinstance(node.args[1].value, bool)
                    or not isinstance(node.args[1].value, int)
                    or abs(node.args[1].value) > 8
                ):
                    raise ValueError("round() precision must be an integer between -8 and 8.")
            if node.func.id in {"min", "max"} and not node.args:
                raise ValueError(node.func.id + "() requires at least one argument.")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            if not isinstance(node.right, ast.Constant) or not isinstance(node.right.value, (int, float)):
                raise ValueError("Formula exponents must be small numeric constants.")
            if abs(float(node.right.value)) > 8:
                raise ValueError("Formula exponents are limited to an absolute value of 8.")
    return tree


def _validate_payload(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Extension payload must be a JSON object.")
    if kind == "command":
        operation = payload.get("operation")
        if operation not in COMMAND_OPERATIONS:
            raise ValueError("Community commands are limited to approved built-in operations.")
        inputs = payload.get("inputs", [])
        if not isinstance(inputs, list) or len(inputs) > 10:
            raise ValueError("Command inputs must be a list of at most ten fields.")
        names = set()
        for field in inputs:
            if (
                not isinstance(field, dict)
                or not IDENTIFIER_PATTERN.fullmatch(str(field.get("name", "")))
                or field.get("type") not in {"string"}
            ):
                raise ValueError("Command input fields need a safe name and supported type.")
            if field["name"] in names:
                raise ValueError("Command input field names must be unique.")
            names.add(field["name"])
        return {"operation": operation, "inputs": inputs}

    if kind == "formula":
        expression = payload.get("expression")
        inputs = payload.get("inputs")
        _validate_formula(expression, inputs)
        return {"expression": expression.strip(), "inputs": inputs}

    if kind == "template":
        if payload.get("template_type") != "code_project":
            raise ValueError("The first template profile supports code_project templates.")
        try:
            project = CodeProjectDocument.model_validate(payload.get("project", {}))
        except Exception as exc:
            raise ValueError("Template project source did not pass Code Studio validation.") from exc
        return {
            "template_type": "code_project",
            "project": project.model_dump(mode="json"),
        }

    if kind == "mechanic":
        trigger = payload.get("trigger")
        if trigger not in MECHANIC_TRIGGERS:
            raise ValueError("Mechanic uses an unsupported UNFOLD lifecycle trigger.")
        conditions = payload.get("conditions", [])
        actions = payload.get("actions", [])
        if not isinstance(conditions, list) or len(conditions) > 12:
            raise ValueError("Mechanic conditions must be a list of at most twelve rules.")
        if not isinstance(actions, list) or not 1 <= len(actions) <= 4:
            raise ValueError("Mechanics must declare between one and four approved actions.")
        safe_conditions = []
        for condition in conditions:
            if (
                not isinstance(condition, dict)
                or not IDENTIFIER_PATTERN.fullmatch(str(condition.get("field", "")))
                or condition.get("operator") not in MECHANIC_CONDITION_OPERATORS
                or not isinstance(condition.get("value"), (str, int, float, bool))
                or len(str(condition.get("value"))) > 160
            ):
                raise ValueError("Mechanic condition is outside the declarative rule format.")
            safe_conditions.append({
                "field": condition["field"],
                "operator": condition["operator"],
                "value": condition["value"],
            })
        safe_actions = []
        for action in actions:
            if (
                not isinstance(action, dict)
                or action.get("type") not in MECHANIC_ACTIONS
                or len(str(action.get("value", ""))) > 160
            ):
                raise ValueError("Mechanic action is not on the approved action list.")
            safe_actions.append({
                "type": action["type"],
                "value": str(action.get("value", "")),
            })
        return {"trigger": trigger, "conditions": safe_conditions, "actions": safe_actions}

    raise ValueError("Unsupported extension kind.")


def validate_manifest(raw: dict[str, Any]) -> tuple[ExtensionManifest, str, str]:
    try:
        manifest = ExtensionManifest.model_validate(raw)
    except Exception as exc:
        raise ValueError("Extension manifest did not pass schema validation: " + str(exc)) from exc
    payload = _validate_payload(manifest.kind, manifest.payload)
    manifest = manifest.model_copy(update={"payload": payload})
    canonical = json.dumps(
        manifest.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if len(canonical.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ValueError("Extension manifest is larger than 50 KB.")
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return manifest, canonical, digest


def _record(row) -> dict:
    if not row:
        return {}
    result = dict(row)
    result["manifest"] = json.loads(result.pop("manifest_json"))
    result.pop("owner_id", None)
    result.pop("digest", None)
    return result


def create_extension(owner_id: str, raw_manifest: dict[str, Any]) -> dict:
    manifest, canonical, digest = validate_manifest(raw_manifest)
    extension_id = str(uuid4())
    now = _now()
    try:
        with storage._connect() as connection:
            connection.execute(
                """
                INSERT INTO extension_packages
                (id, owner_id, slug, name, summary, kind, version, manifest_json,
                 digest, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)
                """,
                (
                    extension_id, owner_id, manifest.slug, manifest.name,
                    manifest.summary, manifest.kind, manifest.version,
                    canonical, digest, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM extension_packages WHERE id = ? AND owner_id = ?",
                (extension_id, owner_id),
            ).fetchone()
    except Exception as exc:
        message = str(exc).lower()
        if "unique" in message or "duplicate" in message:
            raise ValueError("That slug and version already exist in your extension collection.") from exc
        raise
    return _record(row)


def list_extensions(owner_id: str, limit: int = 100) -> list[dict]:
    with storage._connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM extension_packages
            WHERE status = 'published' OR owner_id = ?
            ORDER BY CASE WHEN status = 'published' THEN 0 ELSE 1 END,
                     updated_at DESC
            LIMIT ?
            """,
            (owner_id, max(1, min(limit, 100))),
        ).fetchall()
    return [_record(row) for row in rows]


def list_owned_extensions(owner_id: str, limit: int = 100) -> list[dict]:
    with storage._connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM extension_packages
            WHERE owner_id = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (owner_id, max(1, min(limit, 100))),
        ).fetchall()
    return [_record(row) for row in rows]


def list_review_queue(owner_id: str, limit: int = 100) -> list[dict]:
    if not is_reviewer(owner_id):
        raise PermissionError("This account is not an extension reviewer.")
    with storage._connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM extension_packages
            WHERE status = 'submitted'
            ORDER BY submitted_at ASC
            LIMIT ?
            """,
            (max(1, min(limit, 100)),),
        ).fetchall()
    return [_record(row) for row in rows]


def get_extension(extension_id: str, owner_id: str) -> dict | None:
    with storage._connect() as connection:
        row = connection.execute(
            """
            SELECT * FROM extension_packages
            WHERE id = ? AND (status = 'published' OR owner_id = ?)
            """,
            (extension_id, owner_id),
        ).fetchone()
    return _record(row) if row else None


def submit_extension(extension_id: str, owner_id: str) -> dict | None:
    now = _now()
    with storage._connect() as connection:
        cursor = connection.execute(
            """
            UPDATE extension_packages
            SET status = 'submitted', submitted_at = ?, updated_at = ?,
                reviewed_at = NULL, reviewer_id = NULL, review_note = NULL
            WHERE id = ? AND owner_id = ? AND status IN ('draft', 'rejected')
            """,
            (now, now, extension_id, owner_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM extension_packages WHERE id = ? AND owner_id = ?",
            (extension_id, owner_id),
        ).fetchone()
    return _record(row) if row else None


def review_extension(
    extension_id: str,
    reviewer_id: str,
    decision: str,
    note: str = "",
) -> dict | None:
    if not is_reviewer(reviewer_id):
        raise PermissionError("This account is not an extension reviewer.")
    if decision not in {"publish", "reject"}:
        raise ValueError("Review decision must be publish or reject.")
    now = _now()
    status = "published" if decision == "publish" else "rejected"
    with storage._connect() as connection:
        cursor = connection.execute(
            """
            UPDATE extension_packages
            SET status = ?, reviewed_at = ?, reviewer_id = ?, review_note = ?, updated_at = ?
            WHERE id = ? AND status = 'submitted'
            """,
            (status, now, reviewer_id, note.strip(), now, extension_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM extension_packages WHERE id = ?",
            (extension_id,),
        ).fetchone()
    return _record(row) if row else None


def delete_extension(extension_id: str, owner_id: str) -> bool:
    with storage._connect() as connection:
        cursor = connection.execute(
            """
            DELETE FROM extension_packages
            WHERE id = ? AND owner_id = ? AND status IN ('draft', 'rejected')
            """,
            (extension_id, owner_id),
        )
        return cursor.rowcount > 0


def install_extension(extension_id: str, owner_id: str) -> bool:
    now = _now()
    with storage._connect() as connection:
        row = connection.execute(
            "SELECT id FROM extension_packages WHERE id = ? AND status = 'published'",
            (extension_id,),
        ).fetchone()
        if not row:
            return False
        connection.execute(
            """
            INSERT INTO extension_installs (owner_id, package_id, installed_at)
            VALUES (?, ?, ?)
            ON CONFLICT (owner_id, package_id) DO NOTHING
            """,
            (owner_id, extension_id, now),
        )
    return True


def uninstall_extension(extension_id: str, owner_id: str) -> bool:
    with storage._connect() as connection:
        cursor = connection.execute(
            "DELETE FROM extension_installs WHERE owner_id = ? AND package_id = ?",
            (owner_id, extension_id),
        )
    return cursor.rowcount > 0


def list_installed(owner_id: str) -> list[dict]:
    with storage._connect() as connection:
        rows = connection.execute(
            """
            SELECT p.* FROM extension_packages p
            INNER JOIN extension_installs i ON i.package_id = p.id
            WHERE i.owner_id = ? AND p.status = 'published'
            ORDER BY i.installed_at DESC
            LIMIT 100
            """,
            (owner_id,),
        ).fetchall()
    return [_record(row) for row in rows]


def _can_use(extension_id: str, owner_id: str, connection) -> dict | None:
    row = connection.execute(
        """
        SELECT p.* FROM extension_packages p
        WHERE p.id = ? AND (
            p.owner_id = ? OR (
                p.status = 'published' AND EXISTS (
                    SELECT 1 FROM extension_installs i
                    WHERE i.package_id = p.id AND i.owner_id = ?
                )
            )
        )
        """,
        (extension_id, owner_id, owner_id),
    ).fetchone()
    return _record(row) if row else None


def _bounded_formula_number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Formula operations must return a number.")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError("Formula intermediate value is outside the supported numeric range.") from exc
    if not math.isfinite(numeric) or abs(numeric) > MAX_FORMULA_ABS:
        raise ValueError("Formula intermediate value is outside the supported numeric range.")
    return value


def _evaluate_node(node: ast.AST, values: dict[str, int | float]) -> Any:
    if isinstance(node, ast.Expression):
        return _evaluate_node(node.body, values)
    if isinstance(node, ast.Constant):
        return _bounded_formula_number(node.value)
    if isinstance(node, ast.Name):
        return _bounded_formula_number(values[node.id])
    if isinstance(node, (ast.List, ast.Tuple)):
        if len(node.elts) > 20:
            raise ValueError("Formula lists are limited to 20 values.")
        return [_bounded_formula_number(_evaluate_node(item, values)) for item in node.elts]
    if isinstance(node, ast.UnaryOp):
        value = _bounded_formula_number(_evaluate_node(node.operand, values))
        if isinstance(node.op, ast.UAdd):
            return _bounded_formula_number(+value)
        if isinstance(node.op, ast.USub):
            return _bounded_formula_number(-value)
    if isinstance(node, ast.BinOp):
        left = _bounded_formula_number(_evaluate_node(node.left, values))
        right = _bounded_formula_number(_evaluate_node(node.right, values))
        operations = {
            ast.Add: lambda: left + right,
            ast.Sub: lambda: left - right,
            ast.Mult: lambda: left * right,
            ast.Div: lambda: left / right,
            ast.FloorDiv: lambda: left // right,
            ast.Mod: lambda: left % right,
            ast.Pow: lambda: left ** right,
        }
        operation = operations.get(type(node.op))
        if operation:
            return _bounded_formula_number(operation())
    if isinstance(node, ast.Call):
        function = {
            "min": min, "max": max, "round": round, "abs": abs,
        }[node.func.id]
        arguments = [_evaluate_node(item, values) for item in node.args]
        return _bounded_formula_number(function(*arguments))
    raise ValueError("Formula contains an unsupported operation.")


def evaluate_formula(extension_id: str, owner_id: str, values: dict[str, Any]) -> dict:
    with storage._connect() as connection:
        record = _can_use(extension_id, owner_id, connection)
    if not record:
        raise LookupError("Extension not found or not installed.")
    manifest = record["manifest"]
    if manifest["kind"] != "formula":
        raise ValueError("Only formula extensions can be evaluated.")
    inputs = manifest["payload"]["inputs"]
    if set(values) != set(inputs):
        raise ValueError("Provide exactly these formula inputs: " + ", ".join(inputs))
    cleaned: dict[str, int | float] = {}
    for key, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Formula inputs must be numbers.")
        if not math.isfinite(float(value)) or abs(float(value)) > MAX_FORMULA_ABS:
            raise ValueError("Formula input is outside the supported numeric range.")
        cleaned[key] = value
    tree = _validate_formula(manifest["payload"]["expression"], inputs)
    try:
        result = _evaluate_node(tree, cleaned)
    except (ArithmeticError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Formula could not be evaluated with those values.") from exc
    if isinstance(result, bool) or not isinstance(result, (int, float)):
        raise ValueError("Formula must return a single numeric value.")
    if not math.isfinite(float(result)) or abs(float(result)) > MAX_FORMULA_ABS:
        raise ValueError("Formula result is outside the supported numeric range.")
    return {"extension_id": extension_id, "result": result, "inputs": cleaned}


def instantiate_template(extension_id: str, owner_id: str) -> dict:
    with storage._connect() as connection:
        record = _can_use(extension_id, owner_id, connection)
    if not record:
        raise LookupError("Extension not found or not installed.")
    manifest = record["manifest"]
    if manifest["kind"] != "template":
        raise ValueError("Only code-project template extensions can be instantiated.")
    document = CodeProjectDocument.model_validate(manifest["payload"]["project"])
    return storage.store_code_project(document, owner_id=owner_id)


def get_usable_extension(extension_id: str, owner_id: str) -> dict | None:
    with storage._connect() as connection:
        return _can_use(extension_id, owner_id, connection)
