"""Validated, operator-owned catalogue for UNFOLD's polyglot backend components."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

CATALOGUE_PATH = Path(__file__).resolve().parents[1] / "config" / "polyglot-languages.json"
EXPECTED_TIER_COUNTS = {1: 20, 2: 15, 3: 15, 4: 18, 5: 12, 6: 12, 7: 8}
VALID_STAGES = {"active", "ci_pending", "planned"}
VALID_RUNNERS = {
    "default", "native", "go", "dotnet", "rust", "typescript",
    "solidity", "postgres", "zig",
}


@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    try:
        data = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("The trusted polyglot catalogue could not be loaded.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("The trusted polyglot catalogue root must be a JSON object.")
    entries = data.get("languages")
    if data.get("schema_version") != 1 or not isinstance(entries, list):
        raise RuntimeError("The trusted polyglot catalogue has an unsupported schema.")
    if len(entries) != 100:
        raise RuntimeError("The trusted polyglot catalogue must contain exactly 100 languages.")

    identifiers: set[str] = set()
    components: set[str] = set()
    names: set[str] = set()
    tier_counts = {tier: 0 for tier in EXPECTED_TIER_COUNTS}
    required = {"id", "name", "tier", "subsystem", "assignment", "component", "stage", "runner_profile", "subsystem_status"}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != required:
            raise RuntimeError("A polyglot catalogue entry does not match the required contract.")
        if not all(isinstance(entry[key], str) and entry[key].strip() for key in (
            "id", "name", "subsystem", "assignment", "component", "stage", "subsystem_status"
        )):
            raise RuntimeError("A polyglot catalogue entry contains an empty or invalid field.")
        if entry["id"] in identifiers or entry["name"] in names or entry["component"] in components:
            raise RuntimeError("Polyglot language identifiers, names and components must be unique.")
        identifiers.add(entry["id"])
        names.add(entry["name"])
        components.add(entry["component"])
        tier = entry["tier"]
        if type(tier) is not int or tier not in tier_counts:
            raise RuntimeError("A polyglot catalogue entry has an invalid tier.")
        tier_counts[tier] += 1
        if entry["stage"] not in VALID_STAGES:
            raise RuntimeError("A polyglot catalogue entry has an unknown implementation stage.")
        runner = entry["runner_profile"]
        if runner is not None and (not isinstance(runner, str) or runner not in VALID_RUNNERS):
            raise RuntimeError("A polyglot catalogue entry references an unregistered runner.")
        if entry["stage"] in {"active", "ci_pending"} and runner is None:
            raise RuntimeError("Executable catalogue entries must declare a trusted runner.")
        if entry["subsystem_status"] not in {"integrated", "planned"}:
            raise RuntimeError("A polyglot subsystem has an unknown implementation status.")

    if tier_counts != EXPECTED_TIER_COUNTS:
        raise RuntimeError("The polyglot catalogue tier counts do not match the approved architecture.")
    return data


def public_catalogue() -> dict[str, Any]:
    """Return a detached, non-secret view of the architecture catalogue."""
    data = _load()
    entries = data["languages"]
    counts = {stage: sum(item["stage"] == stage for item in entries) for stage in sorted(VALID_STAGES)}
    subsystem_counts = {
        status: sum(item["subsystem_status"] == status for item in entries)
        for status in ("integrated", "planned")
    }
    return {
        "schema_version": data["schema_version"],
        "total_languages": len(entries),
        "stage_counts": counts,
        "subsystem_counts": subsystem_counts,
        "execution_policy": data["execution_policy"],
        "languages": deepcopy(entries),
    }
