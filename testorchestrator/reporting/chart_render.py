"""Optional server-side Plotly PNG rendering through Kaleido + admin Chrome.

Hardening model (see Admin Manual "Optional Kaleido/Chrome setup"):

- the render browser gets a blackhole proxy so chart content cannot reach
  the network even if a malicious string smuggles script into the page;
- browser extensions are disabled and rendering is headless with a bounded
  timeout and no shell;
- each render batch uses a dedicated 0700 temporary directory that is
  deleted afterwards;
- figure strings containing anything resembling an HTML tag or a
  javascript:/data: URL are HTML-escaped wholesale before rendering, so a
  test/case name can never become live markup inside the render browser
  (our own figure templates never rely on pseudo-HTML formatting);
- MathJax stays disabled and Plotly.js is Kaleido's vendored local copy —
  no CDN is ever contacted;
- rendering is refused when the process runs as root unless explicitly
  overridden, because Chrome as root is disproportionately dangerous;
- Chrome's own sandbox stays OFF by default (choreographer default; Ubuntu
  user-namespace restrictions make it unreliable). Admins with a
  distro-packaged Chrome on a supporting distribution may opt in with
  TO_REPORT_CHROME_SANDBOX=1. The residual risk is documented in the manual.
"""

import base64
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

RENDER_TIMEOUT_SECONDS = 30

# Loopback port 9 (discard) is never a real proxy in practice; anything the
# render page tries to fetch dies there. CDP control uses a pipe, not TCP.
BLACKHOLE_PROXY = "127.0.0.1:9"

_TAG_LIKE = re.compile(r"</?[a-zA-Z]|javascript\s*:|data\s*:", re.IGNORECASE)


def sanitize_figure_text(value):
    """HTML-escape figure strings containing tag-like or URL-scheme content.

    Escaping renders the literal text (visually correct for data values)
    while guaranteeing no live markup can exist inside the render browser.
    """
    if not isinstance(value, str) or not _TAG_LIKE.search(value):
        return value
    # html.escape cannot neutralize bare scheme strings (no markup chars to
    # escape), so break javascript:/data: schemes textually first, then
    # escape any tag-like content wholesale.
    value = re.sub(r"(?i)(javascript|data)\s*:", r"\1 :", value)
    return html.escape(value, quote=True)


def sanitize_figure(node):
    """Recursively sanitize every string in a parsed Plotly figure."""
    if isinstance(node, dict):
        return {key: sanitize_figure(item) for key, item in node.items()}
    if isinstance(node, list):
        return [sanitize_figure(item) for item in node]
    return sanitize_figure_text(node)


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
    if hasattr(os, "geteuid") and os.geteuid() == 0 and not os.environ.get(
            "TO_REPORT_CHROME_ALLOW_ROOT"):
        raise RuntimeError(
            "refusing to render charts as root; run the service as an "
            "unprivileged user or set TO_REPORT_CHROME_ALLOW_ROOT=1")
    kopts = {"path": status["chrome"]["path"],
             "timeout": RENDER_TIMEOUT_SECONDS,
             "mathjax": False,
             "enable_extensions": False,
             "proxy_server": BLACKHOLE_PROXY}
    if os.environ.get("TO_REPORT_CHROME_SANDBOX") == "1":
        kopts["enable_sandbox"] = True
    rendered = {}
    tmp = tempfile.mkdtemp(prefix="to-render-")
    os.chmod(tmp, 0o700)
    kopts["tmp_dir"] = tmp
    try:
        for key, fig_json in (figures or {}).items():
            if not fig_json or fig_json == "null":
                continue
            try:
                figure = sanitize_figure(json.loads(fig_json))
                png = kaleido.calc_fig_sync(
                    figure,
                    opts={"format": "png", "width": 1200, "height": 675, "scale": 1},
                    kopts=dict(kopts))
            except Exception as exc:
                raise RuntimeError(f"Kaleido chart rendering failed for {key}: {exc}") from exc
            rendered[key] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rendered
