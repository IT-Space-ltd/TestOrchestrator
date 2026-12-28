#!/usr/bin/env python3
"""Wait for the provisioned Buildbot master's PB and WWW listeners.

Scheduled-task creation success on Windows means only that the launcher was
queued; a tac/path failure can make the real master exit immediately. This
stdlib-only probe gives installers a durable post-start verification step.
"""

import argparse
import json
from pathlib import Path
import socket
import time


def port_from_spec(value, default: int) -> int:
    """Parse Buildbot endpoint notation such as
    ``tcp:9989:interface=0.0.0.0`` with a numeric fallback."""
    if isinstance(value, int) and value > 0:
        return value
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    parts = text.split(":")
    if len(parts) >= 2 and parts[0].lower() == "tcp" \
            and parts[1].isdigit():
        return int(parts[1])
    return default


def configured_ports(targets_path, pb_default=9989, www_default=8010) -> tuple:
    try:
        data = json.loads(Path(targets_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        data = {}
    return (
        port_from_spec(data.get("pb_port"), pb_default),
        port_from_spec(data.get("www_port"), www_default),
    )


def wait_for_listeners(host: str, ports, timeout_seconds: float) -> tuple:
    """Wait until every TCP port accepts a loopback connection.

    Returns the still-unavailable port set, empty on success.
    """
    deadline = time.monotonic() + timeout_seconds
    remaining = set(ports)
    while remaining:
        for port in tuple(remaining):
            try:
                with socket.create_connection((host, port), timeout=1):
                    remaining.discard(port)
            except OSError:
                pass
        if not remaining:
            return ()
        if time.monotonic() >= deadline:
            return tuple(sorted(remaining))
        time.sleep(0.25)
    return ()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", default="",
                        help="targets.json carrying Twisted port specs")
    parser.add_argument("--pb-port", type=int, default=9989)
    parser.add_argument("--www-port", type=int, default=8010)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args(argv)

    pb_port, www_port = args.pb_port, args.www_port
    if args.targets:
        pb_port, www_port = configured_ports(
            args.targets, pb_port, www_port)
    missing = wait_for_listeners(
        args.host, (pb_port, www_port), args.timeout)
    if missing:
        print("[buildbot-probe] listeners unavailable: "
              + ", ".join(str(port) for port in missing))
        return 2
    print(f"[buildbot-probe] PB {pb_port} and WWW {www_port} listening")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
