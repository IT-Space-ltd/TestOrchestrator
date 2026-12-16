"""Operational installation identity and Linux path-rename helpers.

This module is intentionally stdlib-only: the source installer loads it by
file path before the application dependency stack is installed. Display
branding lives in branding.py; these constants name operating-system
artifacts instead. The Python package, internal database filename and
TO_* environment variables deliberately remain stable compatibility
interfaces.
"""

from dataclasses import dataclass
import os
from pathlib import Path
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
        return tuple()
    if not present:
        return tuple()
    if os.geteuid() != 0 or not shutil.which("systemctl"):
        log("[install] NOTE — legacy systemd units are present and must be "
            "disabled and removed manually when root/systemd is available")
        return tuple()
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
