#!/usr/bin/env python3
"""Run a command under UNFOLD's bounded process watchdog."""
import argparse, sys
from app.bootstrap.process_watchdog import ProcessWatchdog

def main() -> int:
    parser = argparse.ArgumentParser(description="Supervise a child process without shell invocation.")
    parser.add_argument("--max-restarts", type=int, default=5)
    parser.add_argument("--base-delay", type=float, default=1.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(); command = list(args.command)
    if command and command[0] == "--": command.pop(0)
    if not command: parser.error("Provide a command after --.")
    return ProcessWatchdog(max_restarts=args.max_restarts, base_delay_seconds=args.base_delay).run(command)

if __name__ == "__main__": sys.exit(main())
