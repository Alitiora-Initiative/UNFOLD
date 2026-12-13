#!/usr/bin/env python3
"""Run a harmless command through the actual UNFOLD OS sandbox on this host."""
from __future__ import annotations

import json
import os
import platform
from pathlib import PureWindowsPath
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def windows_normalize_path(path: str) -> str:
    """Normalize a Win32 extended-length path for comparison and diagnostics."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def windows_probe_command_text(marker: str) -> str:
    """Probe AppContainer identity, environment and ACLs before a workspace write.

    The diagnostics are emitted by the sandboxed child itself. They make a
    denied relative file creation distinguishable from a bad working
    directory, missing package SID, or integrity-label mismatch in CI logs.
    """
    return (
        "cd"
        " & echo __UNFOLD_CHILD_IDENTITY__"
        " & whoami /all"
        " & echo __UNFOLD_CHILD_ENVIRONMENT__"
        " & echo LOCALAPPDATA=%LOCALAPPDATA%"
        " & echo TEMP=%TEMP%"
        " & echo USERPROFILE=%USERPROFILE%"
        " & echo __UNFOLD_WORKSPACE_ACL__"
        " & icacls ."
        " & echo __UNFOLD_PARENT_ACL__"
        " & icacls .."
        f' & > sandbox-host-proof.txt echo {marker}'
        "& type sandbox-host-proof.txt"
    )

def windows_appcontainer_workspace_path_matches(path: str, workspace_name: str) -> bool:
    """Require the staged AppContainer CWD to live under its profile-owned AC folder."""
    candidate = PureWindowsPath(windows_normalize_path(path))
    folded_parts = tuple(part.casefold() for part in candidate.parts)
    return (
        candidate.is_absolute()
        and "packages" in folded_parts
        and "ac" in folded_parts
        and candidate.name.casefold() == workspace_name.casefold()
    )




def marker_file_matches(content: str, marker: str) -> bool:
    """Accept the single line terminator emitted by cmd.exe echo."""
    return content.removesuffix("\r\n").removesuffix("\n") == marker


def require_file(path: Path, label: str) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise SystemExit(f"{label} is missing: {resolved}")
    return resolved


def _timeout_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_command(command: list[str], env: dict[str, str], timeout: int = 45) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = _timeout_output(exc.stdout)
        stderr = _timeout_output(exc.stderr)
        raise SystemExit(
            f"Command timed out after {timeout}s: {' '.join(command)}\n"
            f"partial stdout:\n{stdout[-4000:]}\npartial stderr:\n{stderr[-4000:]}"
        ) from exc
    if result.returncode != 0:
        raise SystemExit(
            f"Command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout[-4000:]}\nstderr:\n{result.stderr[-4000:]}"
        )
    return result


def main() -> int:
    system = platform.system().lower()
    if system not in {"linux", "darwin", "windows"}:
        raise SystemExit(f"Unsupported sandbox certification host: {system}")

    bin_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "native/rust/target/debug").resolve()
    suffix = ".exe" if system == "windows" else ""
    daemon = require_file(bin_dir / f"unfold-core-daemon{suffix}", "UNFOLD core daemon")
    corectl = require_file(bin_dir / f"unfold-corectl{suffix}", "UNFOLD core control client")
    sandbox_exec = require_file(bin_dir / f"unfold-sandbox-exec{suffix}", "UNFOLD sandbox launcher")
    pty_smoke = require_file(bin_dir / f"unfold-pty-host-smoke{suffix}", "UNFOLD PTY host smoke tool")

    env = os.environ.copy()
    env["UNFOLD_SANDBOX_EXEC"] = str(sandbox_exec)
    env["RUST_LOG"] = "warn"

    if system == "linux":
        if os.geteuid() != 0:
            raise SystemExit("Linux sandbox host test must run as root on a dedicated runner.")
        rootfs = Path(env.get("UNFOLD_SANDBOX_ROOTFS_DEFAULT", ""))
        cgroup_root = Path(env.get("UNFOLD_CGROUP_ROOT", "/sys/fs/cgroup/unfold-core"))
        if not rootfs.is_absolute() or not rootfs.is_dir():
            raise SystemExit("Set UNFOLD_SANDBOX_ROOTFS_DEFAULT to the provisioned default runner rootfs.")
        if not cgroup_root.is_absolute() or not cgroup_root.is_dir():
            raise SystemExit("UNFOLD_CGROUP_ROOT must be an existing delegated cgroup-v2 directory.")
        env["UNFOLD_CGROUP_ROOT"] = str(cgroup_root)
        env["UNFOLD_SANDBOX_UID"] = env.get("UNFOLD_SANDBOX_UID", "65534")
        env["UNFOLD_SANDBOX_GID"] = env.get("UNFOLD_SANDBOX_GID", "65534")
    elif system == "darwin":
        if not Path("/usr/bin/sandbox-exec").is_file():
            raise SystemExit("macOS sandbox-exec is unavailable on this host.")
    else:
        system_root = Path(env.get("SystemRoot", r"C:\Windows"))
        require_file(system_root / "System32" / "cmd.exe", "Windows command processor")

    with tempfile.TemporaryDirectory(prefix="unfold-sandbox-host-") as temporary:
        root = Path(temporary).resolve()
        workspace = root / "workspace"
        workspace.mkdir(mode=0o700)
        pty_workspace = root / "pty-workspace"
        pty_workspace.mkdir(mode=0o700)
        env["UNFOLD_CORE_DATABASE"] = str(root / "core.sqlite3")
        marker = "UNFOLD_SANDBOX_HOST_" + uuid.uuid4().hex
        proof_file = workspace / "sandbox-host-proof.txt"

        if system == "windows":
            env["UNFOLD_CORE_PIPE"] = r"\\.\pipe\unfold-core-" + uuid.uuid4().hex
            shell = Path(env.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
            # Record the current directory as well as writing the marker so
            # the host probe can distinguish an ACL failure from a bad CWD.
            command_text = windows_probe_command_text(marker)
            command = [str(shell), "/d", "/q", "/c", command_text]
        else:
            env["UNFOLD_CORE_SOCKET"] = str(root / "core.sock")
            if system == "linux":
                os.chown(workspace, int(env["UNFOLD_SANDBOX_UID"]), int(env["UNFOLD_SANDBOX_GID"]))
                os.chmod(workspace, 0o700)
                os.chown(pty_workspace, int(env["UNFOLD_SANDBOX_UID"]), int(env["UNFOLD_SANDBOX_GID"]))
                os.chmod(pty_workspace, 0o700)
                command = [
                    "/bin/sh", "-c",
                    f"printf '%s' '{marker}' > /workspace/sandbox-host-proof.txt; IFS= read -r observed < /workspace/sandbox-host-proof.txt; [ \"$observed\" = '{marker}' ] && printf '%s' \"$observed\"",
                ]
            else:
                escaped_path = str(proof_file).replace("'", "'\\''")
                command = [
                    "/bin/sh", "-c",
                    f"printf '%s' '{marker}' > '{escaped_path}'; IFS= read -r observed < '{escaped_path}'; [ \"$observed\" = '{marker}' ] && printf '%s' \"$observed\"",
                ]

        daemon_log = root / "daemon.log"
        with daemon_log.open("w", encoding="utf-8") as log:
            daemon_process = subprocess.Popen(
                [str(daemon)], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log
            )
            try:
                deadline = time.monotonic() + 45
                ready = False
                while time.monotonic() < deadline:
                    if daemon_process.poll() is not None:
                        raise SystemExit("UNFOLD core daemon exited during startup:\n" + daemon_log.read_text(errors="replace")[-4000:])
                    try:
                        run_command([str(corectl), "ping"], env, timeout=4)
                        ready = True
                        break
                    except (SystemExit, subprocess.TimeoutExpired):
                        time.sleep(0.25)
                if not ready:
                    raise SystemExit("UNFOLD core daemon did not become ready over native IPC.")

                execution = run_command(
                    [str(corectl), "exec", str(workspace), "default", command[0], *command[1:]],
                    env,
                    timeout=120,
                )
                response = json.loads(execution.stdout)
                if response.get("exit_code") != 0:
                    raise SystemExit("Sandbox command did not exit successfully: " + execution.stdout)
                if marker not in response.get("stdout", ""):
                    raise SystemExit("Sandbox output did not contain the expected marker.")
                if system == "windows":
                    output_lines = response.get("stdout", "").splitlines()
                    if len(output_lines) < 2:
                        raise SystemExit("Windows sandbox probe did not report its working directory and marker.")
                    observed_cwd = windows_normalize_path(output_lines[0])
                    if not windows_appcontainer_workspace_path_matches(observed_cwd, workspace.name):
                        raise SystemExit(
                            "Windows AppContainer did not start inside its profile-owned AC workspace: "
                            f"observed {observed_cwd}"
                        )
                if not proof_file.is_file():
                    raise SystemExit("Sandbox did not create the expected file in its assigned workspace.")
                observed_marker = proof_file.read_text(encoding="utf-8")
                if not marker_file_matches(observed_marker, marker):
                    raise SystemExit(
                        "Sandbox workspace marker did not match: "
                        f"expected {marker!r}, observed {observed_marker!r}"
                    )
                print(f"PASS: {system} native sandbox executed, returned output and wrote the test workspace.")
                pty_command = [str(pty_smoke), str(sandbox_exec), str(pty_workspace)]
                run_command(pty_command, env, timeout=90)
                run_command([str(corectl), "shutdown"], env, timeout=15)
                daemon_process.wait(timeout=15)
                return 0
            finally:
                if daemon_process.poll() is None:
                    daemon_process.terminate()
                    try:
                        daemon_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        daemon_process.kill()
                        daemon_process.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
