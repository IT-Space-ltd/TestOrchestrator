"""Isolated JUnit parser process entry point."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from .results import parse_junit

_PARSE_MEMORY_LIMIT_BYTES = 2 * 1024 * 1024 * 1024


def _apply_memory_limit() -> None:
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        unlimited = resource.RLIM_INFINITY
        hard_target = (_PARSE_MEMORY_LIMIT_BYTES if hard == unlimited
                       else min(hard, _PARSE_MEMORY_LIMIT_BYTES))
        if soft == unlimited or soft > hard_target:
            resource.setrlimit(resource.RLIMIT_AS, (hard_target, hard))
    except (ImportError, OSError, ValueError):
        pass


def _parent_watchdog(parent_pid: int) -> None:
    while True:
        if os.getppid() != parent_pid:
            os._exit(3)
        time.sleep(1.0)


def _case_json(case) -> dict:
    return {
        "name": case.name,
        "classname": case.classname,
        "status": case.status,
        "duration_s": case.duration_s,
        "message": case.message,
        "iteration": case.iteration,
        "attempt": case.attempt,
        "suite_id": case.suite_id,
        "suite_name": case.suite_name,
        "suite_timestamp": case.suite_timestamp,
        "suite_hostname": case.suite_hostname,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        return 2
    xml_path, output_path, parent_pid = argv[1], argv[2], int(argv[3])
    _apply_memory_limit()
    threading.Thread(target=_parent_watchdog, args=(parent_pid,),
                     daemon=True).start()
    try:
        parsed = parse_junit(Path(xml_path))
        payload = {
            "ok": True,
            "doc": {
                "cases": [_case_json(case) for case in parsed.cases],
                "producer_tests": parsed.producer_tests,
                "producer_failures": parsed.producer_failures,
                "producer_errors": parsed.producer_errors,
                "producer_skipped": parsed.producer_skipped,
                "partial": parsed.partial,
                "discrepant": parsed.discrepant,
                "suites": parsed.suites,
            },
        }
    except Exception as exc:  # noqa: BLE001 - serialized back to collector
        payload = {"ok": False, "error_type": type(exc).__name__,
                   "error": str(exc)}
    output = Path(output_path)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(json.dumps(payload, separators=(",", ":")),
                         encoding="utf-8")
    os.replace(temporary, output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
