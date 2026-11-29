"""Optional server-side Plotly PNG rendering through Kaleido + admin Chrome."""

import base64
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

RENDER_TIMEOUT_SECONDS = 30


def kaleido_installed():
    return importlib.util.find_spec("kaleido") is not None


def _chrome_candidates():
    configured = os.environ.get("TO_REPORT_CHROME_PATH") or os.environ.get("BROWSER_PATH")
    if configured:
        yield Path(configured)
    for name in ("google-chrome", "chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            yield Path(found)
    if os.name == "nt":
        for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                     os.environ.get("LOCALAPPDATA")):
            if root:
                yield Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"


def find_chrome():
    """Return detected admin-installed Chrome diagnostics; never download it."""
    for path in _chrome_candidates():
        try:
            if not path.is_file():
                continue
            proc = subprocess.run([str(path), "--version"], capture_output=True,
                                  text=True, timeout=5, check=False)
            version = (proc.stdout or proc.stderr).strip()
            if proc.returncode == 0 and version:
                return {"found": True, "path": str(path), "version": version}
        except (OSError, subprocess.SubprocessError):
            continue
    return {"found": False, "path": "", "version": ""}


def rendering_status():
    chrome = find_chrome()
    return {"kaleido_installed": kaleido_installed(), "chrome": chrome,
            "available": kaleido_installed() and chrome["found"]}


def render_plotly_pngs(figures):
    """Render ordered Plotly figure JSON to PNG data URLs, or raise RuntimeError.

    Rendering is fully optional. Callers must catch errors and produce the
    disclosed chartless data-table output instead of failing scheduled reports.
    """
    status = rendering_status()
    if not status["kaleido_installed"]:
        raise RuntimeError("optional Kaleido package is not installed")
    if not status["chrome"]["found"]:
        raise RuntimeError("admin-installed Chrome/Chromium was not found")
    try:
        import kaleido
    except Exception as exc:  # pragma: no cover - depends on optional install
        raise RuntimeError(f"optional Kaleido import failed: {exc}") from exc
    rendered = {}
    for key, fig_json in (figures or {}).items():
        if not fig_json or fig_json == "null":
            continue
        try:
            figure = json.loads(fig_json)
            png = kaleido.calc_fig_sync(
                figure,
                opts={"format": "png", "width": 1200, "height": 675, "scale": 1},
                kopts={"path": status["chrome"]["path"],
                       "timeout": RENDER_TIMEOUT_SECONDS,
                       "mathjax": False})
        except Exception as exc:
            raise RuntimeError(f"Kaleido chart rendering failed for {key}: {exc}") from exc
        rendered[key] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return rendered
