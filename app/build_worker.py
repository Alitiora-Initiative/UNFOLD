"""Dedicated-host Build & Verify worker.

Run this only on a separate, disposable worker host with Docker installed and
DATABASE_URL pointing at the same PostgreSQL database as the API. The worker
process has Docker-daemon privileges; generated containers do not.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess  # nosec B404 - worker invokes fixed Docker argv without a shell
import tempfile
import time
from uuid import uuid4

from app import build_jobs, capabilities, database
from app.project_schema import CodeProjectDocument
from pydantic import ValidationError

MAX_RUNTIME_SECONDS = 90
MAX_CONTAINER_OUTPUT_BYTES = 256_000
MAX_STORED_LOG_CHARS = 24_000


def _docker_path() -> str | None:
    """Resolve Docker once per invocation so PATH lookup cannot be spoofed downstream."""
    return shutil.which("docker")


def _kill_container(name: str) -> None:
    docker_bin = _docker_path()
    if not docker_bin:
        return
    try:
        subprocess.run(
            [docker_bin, "kill", name],  # nosec B603 - fixed argv, shell is never used
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _stage_snapshot(source_json: str, destination: Path) -> None:
    try:
        data = json.loads(source_json)
        document = CodeProjectDocument.model_validate(data)
    except (ValueError, TypeError, ValidationError) as exc:
        raise ValueError("The saved source snapshot could not be validated.") from exc

    total = 0
    for file in document.files:
        path = destination.joinpath(*file.path.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        # The staging folder is freshly created and is never shared with user input.
        if path.exists() or path.is_symlink():
            raise ValueError("The source snapshot contains colliding paths.")
        payload = file.content.encode("utf-8")
        total += len(payload)
        if total > 220_000:
            raise ValueError("The source snapshot exceeds the 220 KB limit.")
        with path.open("xb") as stream:
            stream.write(payload)


def _remove_previous_attempt(container_name: str) -> None:
    """Remove a container left behind by a worker crash before retrying the job."""
    try:
        docker_bin = _docker_path()
        if not docker_bin:
            return
        subprocess.run(
            [docker_bin, "rm", "-f", container_name],  # nosec B603 - fixed argv, shell is never used
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _docker_run_command(
    docker_bin: str,
    container_name: str,
    source_root: Path,
    image: str,
    profile: str,
) -> list[str]:
    """Construct the only permitted project-container invocation."""
    if profile not in capabilities.RUNNER_PROFILES:
        raise ValueError("The worker received an unregistered runner profile.")
    heavy_profile = profile in {"dotnet", "rust", "solidity"}
    typescript_profile = profile == "typescript"
    pids_limit = 128 if heavy_profile else 96 if typescript_profile else 64
    memory_limit = "1024m" if heavy_profile else "768m" if typescript_profile else "512m"
    nofile_limit = "1024:1024" if heavy_profile else "256:256" if typescript_profile else "64:64"
    build_tmp_size = "512m" if heavy_profile else "256m" if typescript_profile else "128m"
    return [
        docker_bin, "run", "--rm", "--init", "--pull=never", "--name", container_name,
        "--network=none", "--read-only",
        "--cap-drop=ALL", "--security-opt=no-new-privileges",
        f"--pids-limit={pids_limit}",
        f"--memory={memory_limit}", f"--memory-swap={memory_limit}",
        "--cpus=1", "--ulimit", f"nofile={nofile_limit}",
        "--tmpfs", "/sandbox-tmp:rw,noexec,nosuid,nodev,size=64m,uid=65534,gid=65534,mode=0700",
        "--tmpfs", f"/build-tmp:rw,exec,nosuid,nodev,size={build_tmp_size},uid=65534,gid=65534,mode=0700",
        "--user", "65534:65534", "--workdir", "/workspace",
        "--mount", f"type=bind,source={source_root},target=/workspace,readonly",
        "--env", "HOME=/sandbox-tmp",
        "--env", "TMPDIR=/build-tmp",
        "--env", "UNFOLD_RUNNER_PROFILE=" + profile,
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        "--env", "PYTHONUNBUFFERED=1",
        "--env", "CARGO_HOME=/build-tmp/cargo-home",
        "--env", "CARGO_NET_OFFLINE=true",
        "--env", "CARGO_INCREMENTAL=0",
        "--env", "CARGO_TARGET_DIR=/build-tmp/cargo-target",
        "--env", "NPM_CONFIG_OFFLINE=true",
        "--env", "FOUNDRY_OFFLINE=true",
        "--env", "FOUNDRY_SOLC=/usr/local/bin/solc",
        image,
    ]


def _verify_build_snapshot(job: dict) -> tuple[str, str, str]:
    """Verify the durable queue envelope before any Docker interaction."""
    if int(job.get("contract_version", 1)) != 1:
        raise ValueError("Unsupported build contract version.")
    snapshot_json = job.get("source_json")
    if not isinstance(snapshot_json, str):
        raise ValueError("The saved source snapshot is not serialized text.")
    snapshot = json.loads(snapshot_json)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("files"), list):
        raise ValueError("The saved source snapshot is malformed.")
    source_paths = [
        item.get("path", "")
        for item in snapshot["files"]
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    ]
    profile = capabilities.detect_runner_profile(source_paths)
    image = capabilities.runner_image(profile)
    snapshot_digest = hashlib.sha256(snapshot_json.encode("utf-8")).hexdigest()
    expected_digest = str(job.get("snapshot_digest") or "")
    if expected_digest and expected_digest != snapshot_digest:
        raise ValueError("The immutable source snapshot digest does not match the queued job.")
    expected_profile = str(job.get("runner_profile") or "")
    if expected_profile and expected_profile != profile:
        raise ValueError("The selected runner profile does not match the immutable source snapshot.")
    return snapshot_digest, profile, image


def run_isolated(
    job: dict,
    worker_id: str,
    *,
    heartbeat_interval: float = 10.0,
) -> dict:
    """Run the fixed verifier command with strict Docker isolation flags."""
    started = time.monotonic()
    job_suffix = "".join(ch for ch in str(job["id"]) if ch.isalnum())[:32]
    container_name = "unfold-build-" + job_suffix
    try:
        snapshot_digest, profile, image = _verify_build_snapshot(job)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "The saved source snapshot, digest or trusted runner profile could not be verified.",
            "error_code": "runner_profile_invalid",
        }

    docker_bin = _docker_path()
    if not docker_bin:
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "Docker executable was not found on the worker PATH.",
            "error_code": "docker_cli_missing",
            "snapshot_digest": snapshot_digest,
            "runner_profile": profile,
        }

    logs = bytearray()
    total_output = 0
    default_timeout = 180 if profile in {"dotnet", "rust", "solidity"} else MAX_RUNTIME_SECONDS
    try:
        configured_timeout = int(os.getenv("UNFOLD_BUILD_TIMEOUT_SECONDS", str(default_timeout)))
    except ValueError:
        configured_timeout = default_timeout
    timeout = max(10, min(configured_timeout, 180))
    last_heartbeat = time.monotonic()
    process = None
    _remove_previous_attempt(container_name)

    with tempfile.TemporaryDirectory(prefix="unfold-build-source-") as temp:
        source_root = Path(temp).resolve()
        try:
            _stage_snapshot(job["source_json"], source_root)
            # The runner uses a different unprivileged UID; expose only readable
            # staged source. The Docker bind mount itself is explicitly read-only.
            source_root.chmod(0o755)
            for staged_path in source_root.rglob("*"):
                staged_path.chmod(0o755 if staged_path.is_dir() else 0o644)
            command = _docker_run_command(
                docker_bin, container_name, source_root, image, profile
            )

            process = subprocess.Popen(  # nosec B603 - fixed Docker argv, shell defaults to False
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                close_fds=True,
            )
        except (OSError, ValueError) as exc:
            return {
                "status": "failed", "exit_code": None,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "logs": "Could not start the isolated runner: " + exc.__class__.__name__,
                "error_code": "docker_start_failed",
                "snapshot_digest": snapshot_digest,
                "runner_profile": profile,
            }

        error_code = None
        output_limit_hit = False
        cancelled = False
        timed_out = False
        last_cancel_check = 0.0
        try:
            while True:
                ready, _, _ = select.select([process.stdout], [], [], 0.5)
                if ready:
                    chunk = os.read(process.stdout.fileno(), 4096)
                    if chunk:
                        total_output += len(chunk)
                        if len(logs) < MAX_STORED_LOG_CHARS:
                            logs.extend(chunk[: MAX_STORED_LOG_CHARS - len(logs)])
                        if total_output > MAX_CONTAINER_OUTPUT_BYTES:
                            output_limit_hit = True
                            error_code = "output_limit"
                            _kill_container(container_name)
                    elif process.poll() is not None:
                        break

                now = time.monotonic()
                if now - started > timeout:
                    timed_out = True
                    error_code = "time_limit"
                    _kill_container(container_name)
                if now - last_heartbeat >= heartbeat_interval:
                    if not build_jobs.heartbeat_job(job["id"], worker_id):
                        cancelled = True
                        error_code = "worker_lease_lost"
                        _kill_container(container_name)
                    last_heartbeat = now
                if now - last_cancel_check >= 2.0:
                    last_cancel_check = now
                    try:
                        if build_jobs.cancellation_requested(job["id"], worker_id):
                            cancelled = True
                            error_code = "cancelled"
                            _kill_container(container_name)
                    except Exception:
                        # Losing database visibility must not leave unmonitored code running.
                        cancelled = True
                        error_code = "worker_database_unavailable"
                        _kill_container(container_name)

                if process.poll() is not None:
                    # Drain every byte already buffered by Docker before leaving.
                    while True:
                        try:
                            chunk = os.read(process.stdout.fileno(), 4096)
                        except OSError:
                            chunk = b""
                        if not chunk:
                            break
                        total_output += len(chunk)
                        if len(logs) < MAX_STORED_LOG_CHARS:
                            logs.extend(chunk[: MAX_STORED_LOG_CHARS - len(logs)])
                        if total_output > MAX_CONTAINER_OUTPUT_BYTES and not output_limit_hit:
                            output_limit_hit = True
                            error_code = "output_limit"
                    break
        finally:
            if process.poll() is None:
                _kill_container(container_name)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            if process.stdout:
                process.stdout.close()

        exit_code = process.returncode
        if cancelled:
            status = "cancelled"
        elif timed_out:
            status = "timed_out"
        elif output_limit_hit:
            status = "failed"
        elif exit_code == 0:
            status = "succeeded"
        else:
            status = "failed"

        if output_limit_hit:
            logs.extend(b"\nOutput limit exceeded; container stopped.")
        if timed_out:
            logs.extend(b"\nTime limit exceeded; container stopped.")
        if cancelled:
            logs.extend(b"\nCancellation requested; container stopped.")

        return {
            "status": status,
            "exit_code": exit_code,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "logs": ("Runner profile: " + profile + "\\n" + bytes(logs).decode("utf-8", errors="replace"))[-MAX_STORED_LOG_CHARS:],
            "error_code": error_code,
            "snapshot_digest": snapshot_digest,
            "runner_profile": profile,
        }


def run_worker(*, once: bool = False, poll_interval: float = 2.0) -> None:
    database.validate_configuration()
    if not database.is_postgres_configured():
        raise RuntimeError("Set DATABASE_URL to PostgreSQL before starting a Build & Verify worker.")
    # Fail before polling if the worker cannot reach the Docker daemon.
    docker_bin = _docker_path()
    if not docker_bin:
        raise RuntimeError("Docker executable was not found on the worker PATH.")
    subprocess.run(  # nosec B603 - fixed Docker health-check argv, no shell
        [docker_bin, "info"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=10,
        check=True,
    )
    worker_id = f"{os.uname().nodename[:40]}-{uuid4().hex[:12]}"
    print("UNFOLD Build & Verify worker started.", flush=True)
    while True:
        job = build_jobs.claim_next_job(worker_id)
        if job is None:
            if once:
                return
            time.sleep(max(0.5, min(float(poll_interval), 30.0)))
            continue
        result = run_isolated(job, worker_id)
        saved = build_jobs.finish_job(
            job["id"],
            worker_id,
            status=result["status"],
            exit_code=result["exit_code"],
            duration_ms=result["duration_ms"],
            logs=result["logs"],
            error_code=result["error_code"],
            snapshot_digest=result.get("snapshot_digest"),
            runner_profile=result.get("runner_profile"),
        )
        if not saved:
            print("Build job could not be settled after execution.", flush=True)
        if once:
            return


def main() -> None:
    parser = argparse.ArgumentParser(description="UNFOLD isolated Build & Verify worker")
    parser.add_argument("--once", action="store_true", help="Process at most one job, then exit.")
    parser.add_argument("--poll-interval", type=float, default=2.0)
    args = parser.parse_args()
    run_worker(once=args.once, poll_interval=args.poll_interval)


if __name__ == "__main__":
    main()
