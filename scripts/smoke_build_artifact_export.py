#!/usr/bin/env python3
"""Exercise a real stopped-container Build & Verify artifact handoff in CI."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from app.build_artifacts import package_artifacts, validate_artifact_archive


def run_smoke(image: str = "unfold-build-runner-native-ci") -> None:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker executable is required for the artifact smoke test.")

    repository = Path(__file__).resolve().parents[1]
    fixture = (repository / "ci" / "build_runner_native_fixture").resolve(strict=True)
    if not fixture.is_dir():
        raise RuntimeError("Native Build & Verify fixture directory is missing.")

    container = "unfold-artifact-smoke-" + uuid.uuid4().hex[:16]
    with tempfile.TemporaryDirectory(prefix="unfold-artifact-smoke-") as temporary:
        host_output = Path(temporary).resolve()
        artifact_tmpfs = (
            "/artifacts:rw,noexec,nosuid,nodev,size=40m,"
            "uid=65534,gid=65534,mode=0733"
        )
        command = [
            docker, "run", "--detach", "--pull=never",
            "--name", container,
            "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=64", "--memory=512m", "--memory-swap=512m",
            "--cpus=1", "--ulimit", "nofile=64:64",
            "--tmpfs", "/sandbox-tmp:rw,noexec,nosuid,nodev,size=64m,uid=65534,gid=65534,mode=0700",
            "--tmpfs", "/build-tmp:rw,exec,nosuid,nodev,size=128m,uid=65534,gid=65534,mode=0700",
            "--tmpfs", artifact_tmpfs,
            "--user", "65534:65534",
            "--workdir", "/workspace",
            "--mount", f"type=bind,source={fixture},target=/workspace,readonly",
            "--env", "HOME=/sandbox-tmp",
            "--env", "TMPDIR=/build-tmp",
            "--env", "UNFOLD_RUNNER_PROFILE=native",
            "--env", "UNFOLD_ARTIFACT_DIR=/artifacts",
            image,
        ]
        try:
            started = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if started.returncode != 0:
                raise RuntimeError(
                    "Could not start the isolated artifact smoke container: "
                    + (started.stderr or started.stdout)[-3000:]
                )

            waited = subprocess.run(
                [docker, "wait", container],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if waited.returncode != 0 or waited.stdout.strip() != "0":
                logs = subprocess.run(
                    [docker, "logs", container],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                raise RuntimeError(
                    "Native runner did not complete successfully. "
                    f"exit={waited.stdout.strip()!r}; "
                    f"logs={(logs.stdout + logs.stderr)[-4000:]}"
                )

            copied = subprocess.run(
                [docker, "cp", f"{container}:/artifacts/.", str(host_output)],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if copied.returncode != 0:
                raise RuntimeError(
                    "Could not copy artifacts from the stopped container: "
                    + (copied.stderr or copied.stdout)[-3000:]
                )

            binary = host_output / "native" / "unfold-native-program"
            if not binary.is_file():
                raise RuntimeError("The stopped container did not publish its native output binary.")
            result = package_artifacts(host_output)
            if result is None:
                raise RuntimeError("The native runner produced an empty artifact archive.")
            checked = validate_artifact_archive(
                result["archive"],
                expected_sha256=result["sha256"],
                expected_file_count=1,
            )
            if checked["file_count"] != 1 or checked["total_bytes"] != binary.stat().st_size:
                raise RuntimeError("Validated artifact metadata does not match the native output binary.")
            print(
                "PASS: stopped-container artifact export; "
                f"sha256={result['sha256']} files={result['file_count']} "
                f"bytes={result['total_bytes']}"
            )
        finally:
            subprocess.run(
                [docker, "rm", "--force", container],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="unfold-build-runner-native-ci")
    args = parser.parse_args()
    run_smoke(args.image)


if __name__ == "__main__":
    main()
