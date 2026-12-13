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
import socket
import struct
import subprocess  # nosec B404 - all invocations use fixed argv without a shell
import sys  # nosec B404 - worker invokes fixed Docker argv without a shell
import tempfile
import time
import msgpack
import zlib
from uuid import uuid4

from app import build_artifacts, build_jobs, build_manifest, capabilities, database
from app.project_schema import CodeProjectDocument
from pydantic import ValidationError

MAX_RUNTIME_SECONDS = 90
MAX_CONTAINER_OUTPUT_BYTES = 256_000
MAX_STORED_LOG_CHARS = 24_000
ARTIFACT_TMPFS_SPEC = "/artifacts:rw,noexec,nosuid,nodev,size=40m,uid=65534,gid=65534,mode=0733"


def _docker_path() -> str | None:
    """Resolve Docker once per invocation so PATH lookup cannot be spoofed downstream."""
    return shutil.which("docker")


def _docker_image_id(docker_bin: str, image: str) -> str | None:
    """Return the immutable local Docker image ID without pulling or resolving tags remotely."""
    try:
        result = subprocess.run(  # nosec B603 - resolved Docker executable, queue-time validated image reference, fixed argv and no shell
            [docker_bin, "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    image_id = (result.stdout or "").strip()
    if result.returncode != 0 or not image_id.startswith("sha256:") or len(image_id) != 71:
        return None
    if any(character not in "0123456789abcdef" for character in image_id[7:]):
        return None
    return image_id


def _source_snapshot_sha256(job: dict) -> str | None:
    """Hash the exact validated JSON snapshot that the queue gave the worker."""
    source_json = job.get("source_json")
    if not isinstance(source_json, str):
        return None
    return hashlib.sha256(source_json.encode("utf-8")).hexdigest()


def _build_evidence(
    job: dict,
    *,
    backend: str,
    profile: str,
    **details,
) -> dict:
    """Create bounded provenance metadata; it is an integrity record, not a signature."""
    evidence = {
        "schema_version": 1,
        "snapshot_format": "unfold.build-snapshot.v1",
        "source_snapshot_sha256": _source_snapshot_sha256(job),
        "project_version": job.get("project_version"),
        "execution_backend": backend,
        "runner_profile": profile,
        "started_at": job.get("started_at"),
        "worker_attempt": job.get("attempts"),
    }
    evidence.update(details)
    return evidence


def _resolve_job_runner(job: dict) -> tuple[str, str, dict | None, str]:
    """Resolve only the runner identity frozen in the queued manifest.

    Legacy rows predating queue-time manifests retain a compatibility path,
    explicitly labelled as unmanifested. New rows fail closed on any digest,
    source, profile, image-reference or worker-configuration mismatch.
    """
    manifest = build_manifest.validate_build_manifest(job)
    if manifest is None:
        try:
            snapshot = json.loads(job["source_json"])
            source_paths = [
                item.get("path", "")
                for item in snapshot.get("files", [])
                if isinstance(item, dict) and isinstance(item.get("path"), str)
            ]
            profile = capabilities.detect_runner_profile(source_paths)
            image_reference = capabilities.runner_image(profile)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Legacy build job has no valid source or registered runner profile.") from exc
        return profile, image_reference, None, "legacy_unmanifested"

    profile = manifest["runner"]["profile"]
    image_reference = manifest["runner"]["image_reference"]
    configured_reference = capabilities.runner_image(profile)
    if configured_reference != image_reference:
        raise ValueError(
            "Worker runner image configuration differs from the queue-time build manifest."
        )
    return profile, image_reference, manifest, "verified"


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


def _copy_runner_artifacts(
    docker_bin: str,
    container_name: str,
    destination: Path,
) -> None:
    """Copy the capped output tmpfs only after the runner container has stopped."""
    try:
        result = subprocess.run(  # nosec B603 - fixed Docker executable/argv, no shell
            [docker_bin, "cp", f"{container_name}:/artifacts/.", str(destination)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Docker could not collect the stopped runner's artifact tmpfs.") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-1000:]
        raise RuntimeError("Docker artifact copy failed: " + detail)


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


CORE_MAGIC = 0x554E464C
CORE_VERSION = 1
CORE_HEADER = struct.Struct("!IBHII")
CORE_MAX_PAYLOAD = 16 * 1024 * 1024
CORE_MSG_PING = 1
CORE_MSG_SANDBOX_EXEC = 2
CORE_MSG_CANCEL = 13
CORE_MSG_ERROR = 12


def _core_socket_path() -> str:
    path = os.getenv("UNFOLD_CORE_SOCKET", os.path.join(tempfile.gettempdir(), "unfold.sock")).strip()
    if not path or not os.path.isabs(path):
        raise ValueError("UNFOLD_CORE_SOCKET must be an absolute Unix-domain socket path")
    return path


def _core_frame(message_type: int, payload: dict) -> bytes:
    packed = msgpack.packb(payload, use_bin_type=True, strict_types=True)
    if len(packed) > CORE_MAX_PAYLOAD:
        raise ValueError("UNFOLD core IPC payload exceeds 16 MiB")
    checksum = zlib.crc32(packed) & 0xFFFFFFFF
    return CORE_HEADER.pack(CORE_MAGIC, CORE_VERSION, message_type, len(packed), checksum) + packed


def _core_recv_exact(stream: socket.socket, count: int, on_timeout=None) -> bytes:
    output = bytearray()
    while len(output) < count:
        try:
            chunk = stream.recv(count - len(output))
        except socket.timeout:
            if on_timeout is not None:
                on_timeout()
            continue
        except InterruptedError:
            continue
        if not chunk:
            raise ConnectionError("UNFOLD core daemon closed an incomplete IPC frame")
        output.extend(chunk)
    return bytes(output)


def _core_recv_frame(stream: socket.socket, on_timeout=None) -> tuple[int, dict]:
    header = _core_recv_exact(stream, CORE_HEADER.size, on_timeout)
    magic, version, message_type, payload_length, expected_crc = CORE_HEADER.unpack(header)
    if magic != CORE_MAGIC or version != CORE_VERSION:
        raise ValueError("UNFOLD core daemon returned an invalid protocol header")
    if payload_length > CORE_MAX_PAYLOAD:
        raise ValueError("UNFOLD core daemon declared an oversized IPC payload")
    payload = _core_recv_exact(stream, payload_length, on_timeout)
    if (zlib.crc32(payload) & 0xFFFFFFFF) != expected_crc:
        raise ValueError("UNFOLD core daemon response CRC-32 did not match")
    value = msgpack.unpackb(payload, raw=False, strict_map_key=False)
    if not isinstance(value, dict):
        raise ValueError("UNFOLD core daemon response must be a MessagePack map")
    return message_type, value


def _core_send_cancel(request_id: str) -> None:
    path = _core_socket_path()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(5.0)
        stream.connect(path)
        stream.sendall(_core_frame(CORE_MSG_CANCEL, {"request_id": request_id}))
        message_type, response = _core_recv_frame(stream)
        if message_type == CORE_MSG_ERROR:
            raise RuntimeError("UNFOLD core daemon rejected cancellation: " + str(response))
        if not response:
            raise RuntimeError("UNFOLD core daemon returned an empty cancellation response")


def _core_daemon_ping() -> None:
    path = _core_socket_path()
    nonce = f"worker-{os.getpid()}-{time.time_ns()}"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(5.0)
        stream.connect(path)
        stream.sendall(_core_frame(CORE_MSG_PING, {"nonce": nonce}))
        message_type, response = _core_recv_frame(stream)
    if message_type != CORE_MSG_PING or response.get("nonce") != nonce:
        raise RuntimeError("UNFOLD core daemon ping did not return the matching nonce")


def _core_response_cancelled(response: dict, cancellation_state: dict) -> bool:
    """Preserve cancellation initiated by either the worker or the native daemon."""
    return bool(response.get("cancelled", False)) or any(
        bool(cancellation_state.get(key))
        for key in ("cancelled", "lease_lost", "database_unavailable")
    )


def _core_execution_outcome(
    response: dict,
    cancellation_state: dict,
    *,
    output_limit_hit: bool,
    error_code: str | None,
    exit_code: object,
) -> tuple[str, str | None, bool, bool]:
    """Resolve timeout/cancellation precedence for a native daemon result."""
    timed_out = bool(response.get("timed_out", False)) or bool(
        cancellation_state.get("timed_out")
    )
    cancelled = _core_response_cancelled(response, cancellation_state)
    if timed_out:
        # A worker-side deadline sends a daemon cancellation to stop execution.
        # Keep the externally visible outcome as a timeout, not a user cancel.
        status = "timed_out"
        error_code = "time_limit"
    elif cancelled:
        status = "cancelled"
        error_code = error_code or "cancelled"
    elif output_limit_hit or cancellation_state.get("cancel_failed"):
        status = "failed"
        if cancellation_state.get("cancel_failed") and error_code is None:
            error_code = "core_cancel_failed"
    elif exit_code == 0:
        status = "succeeded"
    else:
        status = "failed"
    if response.get("signal") is not None and error_code is None:
        error_code = "sandbox_signal"
    return status, error_code, timed_out, cancelled


def _core_runner_executable(profile: str) -> str:
    if profile == "default":
        return "/usr/local/bin/python"
    return "/usr/bin/python3"


def run_core_daemon_isolated(
    job: dict,
    worker_id: str,
    *,
    heartbeat_interval: float = 10.0,
) -> dict:
    """Execute a trusted runner image's Python verifier in the local isolated core daemon."""
    started = time.monotonic()
    request_id = f"build-{str(job['id'])}-{uuid4().hex}"
    try:
        profile, image_reference, manifest, manifest_status = _resolve_job_runner(job)
        socket_path = _core_socket_path()
    except (KeyError, TypeError, ValueError) as exc:
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "The queue-time build manifest, source snapshot, trusted runner configuration or core IPC configuration is invalid: " + str(exc),
            "error_code": "build_manifest_invalid",
        }

    timeout_defaults = {"default": 90, "native": 90, "go": 90, "dotnet": 180, "rust": 180, "typescript": 180, "solidity": 180}
    try:
        timeout_seconds = int(os.getenv("UNFOLD_BUILD_TIMEOUT_SECONDS", str(timeout_defaults[profile])))
    except ValueError:
        timeout_seconds = timeout_defaults[profile]
    timeout_seconds = max(10, min(timeout_seconds, 180))
    heavy_profile = profile in {"dotnet", "rust", "solidity"}
    typescript_profile = profile == "typescript"
    memory_bytes = 1024 * 1024 * 1024 if heavy_profile else 768 * 1024 * 1024 if typescript_profile else 512 * 1024 * 1024
    process_limit = 128 if heavy_profile else 96 if typescript_profile else 64
    file_limit = 1024 if heavy_profile else 256 if typescript_profile else 64
    build_tmp_size = "512m" if heavy_profile else "256m" if typescript_profile else "128m"
    runtime_path = {
        "go": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin",
        "rust": "/usr/local/cargo/bin:/usr/local/bin:/usr/bin:/bin",
        "dotnet": "/usr/share/dotnet:/usr/local/bin:/usr/bin:/bin",
        "default": "/usr/local/bin:/usr/bin:/bin",
        "native": "/usr/local/bin:/usr/bin:/bin",
        "typescript": "/usr/local/bin:/usr/bin:/bin",
        "solidity": "/usr/local/bin:/usr/bin:/bin",
    }[profile]
    evidence = _build_evidence(
        job,
        backend="core-daemon",
        profile=profile,
        runner_image_identity=None,
        runner_image_identity_status="not exposed by the native daemon",
        network_access=False,
        execution_limits={
            "timeout_seconds": timeout_seconds,
            "cpu_seconds": timeout_seconds,
            "memory_bytes": memory_bytes,
            "processes": process_limit,
            "open_files": file_limit,
            "temporary_build_storage": build_tmp_size,
            "output_bytes": MAX_CONTAINER_OUTPUT_BYTES,
        },
        sandbox_backend="linux-native-rootfs-cgroup-seccomp",
        build_manifest_sha256=job.get("build_manifest_sha256"),
        build_manifest_status=manifest_status,
        runner_image_reference=image_reference,
        runner_image_reference_source="queue_time_manifest" if manifest_status == "verified" else "legacy_worker_configuration",
    )

    if sys.platform != "linux":
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "The rootfs/cgroup core-daemon worker backend is supported only on its dedicated Linux execution host.",
            "error_code": "core_backend_platform_unsupported",
            "evidence": evidence,
        }

    logs = bytearray()
    stream = None
    output_limit_hit = False
    cancellation_state = {"cancelled": False, "lease_lost": False, "database_unavailable": False}
    last_heartbeat = time.monotonic()
    last_cancel_check = 0.0
    cancel_sent = False
    error_code = None

    def poll_worker_state() -> None:
        nonlocal last_heartbeat, last_cancel_check, cancel_sent, error_code
        now = time.monotonic()
        if now - last_heartbeat >= heartbeat_interval:
            if not build_jobs.heartbeat_job(job["id"], worker_id):
                cancellation_state["lease_lost"] = True
                error_code = "worker_lease_lost"
            last_heartbeat = now
        if now - last_cancel_check >= 2.0:
            last_cancel_check = now
            try:
                if build_jobs.cancellation_requested(job["id"], worker_id):
                    cancellation_state["cancelled"] = True
                    error_code = "cancelled"
            except Exception:
                cancellation_state["database_unavailable"] = True
                error_code = "worker_database_unavailable"
        must_cancel = any(cancellation_state.values()) or time.monotonic() - started >= timeout_seconds
        if must_cancel and not cancel_sent:
            cancel_sent = True
            if time.monotonic() - started >= timeout_seconds:
                cancellation_state["timed_out"] = True
                error_code = "time_limit"
            try:
                _core_send_cancel(request_id)
            except (OSError, ValueError, RuntimeError) as exc:
                cancellation_state["cancel_failed"] = True
                if error_code is None:
                    error_code = "core_cancel_failed"
                logs.extend(f"\nCore cancellation request failed: {exc.__class__.__name__}".encode())

    with tempfile.TemporaryDirectory(prefix="unfold-build-core-") as temp:
        workspace = Path(temp).resolve()
        try:
            _stage_snapshot(job["source_json"], workspace)
            workspace.chmod(0o777)
            for staged_path in workspace.rglob("*"):
                staged_path.chmod(0o777 if staged_path.is_dir() else 0o666)
            request = {
                "request_id": request_id,
                "runner_profile": profile,
                "workspace": str(workspace),
                "executable": _core_runner_executable(profile),
                "arguments": ["/opt/unfold-runner.py"],
                "environment": {
                    "PATH": runtime_path,
                    "HOME": "/sandbox-tmp",
                    "TMPDIR": "/build-tmp",
                    "TEMP": "/build-tmp",
                    "LANG": "C",
                    "LC_ALL": "C",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONUNBUFFERED": "1",
                    "UNFOLD_RUNNER_PROFILE": profile,
                    "CARGO_HOME": "/build-tmp/cargo-home",
                    "RUSTUP_HOME": "/usr/local/rustup",
                    "RUSTUP_TOOLCHAIN": "1.100.1",
                    "CARGO_NET_OFFLINE": "true",
                    "CARGO_INCREMENTAL": "0",
                    "CARGO_TARGET_DIR": "/build-tmp/cargo-target",
                    "NPM_CONFIG_OFFLINE": "true",
                    "FOUNDRY_OFFLINE": "true",
                    "FOUNDRY_SOLC": "/usr/local/bin/solc",
                    "GOPROXY": "off",
                    "GOSUMDB": "off",
                    "GOTOOLCHAIN": "local",
                    "GOWORK": "off",
                    "GOFLAGS": "-mod=readonly",
                    "GOCACHE": "/build-tmp/go-cache",
                    "GOMODCACHE": "/build-tmp/go-mod",
                    "DOTNET_CLI_HOME": "/sandbox-tmp/dotnet",
                    "DOTNET_NOLOGO": "1",
                    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
                    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
                    "NUGET_PACKAGES": "/build-tmp/nuget-packages",
                    "NUGET_XMLDOC_MODE": "skip",
                    "NODE_OPTIONS": "--max-old-space-size=128",
                },
                "limits": {
                    "timeout_ms": timeout_seconds * 1000,
                    "cpu_seconds": timeout_seconds,
                    "memory_bytes": memory_bytes,
                    "max_processes": process_limit,
                    "max_open_files": file_limit,
                    "max_output_bytes": MAX_CONTAINER_OUTPUT_BYTES,
                },
            }
            stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            stream.settimeout(0.5)
            stream.connect(socket_path)
            stream.sendall(_core_frame(CORE_MSG_SANDBOX_EXEC, request))
            message_type, response = _core_recv_frame(stream, poll_worker_state)
            stream.close()
        except (OSError, ValueError, TypeError, RuntimeError, ConnectionError) as exc:
            if stream is not None:
                stream.close()
            return {
                "status": "failed",
                "exit_code": None,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "logs": "Core-daemon execution failed closed: " + exc.__class__.__name__ + ": " + str(exc),
                "error_code": "core_execution_failed",
                "evidence": evidence,
            }

    if message_type == CORE_MSG_ERROR:
        return {
            "status": "failed", "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "logs": "Core-daemon rejected Build & Verify request: " + str(response),
            "error_code": "core_execution_rejected",
            "evidence": evidence,
        }
    if message_type != CORE_MSG_SANDBOX_EXEC or response.get("result") != "sandbox_execution":
        return {
            "status": "failed", "exit_code": None,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "logs": "Core-daemon returned an unexpected execution response.",
            "error_code": "core_response_invalid",
            "evidence": evidence,
        }

    stdout = response.get("stdout", "")
    stderr = response.get("stderr", "")
    if not isinstance(stdout, str):
        stdout = str(stdout)
    if not isinstance(stderr, str):
        stderr = str(stderr)
    combined = (stdout + ("\n" if stdout and stderr else "") + stderr).encode("utf-8", errors="replace")
    truncated = bool(response.get("output_truncated", False)) or len(combined) > MAX_CONTAINER_OUTPUT_BYTES
    if truncated:
        output_limit_hit = True
        error_code = "output_limit"
    logs.extend(combined[:MAX_STORED_LOG_CHARS])
    exit_code = response.get("exit_code")
    status, error_code, timed_out, cancelled = _core_execution_outcome(
        response,
        cancellation_state,
        output_limit_hit=output_limit_hit,
        error_code=error_code,
        exit_code=exit_code,
    )
    if response.get("output_truncated"):
        logs.extend(b"\nSandbox output was truncated at the configured capture limit.")
    return {
        "status": status,
        "exit_code": exit_code if isinstance(exit_code, int) else None,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "logs": ("Runner profile: " + profile + "\n" + logs.decode("utf-8", errors="replace"))[-MAX_STORED_LOG_CHARS:],
        "error_code": error_code,
        "evidence": evidence,
    }


def run_isolated(
    job: dict,
    worker_id: str,
    *,
    heartbeat_interval: float = 10.0,
) -> dict:
    """Run the fixed verifier command with the explicitly configured isolated backend."""
    backend = os.getenv("UNFOLD_BUILD_EXECUTION_BACKEND", "docker").strip().lower()
    if backend == "core-daemon":
        return run_core_daemon_isolated(job, worker_id, heartbeat_interval=heartbeat_interval)
    if backend != "docker":
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "UNFOLD_BUILD_EXECUTION_BACKEND must be docker or core-daemon.",
            "error_code": "execution_backend_invalid",
        }
    started = time.monotonic()
    job_suffix = "".join(ch for ch in str(job["id"]) if ch.isalnum())[:32]
    container_name = "unfold-build-" + job_suffix
    docker_bin = _docker_path()
    if not docker_bin:
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "Docker executable was not found on the worker PATH.",
            "error_code": "docker_cli_missing",
        }
    try:
        profile, image, manifest, manifest_status = _resolve_job_runner(job)
    except (KeyError, TypeError, ValueError) as exc:
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "The queue-time build manifest, source snapshot or trusted runner configuration is invalid: " + str(exc),
            "error_code": "build_manifest_invalid",
        }

    image_id = _docker_image_id(docker_bin, image)
    evidence = _build_evidence(
        job,
        backend="docker",
        profile=profile,
        runner_image=image,
        runner_image_id=image_id,
        network_access=False,
        build_manifest_sha256=job.get("build_manifest_sha256"),
        build_manifest_status=manifest_status,
        runner_image_reference_source="queue_time_manifest" if manifest_status == "verified" else "legacy_worker_configuration",
    )
    if image_id is None:
        return {
            "status": "failed", "exit_code": None, "duration_ms": 0,
            "logs": "The configured runner image is not available locally with a valid immutable image ID. Images are never pulled by a build job.",
            "error_code": "docker_runner_image_missing",
            "evidence": evidence,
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
        temp_root = Path(temp).resolve()
        source_root = temp_root / "source"
        artifact_root = temp_root / "artifacts"
        source_root.mkdir(mode=0o700)
        artifact_root.mkdir(mode=0o700)
        # This private directory belongs only to the worker. The container
        # writes to its capped internal tmpfs; docker cp fills this directory
        # only after the container has stopped.
        try:
            _stage_snapshot(job["source_json"], source_root)
            # The runner uses a different unprivileged UID; expose only readable
            # staged source. The Docker bind mount itself is explicitly read-only.
            source_root.chmod(0o755)
            for staged_path in source_root.rglob("*"):
                staged_path.chmod(0o755 if staged_path.is_dir() else 0o644)
            # Larger compiler/test toolchains get additional bounded resources;
            # all profiles retain the same no-network and non-root boundary.
            heavy_profile = profile in {"dotnet", "rust", "solidity"}
            typescript_profile = profile == "typescript"
            pids_limit = 128 if heavy_profile else 96 if typescript_profile else 64
            memory_limit = "1024m" if heavy_profile else "768m" if typescript_profile else "512m"
            nofile_limit = "1024:1024" if heavy_profile else "256:256" if typescript_profile else "64:64"
            build_tmp_size = "512m" if heavy_profile else "256m" if typescript_profile else "128m"
            evidence["execution_limits"] = {
                "timeout_seconds": timeout,
                "memory": memory_limit,
                "cpu_cores": 1,
                "processes": pids_limit,
                "open_files": nofile_limit,
                "temporary_build_storage": build_tmp_size,
                "output_bytes": MAX_CONTAINER_OUTPUT_BYTES,
                "artifact_files": build_artifacts.MAX_ARTIFACT_FILES,
                "artifact_file_bytes": build_artifacts.MAX_ARTIFACT_FILE_BYTES,
                "artifact_total_bytes": build_artifacts.MAX_ARTIFACT_TOTAL_BYTES,
                "artifact_archive_bytes": build_artifacts.MAX_ARTIFACT_ARCHIVE_BYTES,
            }
            evidence["security_boundary"] = {
                "network": "disabled",
                "root_filesystem": "read-only",
                "source_mount": "read-only",
                "artifact_mount": "40 MiB noexec tmpfs; daemon copies only after container exit",
                "container_user": "65534:65534",
                "capabilities": "all-dropped",
                "no_new_privileges": True,
            }
            command = [
                docker_bin, "run", "--pull=never", "--name", container_name,
                "--network=none", "--read-only",
                "--cap-drop=ALL", "--security-opt=no-new-privileges",
                f"--pids-limit={pids_limit}",
                f"--memory={memory_limit}", f"--memory-swap={memory_limit}",
                "--cpus=1", "--ulimit", f"nofile={nofile_limit}",
                "--tmpfs", "/sandbox-tmp:rw,noexec,nosuid,nodev,size=64m,uid=65534,gid=65534,mode=0700",
                "--tmpfs", f"/build-tmp:rw,exec,nosuid,nodev,size={build_tmp_size},uid=65534,gid=65534,mode=0700",
                "--user", "65534:65534", "--workdir", "/workspace",
                "--mount", f"type=bind,source={source_root},target=/workspace,readonly",
                "--tmpfs", ARTIFACT_TMPFS_SPEC,
                "--env", "UNFOLD_ARTIFACT_DIR=/artifacts",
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
                image_id,
            ]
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
                "evidence": evidence,
            }

        error_code = None
        output_limit_hit = False
        cancelled = False
        timed_out = False
        last_cancel_check = 0.0
        container_completed = False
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
                    container_completed = True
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
            if not container_completed:
                # Unexpected loop errors are fail-closed: discard the stopped
                # container without extracting potentially incomplete output.
                _remove_previous_attempt(container_name)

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

        artifact_result = None
        artifact_collection_rejected = False
        try:
            if status == "succeeded":
                _copy_runner_artifacts(docker_bin, container_name, artifact_root)
                artifact_result = build_artifacts.package_artifacts(artifact_root)
        except (OSError, RuntimeError, ValueError) as exc:
            # Never expose unvalidated runner output. A successful compile with
            # malformed/oversized output or failed copy-back is not a successful
            # artifact build. The 40 MiB tmpfs bounds host-side exposure.
            artifact_collection_rejected = True
            status = "failed"
            error_code = "artifact_output_invalid"
            logs.extend(
                ("\nArtifact collection refused runner output: " + str(exc)).encode(
                    "utf-8", errors="replace"
                )
            )
        finally:
            # No --rm flag is used: the stopped container remains until the
            # host has copied its tmpfs output, then is removed unconditionally.
            _remove_previous_attempt(container_name)
        retain_artifact = artifact_result is not None and status == "succeeded"
        if artifact_result is not None:
            evidence["artifacts"] = {
                "status": "validated" if retain_artifact else "validated_but_not_retained",
                "archive_sha256": artifact_result["sha256"],
                "archive_size_bytes": artifact_result["size_bytes"],
                "file_count": artifact_result["file_count"],
                "expanded_bytes": artifact_result["total_bytes"],
            }
        else:
            evidence["artifacts"] = {
                "status": "rejected" if artifact_collection_rejected else "no_compiled_outputs",
                "file_count": 0,
            }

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
            "evidence": evidence,
            "artifact_archive": artifact_result["archive"] if retain_artifact else None,
            "artifact_sha256": artifact_result["sha256"] if retain_artifact else None,
            "artifact_file_count": artifact_result["file_count"] if retain_artifact else None,
        }


def run_worker(*, once: bool = False, poll_interval: float = 2.0) -> None:
    # Both backends use Linux-specific worker mechanics: Docker's pipe reader
    # is monitored with select(2), and worker identity uses the Unix node name.
    # Reject unsupported hosts before touching the database or claiming jobs.
    if sys.platform != "linux":
        raise RuntimeError(
            "UNFOLD Build & Verify workers must run on a dedicated Linux execution host."
        )
    database.validate_configuration()
    if not database.is_postgres_configured():
        raise RuntimeError("Set DATABASE_URL to PostgreSQL before starting a Build & Verify worker.")
    backend = os.getenv("UNFOLD_BUILD_EXECUTION_BACKEND", "docker").strip().lower()
    if backend == "core-daemon":
        if sys.platform != "linux":
            raise RuntimeError("The core-daemon Build & Verify backend requires its dedicated Linux execution host.")
        _core_daemon_ping()
    elif backend == "docker":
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
    else:
        raise RuntimeError("UNFOLD_BUILD_EXECUTION_BACKEND must be docker or core-daemon.")
    worker_id = f"{os.uname().nodename[:40]}-{uuid4().hex[:12]}"
    print("UNFOLD Build & Verify worker started.", flush=True)
    while True:
        job = build_jobs.claim_next_job(worker_id)
        if job is None:
            if once:
                return
            time.sleep(max(0.5, min(float(poll_interval), 30.0)))
            continue
        if backend == "core-daemon":
            result = run_core_daemon_isolated(job, worker_id)
        else:
            result = run_isolated(job, worker_id)
        saved = build_jobs.finish_job(
            job["id"],
            worker_id,
            status=result["status"],
            exit_code=result["exit_code"],
            duration_ms=result["duration_ms"],
            logs=result["logs"],
            error_code=result["error_code"],
            evidence=result.get("evidence"),
            artifact_archive=result.get("artifact_archive"),
            artifact_sha256=result.get("artifact_sha256"),
            artifact_file_count=result.get("artifact_file_count"),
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
