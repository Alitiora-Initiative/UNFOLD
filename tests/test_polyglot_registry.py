from app import polyglot_registry


def test_polyglot_catalogue_contains_all_100_unique_components():
    public = polyglot_registry.public_catalogue()
    entries = public["languages"]
    assert public["total_languages"] == 100
    assert len({entry["id"] for entry in entries}) == 100
    assert len({entry["name"] for entry in entries}) == 100
    assert len({entry["component"] for entry in entries}) == 100
    assert public["stage_counts"] == {
        "active": 8,
        "ci_pending": 2,
        "planned": 90,
    }


def test_polyglot_catalogue_preserves_tier_distribution():
    entries = polyglot_registry.public_catalogue()["languages"]
    assert {
        tier: sum(item["tier"] == tier for item in entries)
        for tier in range(1, 8)
    } == {1: 20, 2: 15, 3: 15, 4: 18, 5: 12, 6: 12, 7: 8}


def test_polyglot_public_catalogue_is_detached_from_cached_source():
    first = polyglot_registry.public_catalogue()
    first["languages"][0]["name"] = "tampered"
    second = polyglot_registry.public_catalogue()
    assert second["languages"][0]["name"] == "Rust"


def test_active_and_ci_pending_entries_reference_known_runner_profiles():
    entries = polyglot_registry.public_catalogue()["languages"]
    for entry in entries:
        if entry["stage"] in {"active", "ci_pending"}:
            assert entry["runner_profile"] is not None


def test_subsystem_implementation_is_separate_from_toolchain_availability():
    public = polyglot_registry.public_catalogue()
    assert public["subsystem_counts"] == {"integrated": 4, "planned": 96}
    integrated = {
        item["id"] for item in public["languages"]
        if item["subsystem_status"] == "integrated"
    }
    assert integrated == {"python", "sql-plpgsql", "bash", "zig"}
