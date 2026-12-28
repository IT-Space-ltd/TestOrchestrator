#!/usr/bin/env python3
"""One-command Windows release build — FULL controller installer.

    python build-scripts\\build_windows.py

GPL redistribution gate (same as the Linux build — the payload embeds
the GPL'd Buildbot stack):
  - TO_BUILDBOT_GPL_APPROVED=1   customer-redistribution approval
                                 (recorded in the manifest)
  - TO_BUILDBOT_INTERNAL_BUILD=1 internal-only packaging test —
                                 builds everything but marks the
                                 artifact NOT approved for
                                 distribution

Prerequisites (the only ones):
  - a repository checkout of TestOrchestrator
  - Python >= 3.12 on PATH (venv module included)
  - network access for pinned assets not already cached
  - NSIS (makensis) — auto-installed via choco when present, else an
    actionable error explains the install

No git-bash, curl, unzip, or sha256sum needed — staging is pure Python.

Produces in dist/release/windows/:
  arktos-cryosphere-<ver>-windows-amd64-setup-UNSIGNED.exe
    — the full controller: portal (Cheroot in-process frontend +
      loopback Waitress), embedded Python, vendored wheels,
      Buildbot 4.3.0 runtime (master + to-local + to-ssh-dispatcher
      workers on Task Scheduler), the bundled remote-worker installer,
      and the matching corresponding-source archive.

Never tags, publishes, or touches git state.
"""
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

REQUIREMENTS_TXT = 'requirements.txt'

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (ASSETS, BUILD_ROOT, BuildError, Log, PARAMIKO_VERSION,
                     REPO, build_buildbot_worker_installer,
                     build_corresponding_sources, build_linux_worker_bundle,
                     clean_release_dir,
                     ensure_makensis, ensure_pip, fetch,
                     finalise, git_info, release_version, run,
                     unzip_safely, venv_python)

PAYLOAD = REPO / "packaging" / "windows" / "app-payload"


def _load_install_payload_module():
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        "to_install_payload",
        REPO / "testorchestrator" / "install_payload.py")
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


INSTALL_PAYLOAD = _load_install_payload_module()

# Mirrors packaging/windows/app-installer.nsi payload expectations.
APP_COPY = [
    "testorchestrator", "migrations", "wsgi.py", "run_worker.py",
    REQUIREMENTS_TXT, "release", "deploy", "scripts", "docs",
    "Manuals-Doc", "assets", "README.md", "CHANGELOG.md", "install.sh",
    "examples",
    # distributed ingestion client — /system/integrations/client
    # resolves <payload>/tools/ingest-client/to_ingest.py (ci_routes.py);
    # omitted it 404s on Windows installs exactly as on pre-fix Linux
    "tools/ingest-client",
]
# Vendored reporting-labs lands under 3rdparty/ — the same location the
# app's vendored-source bootstrap resolves in every installed layout.
VENDORED_RL = ("3rdparty/reporting_labs", "3rdparty/reporting_labs")

# Files that must NOT appear in the payload — the 2.5 controller ships
# no external proxy or legacy orchestrator component.
FORBIDDEN = ("dagu", "caddy", "Caddyfile", "provision_dagu.py")


def _stage_embedded_python(dest: Path, dl: Path, log: Log) -> None:
    unzip_safely(fetch(ASSETS["python_embed_windows"]["url"],
                       dl / "python-embed.zip",
                       ASSETS["python_embed_windows"]["sha256"], log),
                 dest)


def _wheels_to_site_packages(vpy: Path, specs: list, sp_dir: Path,
                             work: Path, log: Log) -> None:
    wheels = work / "wheels"
    run([str(vpy), "-m", "pip", "download", "--platform", "win_amd64",
         "--only-binary=:all:", "--python-version", "3.12",
         *specs, "-d", str(wheels)], log)
    sp_dir.mkdir(parents=True, exist_ok=True)
    for whl in sorted(wheels.glob("*.whl")):
        unzip_safely(whl, sp_dir)
    shutil.rmtree(wheels)


def _copy_application_source():
    for item in APP_COPY:
        src = REPO / item
        dst = PAYLOAD / item
        if not src.exists():
            raise BuildError(f"payload source missing: {item}")
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".pytest_cache", "instance"))
        else:
            shutil.copy2(src, dst)


def _copy_validation_test_evidence():
    for item in INSTALL_PAYLOAD.GX_TEST_FILES:
        src = REPO / item
        if not src.is_file():
            raise BuildError(f"validation evidence test missing: {item}")
        dst = PAYLOAD / item
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _finalise_embedded_python_paths(python_dir: Path, entries: tuple[str, ...]):
    pth = python_dir / "python312._pth"
    if not pth.is_file():
        raise BuildError(f"embedded python path file missing: {pth}")
    lines = pth.read_text(encoding="utf-8").splitlines()
    for entry in entries:
        if entry not in lines:
            lines.append(entry)
    pth.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def write_installation_manifest(payload_root: Path, *, name: str,
                                version: str, build: str) -> int:
    entries = []
    for path in sorted(payload_root.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(payload_root).as_posix()
        if rel == "release/installation-manifest.json":
            continue
        digest, size = _sha256_file(path)
        entry = {
            "path": rel,
            "sha256": digest,
            "size": size,
            "category": rel.split("/", 1)[0],
            "type": "symlink" if path.is_symlink() else "file",
        }
        if path.is_symlink():
            entry["link"] = str(path.readlink())
        entries.append(entry)
    manifest = {
        "format_version": 1,
        "kind": "arktos-cryosphere-installation-manifest",
        "name": name,
        "version": version,
        "build": build,
        "platform": "windows-amd64",
        "path_semantics": "relative to installed payload root",
        "verification_scope": "every file listed here is expected at the same relative path below the installed payload root",
        "files": entries,
    }
    target = payload_root / "release" / "installation-manifest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, sort_keys=True,
                                 separators=(",", ":")), encoding="utf-8")
    return len(entries)


def _stamp_payload_release_json(log):
    # Stamp the packaged release.json with the real build identity — the
    # same per-build contract as scripts/build_bundle.py on Linux.
    import json as _json
    from datetime import datetime as _dt, timezone as _tz
    meta_path = PAYLOAD / "release" / "release.json"
    meta = _json.loads(meta_path.read_text(encoding="utf-8"))
    commit = git_info()["commit"]
    short = commit[:12] if commit != "unknown" else "unknown"
    meta["build"] = short
    meta["source_rev"] = short
    meta["built_at"] = _dt.now(_tz.utc).isoformat(timespec="seconds")
    meta_path.write_text(_json.dumps(meta, indent=2) + "\n",
                         encoding="utf-8")
    log.write(f"  release.json stamped: build {short}")


def _copy_vendored_reporting_assets():
    src, dst = REPO / VENDORED_RL[0], PAYLOAD / VENDORED_RL[1]
    if not src.is_dir():
        raise BuildError(f"payload source missing: {VENDORED_RL[0]}")
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc"))
    for extra in ("3rdparty/licenses", "3rdparty/corresponding-sources",
                  "3rdparty/CORRESPONDING-SOURCES.txt"):
        src, dst = REPO / extra, PAYLOAD / extra
        if not src.exists():
            raise BuildError(f"payload source missing: {extra}")
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _copy_worker_download_assets():
    pkg_win = PAYLOAD / "packaging" / "windows"
    pkg_win.mkdir(parents=True, exist_ok=True)
    patterns = ("Arktos-Cryosphere-Buildbot-Worker-Setup-*.exe",
                "Arktos-Cryosphere-Buildbot-Worker-*-linux-x86_64.tar.gz",
                "Arktos-Cryosphere-Buildbot-Sources-*.tar.gz")
    for pattern in patterns:
        matches = sorted((REPO / "packaging" / "windows").glob(pattern))
        if len(matches) != 1:
            raise BuildError(
                f"expected exactly one {pattern} under packaging/windows "
                f"— found {[m.name for m in matches]} "
                "(build it before staging)")
        shutil.copy2(matches[0], pkg_win / matches[0].name)


def _stage_buildbot_runtime(vpy, dl, log):
    bbver = ASSETS["buildbot_worker"]["version"]
    _stage_embedded_python(PAYLOAD / "buildbot-py" / "python", dl, log)
    _wheels_to_site_packages(
        vpy,
        [f"buildbot[bundled]=={bbver}", f"buildbot-worker=={bbver}",
         f"buildbot-www=={bbver}", f"paramiko=={PARAMIKO_VERSION}",
         "pywin32"],
        PAYLOAD / "buildbot-py" / "site-packages",
        PAYLOAD / "buildbot-py", log)
    # pywin32 is normally activated by its post-install script. Keep the
    # two runtime DLLs beside python.exe in the supported portable shape.
    pywin32_dlls = (PAYLOAD / "buildbot-py" / "site-packages" /
                    "pywin32_system32")
    bb_python = PAYLOAD / "buildbot-py" / "python"
    for dll in ("pythoncom312.dll", "pywintypes312.dll"):
        src = pywin32_dlls / dll
        if not src.exists():
            raise BuildError(f"pywin32 payload DLL missing: {src}")
        shutil.copy2(src, bb_python / dll)
    _finalise_embedded_python_paths(
        bb_python, ("..\\site-packages", "..\\site-packages\\win32",
                    "..\\site-packages\\win32\\lib"))


def stage_app_payload(vpy: Path, dl: Path, log: Log) -> None:
    if PAYLOAD.exists():
        shutil.rmtree(PAYLOAD)
    for d in ("python", "site-packages", "buildbot-py"):
        (PAYLOAD / d).mkdir(parents=True, exist_ok=True)

    log.write("  python embeddable (app interpreter)")
    _stage_embedded_python(PAYLOAD / "python", dl, log)
    _finalise_embedded_python_paths(
        PAYLOAD / "python", ("..\\site-packages", ".."))

    log.write("  application source")
    _copy_application_source()
    _copy_validation_test_evidence()
    shutil.copy2(REPO / "packaging" / "windows" / "it.ico",
                 PAYLOAD / "it.ico")
    # Stamp the packaged release.json with the real build identity —
    # the same per-build contract as scripts/build_bundle.py on Linux:
    # copying the repo stamp verbatim would embed whichever commit
    # last ran stamp_release.py, not the commit being packaged.
    _stamp_payload_release_json(log)

    _copy_vendored_reporting_assets()

    log.write("  worker-download assets served by the installed portal")
    # Same contract as the Linux tarball: the portal serves the bundled
    # Buildbot-worker NSIS installer AND its corresponding-source
    # archive from the installed payload — never fetched remotely.
    _copy_worker_download_assets()

    log.write("  win_amd64 wheels -> site-packages (pinned requirements)")
    _wheels_to_site_packages(
        vpy, ["-r", str(REPO / REQUIREMENTS_TXT)],
        PAYLOAD / "site-packages", PAYLOAD, log)

    log.write("  buildbot-py: embeddable python + buildbot 4.3.0 wheels "
              "(master + workers + paramiko)")
    _stage_buildbot_runtime(vpy, dl, log)

    version = release_version()
    build = git_info()["short"]
    count = write_installation_manifest(
        PAYLOAD, name=f"arktos-cryosphere-{version}-windows-amd64",
        version=version, build=build)
    log.write(f"  installation manifest: {count} payload files covered")


REQUIRED_PAYLOAD_PATHS = (
    "python/python.exe",
    "testorchestrator/templates", "testorchestrator/static",
    "migrations", "wsgi.py", "run_worker.py", REQUIREMENTS_TXT,
    "release/release.json", "scripts/provision_buildbot.py",
    "scripts/init_env.py", "scripts/to_ssh_exec.py",
    "deploy/buildbot/master.cfg", "3rdparty/reporting_labs/__init__.py",
    "3rdparty/reporting_labs/LICENSE", "3rdparty/CORRESPONDING-SOURCES.txt",
    "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz",
    "3rdparty/licenses/fpdf2-2.9.0-LICENSE.txt",
    "3rdparty/licenses/python-docx-1.2.0-LICENSE.txt",
    "3rdparty/licenses/lxml-6.2.1-LICENSE.txt",
    "3rdparty/licenses/openpyxl-3.1.5-LICENSE.txt",
    "3rdparty/licenses/et-xmlfile-2.0.0-LICENSE.txt",
    "testorchestrator/export_assets/fonts/DejaVuSans.ttf",
    "testorchestrator/export_assets/fonts/DejaVuSans-Bold.ttf",
    "buildbot-py/python/python.exe",
    "buildbot-py/python/pythoncom312.dll",
    "buildbot-py/python/pywintypes312.dll",
    "buildbot-py/site-packages/win32/win32api.pyd",
    "buildbot-py/site-packages/win32/win32security.pyd",
    "Manuals-Doc/Admin-Manual.md", "Manuals-Doc/User-Manual.md",
    *INSTALL_PAYLOAD.REQUIRED_PAYLOAD_FILES)

REQUIRED_PAYLOAD_PATTERNS = (
    "packaging/windows/Arktos-Cryosphere-Buildbot-Worker-Setup-*.exe",
    "packaging/windows/Arktos-Cryosphere-Buildbot-Worker-*-linux-x86_64.tar.gz",
    "packaging/windows/Arktos-Cryosphere-Buildbot-Sources-*.tar.gz")


def _requirement_names():
    # extras syntax (`psycopg[binary]==x`) is an install-time selector,
    # not part of the installed module name — strip it or the verifier
    # never matches the psycopg/ directory the extra pulls in.
    return [l.split("[")[0].split("==")[0].split(">=")[0].strip()
            for l in (PAYLOAD / REQUIREMENTS_TXT).read_text().splitlines()
            if l.strip() and not l.startswith(("#", "-"))]


def _canonical_package_name(name):
    return re.sub(r"[-_.]+", "_", name.lower())


def _site_package_names(path):
    if not path.exists():
        return set()
    names = set()
    for entry in path.iterdir():
        names.add(entry.name.lower())
        if entry.is_dir() and not entry.name.endswith(
                (".dist-info", ".data")):
            for child in entry.iterdir():
                if child.is_dir() or child.suffix.lower() == ".py":
                    names.add(f"{entry.name}/{child.name}".lower())
    return names


def _site_package_artifact_name(entry):
    artifact = entry.lower().replace("\\", "/")
    if artifact.endswith(".dist-info"):
        leaf = artifact.rsplit("/", 1)[-1]
        return _canonical_package_name(leaf.split("-", 1)[0])
    if artifact.endswith(".py"):
        artifact = artifact[:-3]
    return re.sub(r"[-_./]+", "_", artifact)


def _missing_python_packages(sitepack, names, prefix=""):
    artifacts = {_site_package_artifact_name(entry) for entry in sitepack}
    missing = []
    for name in names:
        if _canonical_package_name(name) not in artifacts:
            missing.append(prefix + name)
    return missing


def check_payload(log: Log) -> dict:
    """Completeness gate before makensis — the controller payload must
    contain every runtime the installer registers."""
    missing = [rel for rel in REQUIRED_PAYLOAD_PATHS
               if not (PAYLOAD / rel).exists()]
    missing += [pattern for pattern in REQUIRED_PAYLOAD_PATTERNS
                if not list(PAYLOAD.glob(pattern))]
    # the buildbot runtime dir must carry the console-entry-point
    # packages the .cmd launchers invoke
    bb_sp = _site_package_names(PAYLOAD / "buildbot-py" / "site-packages")
    missing += _missing_python_packages(
        bb_sp, ("buildbot", "buildbot_worker", "buildbot_www", "paramiko"),
        prefix="buildbot-py/site-packages:")

    req_names = _requirement_names()
    # match package dirs, dist-info dirs, and single-module .py files —
    # dist names normalise to underscores but installed names vary
    # (argon2-cffi -> argon2/, typing_extensions -> typing_extensions.py).
    sp = _site_package_names(PAYLOAD / "site-packages")
    missing += _missing_python_packages(sp, req_names,
                                        prefix="site-packages:")

    # no legacy orchestrator/proxy component may ride along
    missing += [str(p.relative_to(PAYLOAD)) for p in PAYLOAD.rglob("*")
                if any(tok in p.name.lower() for tok in ("dagu", "caddy"))]
    if missing:
        raise BuildError("app payload incomplete:\n  "
                         + "\n  ".join(missing))
    size = sum(f.stat().st_size for f in PAYLOAD.rglob("*") if f.is_file())
    log.write(f"  payload COMPLETE: {size / 1e6:.0f} MB staged")
    return {"name": "payload-completeness", "ok": True,
            "detail": f"{len(req_names)} requirement packages + "
                      f"buildbot runtime present; {size} bytes staged"}


def main() -> int:
    log = Log("windows")
    try:
        log.step("Arktos Cryosphere Windows release build")
        gi = git_info()
        ver = release_version()
        log.write(f"version {ver} | {gi['branch']}@{gi['short']}"
                  f"{' DIRTY' if gi['dirty'] else ''}")
        if gi["commit"] == "unknown":
            raise BuildError("not a git checkout — build from a clone")
        clean_release_dir("windows")
        vpy = venv_python(BUILD_ROOT / "windows", log)
        dl = BUILD_ROOT / "downloads"
        dl.mkdir(parents=True, exist_ok=True)
        makensis = ensure_makensis(log)

        gpl_approved = os.environ.get("TO_BUILDBOT_GPL_APPROVED") == "1"
        internal_build = (os.environ.get("TO_BUILDBOT_INTERNAL_BUILD")
                          == "1")
        if not (gpl_approved or internal_build):
            raise BuildError(
                "the Windows controller installer embeds the GPL'd "
                "Buildbot stack — set TO_BUILDBOT_GPL_APPROVED=1 after "
                "GPL redistribution approval (or "
                "TO_BUILDBOT_INTERNAL_BUILD=1 for internal packaging "
                "tests)")

        log.step("1/5 compile buildbot-worker installer (unsigned)"
                 + ("" if gpl_approved else " [INTERNAL TEST ONLY]"))
        worker_exe = build_buildbot_worker_installer(
            BUILD_ROOT / "windows", log)

        log.step("2/5 build corresponding-source archive + linux "
                 "worker bundle")
        sources_tar = build_corresponding_sources(
            BUILD_ROOT / "windows", log)
        build_linux_worker_bundle(
            BUILD_ROOT / "windows", log)

        log.step("3/5 stage application payload")
        stage_app_payload(vpy, dl, log)
        checks = [check_payload(log)]

        log.step("4/5 compile application installer (unsigned)")
        win = REPO / "packaging" / "windows"
        # only same-version outputs are refreshed — older local builds
        # are left alone (the bundle's own exclusion policy decides
        # what ships, not filename cleanup).
        for stale in win.glob(
                f"arktos-cryosphere-{ver}-windows-amd64-*.exe"):
            stale.unlink()
        run([makensis, "-V2", f"-DVERSION={ver}",
             "app-installer.nsi"], log, cwd=win)
        app_exes = sorted(win.glob(
            f"arktos-cryosphere-{ver}-windows-amd64-setup-UNSIGNED.exe"))
        if not app_exes:
            raise BuildError("makensis produced no app installer")
        log.write(f"  built {app_exes[0].name} "
                  f"({app_exes[0].stat().st_size:,} B, UNSIGNED)")

        log.step("5/5 verify + publish release outputs")
        bb_ver = ASSETS["buildbot_worker"]["version"]
        worker_ok = (f"Setup-{bb_ver}" in worker_exe.name)
        if not worker_ok:
            raise BuildError(f"worker installer {worker_exe.name} not "
                             f"aligned to buildbot {bb_ver}")
        checks.append({"name": "worker-version-alignment",
                       "detail": f"app + worker installers built; "
                                 f"worker embeds buildbot {bb_ver}",
                       "ok": True})
        checks.append({"name": "no-legacy-components",
                       "detail": "payload carries no dagu/caddy "
                                 "files, tasks, or config",
                       "ok": True})
        finalise(log, "windows", gi, [app_exes[0], sources_tar],
                 {"gpl_redistribution": (
                     "approved" if gpl_approved else
                     "INTERNAL TEST ONLY — not approved for "
                     "distribution"),
                  "signing": "UNSIGNED — no signing identity "
                             "configured; installers are "
                             "labelled unsigned",
                  "worker_assets": {
                      "buildbot_version": bb_ver,
                      "bundled_worker_installer": worker_exe.name,
                      "note": "worker installer is built and "
                              "bundled INSIDE the app installer "
                              "for portal-side download — not "
                              "published as a standalone "
                              "release asset"}},
                 checks)
        log.close()
        return 0
    except BuildError as e:
        log.write(f"\nBUILD FAILED\n{e}")
        log.close()
        return 1
    except KeyboardInterrupt:
        log.write("\ninterrupted")
        log.close()
        return 130


if __name__ == "__main__":
    sys.exit(main())
