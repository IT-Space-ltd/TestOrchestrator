"""Instance-local live progress sidecars for atomic copy jobs."""

from __future__ import annotations

import json
from pathlib import Path

from flask import current_app


def _progress_dir() -> Path:
    path = Path(current_app.instance_path) / "tm-copy-progress"
    path.mkdir(parents=True, exist_ok=True)
    return path


def copy_progress_path(run_id: str) -> Path:
    return _progress_dir() / f"{run_id}.json"


def write_copy_progress(run_id: str, done: int, total: int,
                        message: str = "running atomic copy") -> None:
    try:
        path = copy_progress_path(run_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "done": int(done), "total": int(total), "message": message,
        }, sort_keys=True))
        tmp.replace(path)
    except Exception:
        pass


def read_copy_progress(run_id: str):
    try:
        path = copy_progress_path(run_id)
        if not path.is_file():
            return None
        data = json.loads(path.read_text())
        return {
            "done": max(0, int(data.get("done") or 0)),
            "total": max(0, int(data.get("total") or 0)),
            "message": str(data.get("message") or ""),
        }
    except Exception:
        return None


def clear_copy_progress(run_id: str) -> None:
    try:
        copy_progress_path(run_id).unlink()
    except OSError:
        pass
    except Exception:
        pass
