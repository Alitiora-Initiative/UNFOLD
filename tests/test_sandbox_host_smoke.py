"""Regression tests for the real-host sandbox probe helpers."""

from scripts.sandbox_host_smoke import windows_cmd_compatible_path


def test_windows_drive_extended_path_is_normalized_for_cmd() -> None:
    assert windows_cmd_compatible_path(r"\\?\C:\Users\runner\workspace\proof.txt") == (
        r"C:\Users\runner\workspace\proof.txt"
    )


def test_windows_extended_unc_path_is_normalized_for_cmd() -> None:
    assert windows_cmd_compatible_path(r"\\?\UNC\build-server\share\workspace\proof.txt") == (
        r"\\build-server\share\workspace\proof.txt"
    )


def test_windows_ordinary_path_is_left_unchanged() -> None:
    path = r"C:\Users\runner\workspace\proof.txt"
    assert windows_cmd_compatible_path(path) == path
