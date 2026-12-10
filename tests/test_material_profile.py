import hashlib
import sqlite3
from pathlib import Path

from app.core.result import Failure, Success
from app.domains.material.index import register_domain
from app.domains.material.profile import profile_material, split_csv_record

EXAMPLE = "plot,species,count\nA,acacia,12\nA,baobab,3\nB,acacia,7\nB,fig,9\nC,baobab,4\n"


def test_empty_and_binary_fail_closed():
    assert isinstance(profile_material(""), Failure)
    assert profile_material("a\x00b").error.code == "BINARY_MATERIAL"


def test_field_notes_profile_matches_the_bytes():
    result = profile_material(EXAMPLE)
    assert isinstance(result, Success)
    profile = result.value
    assert profile.kind == "csv"
    assert profile.row_count == 5
    assert profile.sha256 == hashlib.sha256(EXAMPLE.encode("utf-8")).hexdigest()
    assert [(column.name, column.kind) for column in profile.columns] == [
        ("plot", "text"),
        ("species", "text"),
        ("count", "integer"),
    ]


def test_quoted_csv_record_and_broken_json():
    quoted = split_csv_record('acacia,"baobab, fig",12')
    assert isinstance(quoted, Success)
    assert quoted.value == ("acacia", "baobab, fig", "12")
    broken = profile_material("{")
    assert isinstance(broken, Success)
    assert broken.value.kind == "prose"
    invalid = profile_material('{"a":}')
    assert isinstance(invalid, Failure)
    assert invalid.error.code == "JSON_INVALID"


def test_register_domain_health_check_runs_the_profiler():
    calls = []

    class Doctor:
        def register(self, name, check):
            calls.append(name)
            assert check() == "ready"
            return None

    class Runtime:
        doctor = Doctor()

    result = register_domain(Runtime())
    assert isinstance(result, Success)
    assert result.value == "material"
    assert calls == ["material"]
    assert isinstance(register_domain(object()), Failure)


def test_observation_sql_groups_the_example_counts():
    text = Path("ci/language-kernels/observation.sql").read_text(encoding="utf-8")
    create, select = text.split("SELECT", 1)
    connection = sqlite3.connect(":memory:")
    connection.executescript(create)
    connection.executemany(
        "INSERT INTO observation (plot, species, count) VALUES (?, ?, ?)",
        [("A", "acacia", 12), ("A", "baobab", 3), ("B", "acacia", 7), ("B", "fig", 9), ("C", "baobab", 4)],
    )
    rows = connection.execute("SELECT " + select).fetchall()
    assert rows == [("acacia", 2, 19, 7, 12), ("baobab", 2, 7, 3, 4), ("fig", 1, 9, 9, 9)]
    assert (35 * 2500) // 10000 == 8
