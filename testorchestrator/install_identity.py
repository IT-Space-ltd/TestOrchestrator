"""Operational installation identity and Linux path-rename helpers.

This module is intentionally stdlib-only: the source installer loads it by
file path before the application dependency stack is installed. Display
branding lives in branding.py; these constants name operating-system
artifacts instead. The Python package, internal database filename and
TO_* environment variables deliberately remain stable compatibility
interfaces.
"""

from dataclasses import dataclass
import ntpath
import os
from pathlib import Path
import re
import shutil
import subprocess


PRODUCT_SLUG = "arktos-cryosphere"
LEGACY_PRODUCT_SLUG = "testorchestrator"

LINUX_SERVICE_USER = PRODUCT_SLUG
LEGACY_LINUX_SERVICE_USER = LEGACY_PRODUCT_SLUG

LINUX_PAYLOAD_DIR = f"/opt/{PRODUCT_SLUG}"
LINUX_DATA_DIR = f"/var/lib/{PRODUCT_SLUG}"
LINUX_CONFIG_DIR = f"/etc/{PRODUCT_SLUG}"
LEGACY_LINUX_PAYLOAD_DIR = f"/opt/{LEGACY_PRODUCT_SLUG}"
LEGACY_LINUX_DATA_DIR = f"/var/lib/{LEGACY_PRODUCT_SLUG}"
LEGACY_LINUX_CONFIG_DIR = f"/etc/{LEGACY_PRODUCT_SLUG}"

LINUX_UNIT_STEMS = (
    f"{PRODUCT_SLUG}-web",
    f"{PRODUCT_SLUG}-worker",
    f"{PRODUCT_SLUG}-buildbot-master",
    f"{PRODUCT_SLUG}-buildbot-local",
    f"{PRODUCT_SLUG}-buildbot-ssh",
)
LINUX_SERVICE_FILES = tuple(f"{stem}.service" for stem in LINUX_UNIT_STEMS)
LINUX_WEB_SERVICE = f"{PRODUCT_SLUG}-web.service"
LINUX_WORKER_SERVICE = f"{PRODUCT_SLUG}-worker.service"
LINUX_BUILDBOT_MASTER_SERVICE = (
    f"{PRODUCT_SLUG}-buildbot-master.service")

LEGACY_LINUX_UNIT_STEMS = (
    f"{LEGACY_PRODUCT_SLUG}-web",
    f"{LEGACY_PRODUCT_SLUG}-worker",
    f"{LEGACY_PRODUCT_SLUG}-buildbot-master",
    f"{LEGACY_PRODUCT_SLUG}-buildbot-local",
    f"{LEGACY_PRODUCT_SLUG}-buildbot-ssh",
)
LEGACY_LINUX_SERVICE_FILES = tuple(
    f"{stem}.service" for stem in LEGACY_LINUX_UNIT_STEMS)
LINUX_UNIT_PREFIXES = (f"{PRODUCT_SLUG}-", f"{LEGACY_PRODUCT_SLUG}-")

WINDOWS_TASKS = (
    "ArktosCryosphereWeb",
    "ArktosCryosphereWorker",
    "ArktosCryosphereBuildbotMaster",
    "ArktosCryosphereBuildbotLocal",
    "ArktosCryosphereBuildbotSSH",
)
(WINDOWS_TASK_WEB, WINDOWS_TASK_WORKER, WINDOWS_TASK_BUILDBOT_MASTER,
 WINDOWS_TASK_BUILDBOT_LOCAL, WINDOWS_TASK_BUILDBOT_SSH) = WINDOWS_TASKS
LEGACY_WINDOWS_TASKS = (
    "TestOrchestratorWeb",
    "TestOrchestratorWorker",
    "TestOrchestratorBuildbotMaster",
    "TestOrchestratorBuildbotLocal",
    "TestOrchestratorBuildbotSSH",
)
WINDOWS_RESTART_HELPER_PREFIX = "ArktosCryosphere-RestartHelper-"
LINUX_RESTART_HELPER_PREFIX = f"{PRODUCT_SLUG}-restart-helper-"

BACKUP_FILE_PREFIX = f"{PRODUCT_SLUG}-settings"
LEGACY_BACKUP_FILE_PREFIX = f"{LEGACY_PRODUCT_SLUG}-settings"

# Release/package artifact identity. Linux artifacts use the same lower-case
# slug as paths and units. Windows worker assets historically use a
# capitalized, hyphen-separated token, so the renamed token keeps that shape
# while replacing the legacy one-word product name.
PACKAGE_FILE_PREFIX = PRODUCT_SLUG
LEGACY_PACKAGE_FILE_PREFIX = LEGACY_PRODUCT_SLUG
ARTIFACT_PRODUCT_TOKEN = "Arktos-Cryosphere"
LEGACY_ARTIFACT_PRODUCT_TOKEN = "TestOrchestrator"
BUILDBOT_WORKER_ARTIFACT_PREFIX = (
    f"{ARTIFACT_PRODUCT_TOKEN}-Buildbot-Worker")
BUILDBOT_SOURCES_ARTIFACT_PREFIX = (
    f"{ARTIFACT_PRODUCT_TOKEN}-Buildbot-Sources")
LEGACY_BUILDBOT_WORKER_ARTIFACT_PREFIX = (
    f"{LEGACY_ARTIFACT_PRODUCT_TOKEN}-Buildbot-Worker")
LEGACY_BUILDBOT_SOURCES_ARTIFACT_PREFIX = (
    f"{LEGACY_ARTIFACT_PRODUCT_TOKEN}-Buildbot-Sources")

WINDOWS_INSTALL_DIR_NAME = "Arktos Cryosphere"
LEGACY_WINDOWS_INSTALL_DIR_NAME = "TestOrchestrator"
WINDOWS_PROGRAMDATA_DIR_NAME = "Arktos Cryosphere"
LEGACY_WINDOWS_PROGRAMDATA_DIR_NAME = "TestOrchestrator"
WINDOWS_UNINSTALL_KEY = "ArktosCryosphere"
LEGACY_WINDOWS_UNINSTALL_KEY = "TestOrchestrator"
WINDOWS_WORKER_UNINSTALL_KEY = "ArktosCryosphereBuildbotWorker"
LEGACY_WINDOWS_WORKER_UNINSTALL_KEY = "TestOrchestratorBuildbotWorker"
WINDOWS_WORKER_TASK = "ArktosCryosphereBuildbotWorker"
LEGACY_WINDOWS_WORKER_TASK = "TestOrchestratorBuildbotWorker"


def _trimmed_path_text(path) -> str:
    return str(path).rstrip("\\/")


def _path_join_preserving_separator(parent: str, name: str) -> str:
    separator = "\\" if "\\" in parent else "/"
    if not parent:
        return name
    return parent.rstrip("\\/") + separator + name


def _dynamic_windows_data_pair(buildbot_home) -> tuple | None:
    """Legacy/renamed ProgramData pair inferred from the current home.

    Installers pass the host's real ``%ProgramData%`` location rather than
    assuming ``C:\\ProgramData``. ``ntpath`` is deliberate: this stdlib-only
    module also runs on Linux while reasoning about Windows installer state.
    """
    if not buildbot_home:
        return None
    home = _trimmed_path_text(buildbot_home)
    if ntpath.basename(home).lower() != "buildbot":
        return None
    data_dir = ntpath.dirname(home)
    if ntpath.basename(data_dir).lower() != \
            WINDOWS_PROGRAMDATA_DIR_NAME.lower():
        return None
    parent = ntpath.dirname(data_dir)
    legacy = _path_join_preserving_separator(
        parent, LEGACY_WINDOWS_PROGRAMDATA_DIR_NAME)
    return (legacy, data_dir)


def install_path_replacements(buildbot_home=None) -> tuple:
    """Canonical pre-rename -> renamed install path replacement pairs.

    These replacements are for persisted operational configuration only.
    The Linux compatibility symlinks made the old evidence pass incidentally;
    rewriting the persisted references makes both operating systems use the
    canonical renamed layout instead of depending on that compatibility
    mechanism. Custom install layouts are not inferred or rewritten.
    """
    pairs = []
    dynamic = _dynamic_windows_data_pair(buildbot_home)
    if dynamic is not None:
        pairs.append(dynamic)
    pairs.extend((
        (r"%ProgramData%\TestOrchestrator",
         r"%ProgramData%\Arktos Cryosphere"),
        (r"C:\ProgramData\TestOrchestrator",
         r"C:\ProgramData\Arktos Cryosphere"),
        (r"C:\Program Files\TestOrchestrator",
         r"C:\Program Files\Arktos Cryosphere"),
        (LEGACY_LINUX_DATA_DIR, LINUX_DATA_DIR),
        (LEGACY_LINUX_PAYLOAD_DIR, LINUX_PAYLOAD_DIR),
        (LEGACY_LINUX_CONFIG_DIR, LINUX_CONFIG_DIR),
    ))
    deduped = []
    seen = set()
    for old, new in pairs:
        key = (old.lower(), new.lower())
        if old and old != new and key not in seen:
            seen.add(key)
            deduped.append((old, new))
    return tuple(deduped)


def _path_rewrite_variants(old: str, new: str) -> tuple:
    variants = []
    if "\\" in old:
        variants.append((old.replace("\\", "\\\\"),
                         new.replace("\\", "\\\\")))
    variants.append((old, new))
    variants.append((old.replace("\\", "/"), new.replace("\\", "/")))
    out = []
    seen = set()
    for old_variant, new_variant in variants:
        if old_variant not in seen:
            seen.add(old_variant)
            out.append((old_variant, new_variant))
    return tuple(out)


def rewrite_path_references(text: str, replacements) -> str:
    """Rewrite path-prefix references in text, including escaped Windows
    representations used by Python ``buildbot.tac`` files and JSON."""
    rewritten = str(text)
    for old, new in replacements:
        for old_variant, new_variant in _path_rewrite_variants(old, new):
            # Path-prefix semantics: the legacy directory name must end at a
            # path boundary. Without the lookahead an unrelated operator
            # directory such as testorchestrator-backup would be mangled.
            rewritten = re.sub(
                re.escape(old_variant) + r"(?![\w.\-])",
                lambda _match, replacement=new_variant: replacement,
                rewritten,
                flags=re.IGNORECASE)
    return rewritten


def rewrite_value_paths(value, replacements):
    """Recursively rewrite persisted JSON-compatible string values."""
    if isinstance(value, str):
        return rewrite_path_references(value, replacements)
    if isinstance(value, list):
        return [rewrite_value_paths(item, replacements) for item in value]
    if isinstance(value, tuple):
        return tuple(rewrite_value_paths(item, replacements) for item in value)
    if isinstance(value, dict):
        return {
            rewrite_value_paths(key, replacements) if isinstance(key, str) else key:
            rewrite_value_paths(item, replacements)
            for key, item in value.items()
        }
    return value


# The SQLite file name is a stable internal artifact, not product display
# branding. Keeping testorchestrator.db avoids a risky same-volume database
# move during service shutdown and preserves existing backup, downgrade-guard
# and recovery runbooks; the instance directory itself is the renamed path.
DATABASE_FILENAME = "testorchestrator.db"


@dataclass(frozen=True)
class PathRename:
    """One canonical legacy-directory to renamed-directory migration."""

    kind: str
    legacy: Path
    new: Path


@dataclass(frozen=True)
class LinuxRenamePlan:
    """Planned default-path migration for a pre-rename Linux install."""

    entries: tuple
    conflicts: tuple

    @property
    def needed(self) -> bool:
        return bool(self.entries)

    def entries_for(self, kind: str) -> tuple:
        return tuple(entry for entry in self.entries if entry.kind == kind)

    def source_path(self, kind: str, current):
        """Existing path to inspect before the move for one path kind."""
        entries = self.entries_for(kind)
        return entries[0].legacy if entries else Path(current)

    def legacy_paths(self, kind: str) -> tuple:
        return tuple(entry.legacy for entry in self.entries_for(kind))


def _lexists(path: Path) -> bool:
    return os.path.lexists(os.fspath(path))


def _same_resolved_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve(strict=True) == right.resolve(strict=True)
    except OSError:
        return False


def plan_path_rename(kind: str, legacy, new) -> tuple:
    """Return (entry-or-None, conflict-or-empty-string) for one directory.

    The desired end state is the real directory at ``new`` plus a
    compatibility symlink at ``legacy``. An already migrated pair is
    therefore idempotently ignored. Two real directories are ambiguous and
    must be resolved by the operator rather than merged silently.
    """
    legacy = Path(legacy)
    new = Path(new)
    if legacy == new or not _lexists(legacy):
        return None, ""
    if legacy.is_symlink() and _lexists(new) \
            and _same_resolved_path(legacy, new):
        return None, ""
    if _lexists(new):
        return None, (
            f"{kind}: both legacy {legacy} and renamed {new} exist; "
            "merge or remove one manually before upgrading")
    if legacy.is_symlink():
        return None, (
            f"{kind}: legacy path {legacy} is a symlink; resolve the "
            "existing layout manually before upgrading")
    return PathRename(kind, legacy, new), ""


def plan_linux_rename(payload, data, config) -> LinuxRenamePlan:
    """Plan migration only for the canonical renamed default paths.

    Custom --payload/--data/--config layouts are operator-owned and are not
    moved implicitly. The legacy directories are considered only when the
    corresponding requested path is the new canonical default.
    """
    specs = (
        ("payload", Path(payload), Path(LEGACY_LINUX_PAYLOAD_DIR),
         Path(LINUX_PAYLOAD_DIR)),
        ("data", Path(data), Path(LEGACY_LINUX_DATA_DIR),
         Path(LINUX_DATA_DIR)),
        ("config", Path(config), Path(LEGACY_LINUX_CONFIG_DIR),
         Path(LINUX_CONFIG_DIR)),
    )
    entries, conflicts = [], []
    for kind, requested, legacy, canonical in specs:
        if requested != canonical:
            continue
        entry, conflict = plan_path_rename(kind, legacy, canonical)
        if entry is not None:
            entries.append(entry)
        if conflict:
            conflicts.append(conflict)
    return LinuxRenamePlan(tuple(entries), tuple(conflicts))


def execute_path_renames(entries, dry_run: bool = False, log=print) -> tuple:
    """Move rename entries and leave legacy compatibility symlinks.

    Each move is a same-parent rename for the canonical paths, so it does
    not copy the data tree across filesystems. The compatibility link keeps
    absolute paths embedded in older configuration and operational runbooks
    valid while all newly generated configuration uses the renamed path.
    """
    moved = []
    for entry in entries:
        if dry_run:
            log(f"[install] would migrate {entry.kind}: "
                f"{entry.legacy} -> {entry.new}")
            continue
        entry.new.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(os.fspath(entry.legacy), os.fspath(entry.new))
        try:
            entry.legacy.symlink_to(entry.new, target_is_directory=True)
        except OSError as exc:
            raise RuntimeError(
                f"moved {entry.legacy} to {entry.new} but could not "
                f"create the compatibility symlink: {exc}") from exc
        moved.append(entry)
        log(f"[install] migrated {entry.kind}: "
            f"{entry.legacy} -> {entry.new} "
            f"(legacy path is a compatibility link)")
    return tuple(moved)


def execute_linux_rename(plan: LinuxRenamePlan, dry_run: bool = False,
                         log=print) -> tuple:
    """Execute a validated Linux rename plan, refusing ambiguous layouts."""
    if plan.conflicts:
        raise RuntimeError("cannot migrate pre-rename install paths: "
                           + "; ".join(plan.conflicts))
    return execute_path_renames(plan.entries, dry_run=dry_run, log=log)


def unregister_legacy_systemd_units(dry_run: bool = False,
                                    unit_dir=Path("/etc/systemd/system"),
                                    log=print) -> tuple:
    """Disable and unregister pre-rename system-scope systemd units.

    Returns the unit file names removed. When not root or systemd is not
    available this is a no-op with an explanatory message: the installer
    stages new units for manual activation in that mode and must not pretend
    it can change system service registrations.
    """
    present = [name for name in LEGACY_LINUX_SERVICE_FILES
               if (Path(unit_dir) / name).exists()]
    if dry_run:
        for name in present:
            log(f"[install] would unregister legacy systemd unit {name}")
        return ()
    if not present:
        return ()
    if os.geteuid() != 0 or not shutil.which("systemctl"):
        log("[install] NOTE — legacy systemd units are present and must be "
            "disabled and removed manually when root/systemd is available")
        return ()
    subprocess.run(
        ["systemctl", "disable", "--now", *LEGACY_LINUX_SERVICE_FILES],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    removed = []
    for name in present:
        path = Path(unit_dir) / name
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        except OSError as exc:
            log(f"[install] WARNING: could not remove legacy unit {path}: "
                f"{exc}")
            continue
        removed.append(name)
    subprocess.run(["systemctl", "daemon-reload"], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if removed:
        log("[install] unregistered legacy systemd units: "
            + ", ".join(removed))
    return tuple(removed)
