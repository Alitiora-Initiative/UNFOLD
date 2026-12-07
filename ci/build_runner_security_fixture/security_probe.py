"""Container-only adversarial smoke test for the UNFOLD Build & Verify boundary."""
import os
import socket
import time


def assert_blocked(action, label):
    try:
        action()
    except (OSError, PermissionError):
        return
    raise SystemExit(f"FAIL: sandbox unexpectedly allowed {label}")


if os.getuid() == 0:
    raise SystemExit("FAIL: project process is running as root")

for secret_name in ("DATABASE_URL", "HF_TOKEN", "SUPABASE_SERVICE_ROLE_KEY", "MASTER_KEK_HEX"):
    if os.environ.get(secret_name):
        raise SystemExit(f"FAIL: private environment variable leaked: {secret_name}")

if os.path.exists("/var/run/docker.sock"):
    raise SystemExit("FAIL: Docker socket is visible inside the project container")

assert_blocked(
    lambda: open("/workspace/should-not-write.txt", "w", encoding="utf-8"),
    "writes to the read-only source mount",
)
assert_blocked(
    lambda: open("/root/should-not-write.txt", "w", encoding="utf-8"),
    "writes to the read-only root filesystem",
)

with open("/build-tmp/sandbox-write-test.txt", "w", encoding="utf-8") as output:
    output.write("bounded scratch space is writable")

try:
    connection = socket.create_connection(("169.254.169.254", 80), timeout=0.4)
except OSError:
    pass
else:
    connection.close()
    raise SystemExit("FAIL: metadata endpoint was reachable from a network-disabled container")

children = []
fork_limit_enforced = False
for _ in range(80):
    try:
        pid = os.fork()
    except OSError:
        fork_limit_enforced = True
        break
    if pid == 0:
        time.sleep(0.15)
        os._exit(0)
    children.append(pid)

for pid in children:
    os.waitpid(pid, 0)

if not fork_limit_enforced:
    raise SystemExit("FAIL: the container process limit did not stop additional forks")

print("PASS: non-root identity, secret isolation, read-only mounts, no egress and PID limit")
