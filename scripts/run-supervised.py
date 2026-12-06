#!/usr/bin/env python3
"""Run a command under UNFOLD's bounded process watchdog."""
import argparse
import sys

from app.bootstrap.process_watchdog import ProcessWatchdog, local_http_health_check


def main() -> int:
    parser = argparse.ArgumentParser(description="Supervise a child process without shell invocation.")
    parser.add_argument("--max-restarts", type=int, default=5)
    parser.add_argument("--base-delay", type=float, default=1.0)
    parser.add_argument("--health-url", help="Optional HTTP(S) health URL on localhost or a loopback IP.")
    parser.add_argument("--heartbeat-interval", type=float, default=5.0)
    parser.add_argument("--heartbeat-timeout", type=float, default=2.0)
    parser.add_argument("--heartbeat-failures", type=int, default=3)
    parser.add_argument("--startup-grace", type=float, default=30.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = list(args.command)
    if command and command[0] == "--":
        command.pop(0)
    if not command:
        parser.error("Provide a command after --.")
    try:
        probe = local_http_health_check(args.health_url, timeout_seconds=args.heartbeat_timeout) if args.health_url else None
        watchdog = ProcessWatchdog(
            max_restarts=args.max_restarts,
            base_delay_seconds=args.base_delay,
            heartbeat_check=probe,
            heartbeat_interval_seconds=args.heartbeat_interval,
            max_missed_heartbeats=args.heartbeat_failures,
            startup_grace_seconds=args.startup_grace,
        )
    except ValueError as exc:
        parser.error(str(exc))
    return watchdog.run(command)


if __name__ == "__main__":
    sys.exit(main())
