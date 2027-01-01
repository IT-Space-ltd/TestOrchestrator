#!/usr/bin/env python3
"""Assemble the offline release bundle (§13) — explicit inventory.

Produces arktos-cryosphere-<ver>-<platform>.tar.gz from an INCLUSION
policy (never "archive the working directory"): every included path is
declared and classified, required files are a hard gate, and the build
emits a packaged-file inventory + dependency manifest + sha256.

Exclusions from the runtime distribution (kept in the source repo):
- Java runtime: operator prerequisite — validated externally, never
  bundled (manifest/licences retained as the pinned reference).
- Acquisition archives (3rdparty/*/debs): extracted rootfs is already
  packaged; installers do not re-consume the .debs.
- caches (__pycache__, .pytest_cache), instance data, venvs, dist/, and any
  other build-only content. The focused GX validation regression tests and
  their traceability index are explicitly included because GX-VAL-08 makes
  them release evidence.

KRE stays external by requirement. Bundled Python/Buildbot/Allure are
the agreed offline payload. Bundled git remains only in the standard
build (opt-in cli backend); the frozen candidate is Dulwich-only.
"""
import hashlib
import io
import json
import platform
import subprocess
import tarfile
import time
from pathlib import Path

RELEASE_RELEASE_JSON = 'release/release.json'

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "dist"


def _load_install_payload_module():
    """Load the shared installer contract without importing the Flask package."""
    import importlib.util as ilu
    spec = ilu.spec_from_file_location(
        "to_install_payload",
        REPO / "testorchestrator" / "install_payload.py")
    mod = ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


INSTALL_PAYLOAD = _load_install_payload_module()
INSTALL_PAYLOAD_ITEMS = tuple(INSTALL_PAYLOAD.PAYLOAD_ITEMS)

# (repo path, category) — the complete inclusion policy.
INCLUDE = [
    ("testorchestrator", "app"),
    ("3rdparty/reporting_labs", "app"),  # vendored reporting-labs 0.1.17 (MIT)
    ("wsgi.py", "app"),
    ("tools/ingest-client", "app"),  # distributed ingestion client —
    # /system/integrations/client 404s without it on venv-layout installs
    ("install.sh", "install"),
    ("requirements.txt", "app"),
    ("release", "app"),
    ("migrations", "install"),
    ("deploy", "install"),
    ("scripts", "install"),
    ("packaging", "install"),
    ("docs", "docs"),
    ("README.md", "docs"),
    ("CHANGELOG.md", "docs"),
    ("Manuals-Doc", "docs"),  # user+admin manuals ship inside the build (2.7.0)
    ("examples", "docs"),  # documented extension example referenced by the ESI spec
    ("assets", "app"),
    ("3rdparty/python-runtime", "python-runtime"),
    ("3rdparty/python-wheels", "python-deps"),
    # --frozen candidate swaps the two entries above for the onedir.
    # Bundled git removed: all workflows run on the Dulwich backend
    # (dulwich==1.2.20); TO_GIT_BACKEND=cli falls back to host git as a
    # declared prerequisite.
    ("3rdparty/buildbot-wheels", "buildbot-wheels"),
    # java-runtime removed: the JRE was shipped solely for Allure 2.
    # Allure 3 is Node-based; KRE carries its own runtime.
    ("3rdparty/licenses", "docs"),
    ("3rdparty/corresponding-sources", "docs"),
    # GX-VAL-08: focused automated validation evidence ships with the release.
    *[(path, "gx-tests") for path in INSTALL_PAYLOAD.GX_TEST_FILES],
]

# Hard gate: the bundle is invalid without every one of these.
REQUIRED = [
    "wsgi.py", "testorchestrator/__init__.py", "requirements.txt",
    RELEASE_RELEASE_JSON, "install.sh", "scripts/install.py",
    "migrations", "deploy/arktos-cryosphere-web.service",
    "deploy/buildbot/master.cfg",
    "scripts/provision_buildbot.py",
    "scripts/to_ssh_exec.py",
    "3rdparty/reporting_labs/__init__.py",
    "3rdparty/reporting_labs/LICENSE",
    "3rdparty/corresponding-sources/fpdf2-2.9.0.tar.gz",
    "tests/gx_traceability.json",
    "tests/test_tm_validation_support.py",
    "3rdparty/python-runtime/python/bin/python3",  # swapped for app/toctl under --frozen
]
# Every shared installer payload root is also a hard build gate: producing an
# archive without one would make the supported installer refuse the package
# (or, worse, strand validation evidence outside installation verification).
REQUIRED = list(dict.fromkeys(
    REQUIRED + list(INSTALL_PAYLOAD_ITEMS) + [
        item for item in INSTALL_PAYLOAD.REQUIRED_PAYLOAD_FILES
        if item != "release/installation-manifest.json"]))

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", "instance", "dist",
                ".venv", "debs", "app-payload", "worker-payload"}


def _excluded(rel: Path) -> bool:
    parts = set(rel.parts)
    # 'dist' excludes only the repo's top-level build output — nested
    # dependency dirs must survive.
    if parts & (EXCLUDE_DIRS - {"dist"}):
        return True
    if rel.parts and rel.parts[0] == "dist":
        return True
    if any(p.endswith((".pyc", ".egg-info")) for p in parts):
        return True
    # Product-identity allowlist: the full Windows application
    # installer must never ride inside the Linux package. The
    # supplementary buildbot-worker installer IS an intended download
    # asset. Nested archives and staging dirs are excluded.
    name = rel.name
    lname = name.lower()
    if name.endswith(".exe") and ("-setup" in lname
                                 or "setup-" in lname) \
            and not lname.startswith(
                "arktos-cryosphere-buildbot-worker-"):
        return True
    if name.endswith((".tar.gz", ".7z.exe")) and \
            "python" not in parts and \
            not name.startswith(("Arktos-Cryosphere-Buildbot-Sources-",
                                 "Arktos-Cryosphere-Buildbot-Worker-")):
        return True
    return False


def candidate_includes(frozen: bool) -> list:
    """--frozen: the PyInstaller onedir replaces bundled CPython +
    vendored wheels, and the vendored git rootfs is dropped — frozen
    workflows are Dulwich-only (no GitPython, no bundled git, no host
    git prerequisite). The standard build keeps 3rdparty/git as the
    documented cli-backend fallback."""
    if not frozen:
        return INCLUDE
    out = [("dist/testorchestrator", "frozen-app")]
    return out + [(i, c) for i, c in INCLUDE
                  if not i.startswith("3rdparty/python")
                  and i != "3rdparty/git"]


def required_list(frozen: bool) -> list:
    reqs = list(REQUIRED)
    if not frozen:
        return reqs
    return [r for r in reqs
            if r != "3rdparty/python-runtime/python/bin/python3"] \
        + ["dist/testorchestrator/toctl"]


def check_frozen_fresh() -> str | None:
    """Guard: the onedir's embedded release.json build must equal the
    repo stamp — a stale frozen dir (e.g. PyInstaller output moved or
    never refreshed) aborts the bundle instead of shipping old code."""
    emb = REPO / "dist/testorchestrator/_internal/release/release.json"
    repo = REPO / RELEASE_RELEASE_JSON
    try:
        eb = json.loads(emb.read_text()).get("build")
        rb = json.loads(repo.read_text()).get("build")
    except (OSError, json.JSONDecodeError):
        return "cannot read embedded/repo release.json for freshness check"
    if eb != rb:
        return (f"stale frozen build: onedir embeds build {eb!r} but "
                f"repo stamp is {rb!r} — rerun pyinstaller before "
                "build_bundle")
    return None


def _collect_tree(src: Path, category: str) -> list:
    files = []
    for p in sorted(src.rglob("*")):
        if p.is_dir() and not p.is_symlink():
            continue
        if category == "frozen-app":
            # the onedir lands as app/ inside the package
            rel = Path("app") / p.relative_to(src)
            files.append((p, str(rel), category))
            continue
        rel = p.relative_to(REPO)
        if not _excluded(rel):
            files.append((p, str(rel), category))
    return files


def collect(frozen: bool = False
            ) -> tuple[list[tuple[Path, str, str]], list[str]]:
    """(abs path, arc rel, category) for everything the policy includes,
    plus the list of missing REQUIRED entries."""
    files, missing = [], []
    for item, category in candidate_includes(frozen):
        src = REPO / item
        if not src.exists():
            if item in REQUIRED:
                missing.append(item)
            continue
        if src.is_dir():
            files.extend(_collect_tree(src, category))
        else:
            rel = src.relative_to(REPO)
            if not _excluded(rel):
                files.append((src, str(rel), category))
    for req in required_list(frozen):
        if not (REPO / req).exists():
            missing.append(req)
    return files, missing


def missing_payload_roots(files) -> list[str]:
    """Shared installer payload roots absent from the collected archive files."""
    rels = {rel for _src, rel, _cat in files}
    missing = []
    for item in INSTALL_PAYLOAD_ITEMS:
        prefix = item + "/"
        if not any(rel == item or rel.startswith(prefix) for rel in rels):
            missing.append(item)
    return missing


def uncopied_manifest_paths(files) -> list[str]:
    """Archive files no installer copies to the same payload-relative path.

    The installation manifest is authoritative evidence for the installed
    payload. A mismatch once made verification impossible by construction:
    the archive contained documentation/tests while both installers copied
    only the executable subset. The frozen ``app/`` tree is copied by the
    frozen installer; every other archived file must sit under one shared
    installer payload root. This is a build-time hard gate, not a best-effort
    warning, because a partial payload cannot satisfy GX-VAL-01/04/08.
    """
    roots = set(INSTALL_PAYLOAD_ITEMS)
    uncovered = []
    for _src, rel, _cat in files:
        if rel == "app" or rel.startswith("app/"):
            continue
        first = rel.split("/", 1)[0]
        if rel not in roots and first not in roots:
            uncovered.append(rel)
    return sorted(set(uncovered))


DEPENDENCIES = {
    "kre": {
        "required_for": "test execution",
        "requirement": "operator-installed, licensed Katalon Runtime "
                       "Engine — never installed or altered by the "
                       "product",
    },
    "git": {
        "required_for": "none — workflows run on the Dulwich backend "
                        "(pure python, dulwich==1.2.20); remote worker "
                        "checkouts are portal-staged source archives. "
                        "Only the opt-in TO_GIT_BACKEND=cli path needs "
                        "host git, and ssh:// portal remotes need host "
                        "ssh — declared prerequisites, not bundled",
    },
}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen", action="store_true",
                    help="candidate: frozen onedir replaces "
                         "python-runtime + vendored wheels")
    args, _ = ap.parse_known_args()
    meta = json.loads((REPO / "release" / "release.json").read_text())
    plat = f"{platform.system().lower()}-{platform.machine()}"
    commit = subprocess.run(
        ["git", "rev-parse", "--short=8", "HEAD"], cwd=REPO,
        capture_output=True, text=True).stdout.strip() or "unknown"
    # Stamp the packaged release.json with the real build identity —
    # the checked-in file keeps `version`/`spec` only; build + source
    # revision + timestamp are generated per-build, not static.
    import datetime, tempfile
    stamped = dict(meta, build=commit, source_rev=commit,
                   built_at=datetime.datetime.now(
                       datetime.timezone.utc).isoformat())
    _stamp = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(stamped, _stamp); _stamp.close()
    # tempfile defaults to 0600; tar.add preserves it, and the
    # installer's copy2 keeps it — leaving release.json unreadable by
    # the service account on a root install (found by the VM install
    # row). Public metadata: ship world-readable.
    Path(_stamp.name).chmod(0o644)
    name = f"arktos-cryosphere-{meta['version']}-{plat}" \
        + (f"-frozen-{commit}" if args.frozen else "")
    OUT.mkdir(exist_ok=True)
    bundle = OUT / f"{name}.tar.gz"

    if args.frozen:
        stale = check_frozen_fresh()
        if stale:
            raise SystemExit(f"bundle build FAILED — {stale}")
    files, missing = collect(frozen=args.frozen)
    if missing:
        raise SystemExit(f"bundle build FAILED — required files missing: "
                         f"{missing}")
    missing_roots = missing_payload_roots(files)
    if missing_roots:
        raise SystemExit(
            "bundle build FAILED — installer payload roots absent from the "
            f"archive: {missing_roots}")
    uncopied = uncopied_manifest_paths(files)
    if uncopied:
        raise SystemExit(
            "bundle build FAILED — archive files outside the installed-payload "
            f"contract: {uncopied[:20]}"
            + (" …" if len(uncopied) > 20 else ""))
    t0 = time.time()

    def payload_digest(src: Path, rel: str) -> tuple[str, int]:
        # release.json is stamped at package time; the checksum manifest must
        # cover the exact stamped bytes that are installed, not the checked-in
        # development placeholder. Large runtime payloads are streamed rather
        # than loaded into memory a second time merely for manifest generation.
        source = Path(_stamp.name) if rel == RELEASE_RELEASE_JSON else src
        digest = hashlib.sha256()
        size = 0
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size

    manifest_entries = []
    for src, rel, cat in files:
        digest, size = payload_digest(src, rel)
        entry = {
            "path": rel, "sha256": digest,
            "size": size, "category": cat,
            "type": "symlink" if src.is_symlink() else "file"}
        if src.is_symlink():
            entry["link"] = str(src.readlink())
        manifest_entries.append(entry)
    installation_manifest = json.dumps({
        "format_version": 1,
        "kind": "arktos-cryosphere-installation-manifest",
        "name": name, "version": meta["version"], "build": commit,
        "platform": plat, "path_semantics": "relative to installed payload root",
        "verification_scope": "every file listed here is expected at the same relative path below the installed payload root",
        "files": manifest_entries,
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")

    with tarfile.open(bundle, "w:gz") as tar:
        for src, rel, _cat in files:
            if rel == RELEASE_RELEASE_JSON:
                src = _stamp.name          # stamped build identity
            tar.add(src, arcname=f"{name}/{rel}", recursive=False)
        info = tarfile.TarInfo(f"{name}/release/installation-manifest.json")
        info.size = len(installation_manifest)
        info.mode = 0o644
        info.mtime = int(time.time())
        tar.addfile(info, io.BytesIO(installation_manifest))
    build_s = round(time.time() - t0, 1)

    sha = hashlib.sha256(bundle.read_bytes()).hexdigest()
    (OUT / f"{name}.sha256").write_text(f"{sha}  {bundle.name}\n")

    categories = {}
    for src, rel, cat in files:
        c = categories.setdefault(cat, {"files": 0, "bytes": 0})
        c["files"] += 1
        c["bytes"] += src.lstat().st_size
    manifest_category = categories.setdefault("install", {"files": 0, "bytes": 0})
    manifest_category["files"] += 1
    manifest_category["bytes"] += len(installation_manifest)
    extracted = sum(c["bytes"] for c in categories.values())

    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO,
        capture_output=True, text=True).stdout.strip()
    bundled = {}
    if not args.frozen:
        bundled["git"] = "vendored ubuntu-resolute-amd64 rootfs (cli-backend fallback)"
    bundled |= {
        "buildbot-wheels": "pinned controller orchestration stack "
                           "(present only in GPL-approved builds)",
    }
    if args.frozen:
        bundled["frozen-app"] = ("PyInstaller onedir — toctl "
                                 "web/worker/db-upgrade/install/"
                                 "readiness/backup/recover")
    else:
        bundled["python-runtime"] = ("python-build-standalone 3.12 "
                                     "linux x86_64")
        bundled["python-wheels"] = "vendored, pip --no-index install"
    inventory_files = [
        {"path": rel, "category": cat, "size": src.lstat().st_size}
        for src, rel, cat in files]
    inventory_files.append({
        "path": "release/installation-manifest.json",
        "category": "install", "size": len(installation_manifest)})
    (OUT / f"{name}.inventory.json").write_text(json.dumps({
        "name": name, "files": inventory_files,
    }, indent=0))
    (OUT / f"{name}.manifest.json").write_text(json.dumps({
        "name": name, "version": meta["version"], "platform": plat,
        "file": bundle.name,
        "size_bytes": bundle.stat().st_size,
        "extracted_bytes": extracted,
        "sha256": sha,
        "source_commit": commit,
        "build_seconds": build_s,
        "categories": categories,
        "includes": [i for i, _c in candidate_includes(args.frozen)],
        "bundled": bundled,
        "dependencies": DEPENDENCIES,
        "exclusions": {
            "acquisition-debs": "3rdparty/*/debs — extracted rootfs "
                                "already packaged",
            "tests": "only the focused GX validation evidence modules and "
                     "traceability index are included; all other source-repo "
                     "tests remain outside the release",
            "kre": "external by requirement — operator installed",
            "windows-sles": "linux x86_64 only",
        }}, indent=2))

    print(f"{bundle} ({bundle.stat().st_size / 1e6:.1f} MB, "
          f"extracted {extracted / 1e6:.0f} MB, built {build_s}s)")
    for cat, c in sorted(categories.items(),
                         key=lambda kv: -kv[1]["bytes"]):
        print(f"  {cat:<16} {c['bytes'] / 1e6:>7.1f} MB "
              f"({c['files']} files)")


if __name__ == "__main__":
    main()
