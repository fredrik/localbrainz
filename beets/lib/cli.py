"""Entry point of the harness inside the container: `python /harness/cli.py
<subcommand> [args]`. Started by ../harness, never directly on the host."""

from __future__ import annotations

import signal
import sys

COMMANDS = {
    "prepare-sample": "prepare_sample",
    "prepare-stubs": "prepare_stubs",
    "prepare-incoming": "prepare_incoming",
    "import": "run_import",
    "check-server": "check_server",
    "report": "report",
    "compare": "compare",
}


def _terminate(signum, _frame):
    # PID 1 of a container ignores SIGTERM unless a handler is installed.
    raise SystemExit(128 + signum)


def main() -> int:
    signal.signal(signal.SIGTERM, _terminate)
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(f"harness: unknown subcommand; expected one of {', '.join(COMMANDS)}",
              file=sys.stderr)
        return 2
    module = __import__(COMMANDS[sys.argv[1]])
    try:
        return int(module.main(sys.argv[2:]) or 0)
    except KeyboardInterrupt:
        print("harness: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
