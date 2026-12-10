"""Regression tests for Windows AppContainer smoke-probe path handling."""

from scripts.sandbox_host_smoke import (
    windows_appcontainer_workspace_path_matches,
    windows_normalize_path,
    windows_probe_command_text,
)


def test_windows_drive_extended_path_is_normalized_for_comparison() -> None:
    assert windows_normalize_path(r"\\?\C:\Users\runner\workspace\proof.txt") == (
        r"C:\Users\runner\workspace\proof.txt"
    )


def test_windows_extended_unc_path_is_normalized_for_comparison() -> None:
    assert windows_normalize_path(r"\\?\UNC\build-server\share\workspace\proof.txt") == (
        r"\\build-server\share\workspace\proof.txt"
    )


def test_windows_ordinary_path_is_left_unchanged() -> None:
    path = r"C:\Users\runner\workspace\proof.txt"
    assert windows_normalize_path(path) == path


def test_windows_probe_reports_identity_acl_and_uses_relative_workspace_file() -> None:
    command = windows_probe_command_text("UNFOLD_TEST_MARKER")
    assert command.startswith("cd & echo __UNFOLD_CHILD_IDENTITY__ & whoami /all")
    assert "LOCALAPPDATA=%LOCALAPPDATA%" in command
    assert "TEMP=%TEMP%" in command
    assert "icacls ." in command
    assert "icacls .." in command
    assert "> sandbox-host-proof.txt echo UNFOLD_TEST_MARKER& type" in command
    assert "<nul" not in command
    assert "type sandbox-host-proof.txt" in command
    assert ":\\" not in command

def test_marker_file_matches_without_line_ending() -> None:
    from scripts.sandbox_host_smoke import marker_file_matches

    assert marker_file_matches("UNFOLD_MARKER", "UNFOLD_MARKER")


def test_marker_file_matches_cmd_echo_line_ending() -> None:
    from scripts.sandbox_host_smoke import marker_file_matches

    assert marker_file_matches("UNFOLD_MARKER\n", "UNFOLD_MARKER")
    assert marker_file_matches("UNFOLD_MARKER\r\n", "UNFOLD_MARKER")


def test_marker_file_rejects_extra_content_or_multiple_lines() -> None:
    from scripts.sandbox_host_smoke import marker_file_matches

    assert not marker_file_matches("UNFOLD_MARKER\nextra", "UNFOLD_MARKER")
    assert not marker_file_matches("UNFOLD_MARKER\n\n", "UNFOLD_MARKER")

def test_windows_appcontainer_cwd_must_be_inside_profile_ac_folder() -> None:
    assert windows_appcontainer_workspace_path_matches(
        r"C:\Users\runner\AppData\Local\Packages\S-1-15-2-123\AC\UNFOLD\session\workspace",
        "workspace",
    )
    assert not windows_appcontainer_workspace_path_matches(
        r"C:\Users\runner\AppData\Local\Temp\workspace",
        "workspace",
    )
    assert not windows_appcontainer_workspace_path_matches(
        r"C:\Users\runner\AppData\Local\Packages\S-1-15-2-123\AC\UNFOLD\other",
        "workspace",
    )
