"""Regression tests for tray worker-state detection on Windows.

The tray runs unelevated in the interactive logon session while the
worker runs as a boot-time Scheduled Task in session 0. These tests
pin the process-evidence state source that does not depend on being
able to query that task through the Task Scheduler ACL, plus the
stdin detachment required by the windowless `pythonw` host.
"""
import ctypes
import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("PIL")

sys.modules.setdefault("pystray", types.ModuleType("pystray"))

_spec = importlib.util.spec_from_file_location(
    "worker_tray_status", Path(__file__).resolve().parent.parent
    / "packaging" / "windows" / "bb-worker-payload-src" / "worker-tray.py")
tray = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tray)

WORKER_EXE = "buildbot-worker.exe"


def _launcher_image() -> str:
    return str(tray.HERE / "python-embed" / "Scripts" / WORKER_EXE)


def test_process_state_running_does_not_need_schtasks_access():
    with mock.patch.object(tray, "_worker_process_state",
                           return_value=True), \
            mock.patch.object(tray, "_schtasks",
                              side_effect=AssertionError(
                                  "Task Scheduler must not be needed")):
        assert tray._state() == "running"
        assert tray.is_running()


def test_process_state_absent_is_stopped_when_scheduler_is_denied():
    with mock.patch.object(tray, "_worker_process_state",
                           return_value=False), \
            mock.patch.object(tray, "_schtasks",
                              side_effect=AssertionError(
                                  "Task Scheduler must not be needed")):
        assert tray._state() == "stopped"


def test_schtasks_remains_fallback_when_process_inventory_unavailable():
    fake = types.SimpleNamespace(returncode=0, stdout="Status:  Running")
    with mock.patch.object(tray, "_worker_process_state",
                           return_value=None), \
            mock.patch.object(tray, "_schtasks", return_value=fake):
        assert tray._state() == "running"


def test_schtasks_detaches_stdin_for_windowless_pythonw():
    fake = types.SimpleNamespace(returncode=0, stdout="", stderr="")
    with mock.patch.object(tray.subprocess, "run", return_value=fake) as run:
        tray._schtasks("/Query")
    assert run.call_args.kwargs["stdin"] is tray.subprocess.DEVNULL


def test_worker_process_matches_installed_launcher_caselessly():
    image = _launcher_image().replace("\\", "/").upper()
    assert tray._has_worker_process([
        {"name": "BUILDBOT-WORKER.EXE", "image": image},
    ])


def test_worker_process_rejects_same_named_binary_elsewhere():
    assert not tray._has_worker_process([
        {"name": WORKER_EXE,
         "image": r"C:\tools\other\buildbot-worker.exe"},
    ])


def test_worker_process_accepts_name_when_image_query_is_denied():
    assert tray._has_worker_process([
        {"name": WORKER_EXE, "image": ""},
    ])


def test_worker_process_ignores_embedded_python_without_launcher():
    python_image = str(tray.HERE / "python-embed" / "python.exe")
    assert not tray._has_worker_process([
        {"name": "python.exe", "image": python_image},
    ])


def test_worker_process_state_distinguishes_inventory_failure_from_empty():
    with mock.patch.object(tray, "_windows_processes", return_value=[]):
        assert tray._worker_process_state() is False
    with mock.patch.object(tray, "_windows_processes", return_value=None):
        assert tray._worker_process_state() is None


class _FakeKernel32:
    def __init__(self, rows):
        self.rows = rows
        self.index = -1
        self.Process32FirstW = self._first
        self.Process32NextW = self._next

    def _first(self, _snapshot, entry_ref):
        self.index = 0
        return self._write(entry_ref)

    def _next(self, _snapshot, entry_ref):
        self.index += 1
        return self._write(entry_ref)

    def _write(self, entry_ref):
        if self.index >= len(self.rows):
            return False
        pid, name = self.rows[self.index]
        entry = ctypes.cast(
            entry_ref, ctypes.POINTER(tray.ProcessEntry32W)).contents
        entry.th32ProcessID = pid
        entry.szExeFile = name
        return True


def test_snapshot_rows_enumerate_and_enrich_only_worker_launcher():
    fake = _FakeKernel32([(11, "explorer.exe"), (12, WORKER_EXE)])
    images = {12: _launcher_image()}
    with mock.patch.object(tray, "_windows_process_image",
                           side_effect=lambda _kernel, pid: images[pid]):
        rows = tray._snapshot_process_rows(fake, object())
    assert rows == [
        {"pid": 11, "name": "explorer.exe", "image": ""},
        {"pid": 12, "name": WORKER_EXE, "image": _launcher_image()},
    ]
