import os
import stat

import pytest

from app import storage


def test_desktop_sqlite_directory_and_database_are_owner_only(tmp_path, monkeypatch):
    database_path = tmp_path / "private" / "unfold.sqlite3"
    monkeypatch.setattr(storage, "DB_PATH", database_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")

    connection = storage._connect()
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS permission_fixture (value TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO permission_fixture(value) VALUES (?)",
            ("private",),
        )
        storage._restrict_desktop_sqlite_file()

        if os.name == "posix":
            assert stat.S_IMODE(database_path.parent.stat().st_mode) == 0o700
            assert stat.S_IMODE(database_path.stat().st_mode) == 0o600
            for suffix in ("-wal", "-shm"):
                sidecar = type(database_path)(str(database_path) + suffix)
                if sidecar.exists():
                    assert not sidecar.is_symlink()
                    assert stat.S_IMODE(sidecar.stat().st_mode) == 0o600
    finally:
        connection.close()


def test_non_desktop_sqlite_mode_does_not_rewrite_parent_permissions(
    tmp_path, monkeypatch
):
    database_path = tmp_path / "normal" / "unfold.sqlite3"
    database_path.parent.mkdir()
    if os.name == "posix":
        os.chmod(database_path.parent, 0o755)
    monkeypatch.setattr(storage, "DB_PATH", database_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("UNFOLD_DESKTOP_MODE", raising=False)

    connection = storage._connect()
    try:
        if os.name == "posix":
            assert stat.S_IMODE(database_path.parent.stat().st_mode) == 0o755
    finally:
        connection.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission and symlink behaviour")
def test_desktop_sqlite_rejects_symlinked_database_file(tmp_path, monkeypatch):
    parent = tmp_path / "private"
    parent.mkdir()
    external = tmp_path / "external.sqlite3"
    external.write_bytes(b"not a database")
    database_path = parent / "unfold.sqlite3"
    database_path.symlink_to(external)
    monkeypatch.setattr(storage, "DB_PATH", database_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")

    with pytest.raises(RuntimeError, match="regular, non-symlink"):
        storage._connect()

    assert external.read_bytes() == b"not a database"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission and symlink behaviour")
def test_desktop_sqlite_rejects_symlinked_parent_directory(tmp_path, monkeypatch):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "linked-data"
    link.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(storage, "DB_PATH", link / "unfold.sqlite3")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")

    with pytest.raises(RuntimeError, match="real, non-symlink"):
        storage._connect()

    assert not (target / "unfold.sqlite3").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink behaviour")
@pytest.mark.parametrize("suffix", ["-wal", "-shm"])
def test_desktop_sqlite_rejects_symlinked_wal_and_shm_sidecars(
    tmp_path, monkeypatch, suffix
):
    parent = tmp_path / "private"
    parent.mkdir()
    database_path = parent / "unfold.sqlite3"
    database_path.write_bytes(b"database")
    external = tmp_path / "external-sidecar"
    external.write_bytes(b"outside data")
    sidecar = type(database_path)(str(database_path) + suffix)
    sidecar.symlink_to(external)

    monkeypatch.setattr(storage, "DB_PATH", database_path)
    monkeypatch.setenv("UNFOLD_DESKTOP_MODE", "1")

    with pytest.raises(RuntimeError, match="sidecar files must be regular"):
        storage._restrict_desktop_sqlite_file()

    assert external.read_bytes() == b"outside data"
