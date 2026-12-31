"""Execution pipeline: dispatch, state machine, local runner (§4–§8).

Workflow: prepare -> execute -> collect -> normalize -> finalize.
Collection continues after failed tests; the final verdict comes from
recorded execution evidence, not from a wrapper that hides failures.

Durability: execution rows + outbox events are committed transactionally
before any side effect, so a worker/portal restart reconciles rather than
duplicating work (A06). An ambiguous state becomes UNKNOWN — never a blind
re-dispatch of a potentially destructive run.

Dispatch and collection run in `flask worker`, outside request handlers.
"""

import hashlib
import json
import os
import posixpath
import shutil
import sys
import threading
import time
from datetime import timedelta
import ntpath
from pathlib import Path
import posixpath
from types import SimpleNamespace

from flask import current_app

from . import settings as settings_mod
from .adapters import kre as kre_adapter
from .adapters import (behavefw, brunofw, gtestfw, nodefw, postmanfw,
                       pytestfw, robotfw)
from .repo_paths import (canonical_repo_path,
                         repo_path_spellings, repo_rel_posix)

EXECUTION_BUILDBOT_DISPATCHED = 'execution.buildbot_dispatched'
EXECUTION_BUILDBOT_ADOPTED = 'execution.buildbot_adopted'
EXECUTION_DISPATCH_SKIPPED = 'execution.dispatch_skipped'
BUILD_SRC_TO_COLLECT_PY = 'build/src/.to_collect.py'
KRE_REMOTE_RUN_LOG = 'kre-remote-run.log'
CHROME_HEADLESS = 'Chrome (headless)'
TO_COLLECT_PY = '.to_collect.py'
TO_SSH_EXEC_PY = 'to_ssh_exec.py'
MANIFEST_JSON = 'manifest.json'
APPLICATION_JSON = 'application/json'
PYTHON_EXE = 'python.exe'
BUILD_SRC = 'build/src'
FORMAT_V3 = 'format:v3'
REPORTS = '/Reports'
BUILD = 'build/'
PROJ = 'proj/'


def _tag_list(raw) -> list:
    """Comma-separated tag list -> sanitized tokens (no empty items,
    no shell metacharacters — argv only, never a shell)."""
    out = []
    for t in str(raw or "").split(","):
        t = t.strip()
        if t and all(c.isalnum() or c in "-_:. " for c in t):
            out.append(t[:64])
    return out
from .adapters.buildbot import BuildbotAdapter
from . import buildbot_cfg
from .execution import (ApiToken, Artifact, DiscoveredItem, Execution,
                        ExecutionState, GitBinding,
                        OutboxEvent, Outcome, Plan, Project, Release,
                        ResourceReservation, Runner,
                        RuntimeConnection, Schedule, Suite, SyncState,
                        TestResult, TRIGGER_ORIGINS, utcnow)
from sqlalchemy.exc import IntegrityError, OperationalError

from .dbcompat import (datetime_bound, is_lock_contention_error,
                       json_text)
from .extensions import db
from .models import commit_audit_records, record_audit
from .results import aggregate_outcome, entry_state, parse_junit
from . import results as results_mod

LEASE_SECONDS = 60


class DispatchError(RuntimeError):
    pass


# Framework (discovery adapter) → required runtime kind. A
# framework-project item may only dispatch through a matching
# runtime — enforced server-side at creation AND at dispatch.
FRAMEWORK_RUNTIME = {
    "katalon": "kre",
    "pytest": "pytest",
    "pytest-bdd": "pytest",
    "playwright-pytest": "pytest",
    "behave": "behave",
    "robot": "robot",
    "cypress": "cypress",
    "playwright": "playwright",
    "gtest": "gtest",
    "jest": "jest",
    "postman": "postman",
    "bruno": "bruno",
}


def _reject_unselectable_item(source_item) -> None:
    detail = (getattr(source_item, "warnings", "") or "").strip()
    raise DispatchError(
        f"{source_item.name!r} is unavailable — it was removed "
        "from the source repository or is a discovery candidate"
        + (f" ({detail})" if detail else ""))


def _validated_framework_project(source_item):
    from .execution import FrameworkProject
    fp = db.session.get(FrameworkProject,
                        source_item.framework_project_id)
    if fp is None:
        raise DispatchError("framework project is gone — refresh "
                            "the binding")
    if fp.discovery_status != "ok":
        raise DispatchError(
            f"discovery is {fp.discovery_status} — run discovery "
            "to validate this configuration before executing")
    binding = db.session.get(GitBinding, fp.binding_id)
    if binding and fp.discovered_sha and binding.last_synced_sha \
            and fp.discovered_sha != binding.last_synced_sha:
        raise DispatchError(
            "discovery was validated for a different repository "
            "revision — refresh the binding and re-run discovery")
    return fp


def _validate_item_runtime(fp, rc) -> None:
    if not rc:
        return
    rid = str(rc.get("runtime_id") or "").strip()
    if rid:
        rt = db.session.get(RuntimeConnection, rid)
        want = FRAMEWORK_RUNTIME.get(fp.framework, "")
        got = getattr(rt, "runtime_kind", "") if rt else ""
        if want and got != want:
            raise DispatchError(
                f"{fp.framework} items require a {want!r} "
                f"runtime (selected is {got or 'unknown'!r})")
    # Framework-project execution settings travel with the
    # snapshot — gtest build/drive config, postman engine config.
    if fp.framework in ("gtest", "postman", "bruno") \
            and fp.framework not in rc:
        rc[fp.framework] = dict(fp.settings() or {})


def _fp_item_gate(source_item, rc=None):
    """Server-side enforcement for framework-project items: the
    parent project must have VALIDATED discovery for the bound
    revision, the item must be individually selectable, and the
    chosen runtime kind must match the framework's runtime."""
    if not getattr(source_item, "selectable", True):
        # Removed-from-source items are retained for collection integrity
        # but must never execute — applies to legacy kinds too, which
        # otherwise bypass every gate below.
        _reject_unselectable_item(source_item)
    if not getattr(source_item, "framework_project_id", None):
        return                                    # legacy item
    fp = _validated_framework_project(source_item)
    if not source_item.selectable:
        detail = (source_item.warnings or "").strip()
        raise DispatchError(
            f"{source_item.name!r} is a discovery candidate — it "
            "needs native collection before it can execute" +
            (f" ({detail})" if detail else ""))
    _validate_item_runtime(fp, rc)


# ---------- creation / snapshot ----------

def _snapshot_runtime_kind(rc: dict) -> str:
    """Runtime kind for the run_config's selected runtime — decides
    whether the recorded browser default is KRE's or the framework's.
    Unknown/unresolved runtime records KRE (the pre-2.6 default)."""
    rid = str(rc.get("runtime_id") or "").strip()
    if not rid:
        return "kre"
    rt = db.session.get(RuntimeConnection, rid)
    return (getattr(rt, "runtime_kind", "") or "kre") if rt else "kre"


def _require_probe_opt(runtime, marker: str, desc: str) -> None:
    """Dispatch gate for optional parallel dependencies: the
    readiness probe must have REPORTED the marker ok on this target —
    informational absence is fine in sequential/default mode, but a
    parallel run that needs the dependency is rejected, never
    silently downgraded to sequential."""
    try:
        markers = json.loads(getattr(runtime, "probe_json", "") or "{}")
    except Exception:
        markers = {}
    if markers.get(marker) != "ok":
        raise DispatchError(
            f"{desc} is required but readiness reported "
            f"{marker}={markers.get(marker, 'never-probed')!r} on this "
            "target — install it and re-run the readiness probe")


def _gated_pabot(runtime, rc: dict) -> int:
    n = (int(rc.get("parallel") or 0)
         if (rc.get("parallel_mode") or "default") == "parallel"
         else 0)
    if n:
        _require_probe_opt(runtime, "opt_pabot",
                           f"pabot (parallel_mode=parallel, "
                           f"--processes {n})")
    return n


_PARALLEL_MODES = ("default", "sequential", "parallel")


def _reject_unsupported_parallel_kind(kind: str, mode: str, par: int) -> None:
    if kind == "cypress" and (mode == "parallel" or par > 0):
        raise DispatchError(
            "parallel is not supported for cypress — Cypress has no "
            "local in-process parallelism and Cypress Cloud is not "
            "required; use spec partitioning (unit run) instead")
    if kind == "kre" and (mode == "parallel" or par > 0):
        raise DispatchError("parallel is not supported for KRE runs")


def _validated_parallel_mode(rc: dict, kind: str) -> tuple:
    try:
        par = int(rc.get("parallel") or 0)
    except (TypeError, ValueError):
        raise DispatchError("parallel must be an integer")
    mode = str(rc.get("parallel_mode") or "").strip() or (
        "parallel" if par > 0 else "default")
    if mode not in _PARALLEL_MODES:
        raise DispatchError(
            f"unknown parallel_mode {mode!r} "
            f"(choose from {', '.join(_PARALLEL_MODES)})")
    if par > 64 or par < 0:
        raise DispatchError("parallel must be between 0 and 64")
    if mode == "sequential" and par > 0:
        raise DispatchError(
            "parallel_mode=sequential conflicts with parallel>0 — "
            "pick one")
    if mode == "parallel" and par < 1:
        raise DispatchError(
            "parallel_mode=parallel requires parallel >= 1")
    _reject_unsupported_parallel_kind(kind, mode, par)
    return mode, par


def _validated_shard_pair(rc: dict, kind: str) -> None:
    # Shard pair: both-or-neither, index within 1..total, playwright
    # only. A shard assignment is NOT created by a worker count.
    si, st = rc.get("shard_index"), rc.get("shard_total")
    if bool(si) != bool(st):
        raise DispatchError(
            "shard_index and shard_total must be given together")
    if not si:
        return
    try:
        si, st = int(si), int(st)
    except (TypeError, ValueError):
        raise DispatchError("shard index/total must be integers")
    if st < 1 or not (1 <= si <= st):
        raise DispatchError(
            f"invalid shard {si}/{st} — index must be within "
            "1..total")
    if kind != "playwright":
        raise DispatchError(
            f"--shard is playwright-only (runtime kind {kind!r}); "
            f"partition other frameworks via unit runs")
    rc["shard_index"], rc["shard_total"] = si, st


def _validate_parallel(rc: dict, kind: str) -> None:
    """Server-side parallel/shard validation — every entry path
    (portal form, API, schedule, retry) flows through
    create_execution, so a bad combination is REJECTED here, never
    silently clamped or downgraded to sequential.

    Semantics: parallel_mode "default" lets the framework choose;
    "sequential" forces one process where the framework supports it;
    "parallel" requires parallel >= 1. A worker count never implies
    sharding; shard index/total validate as a pair and only apply to
    Playwright (other kinds use unit-level partition manifests)."""
    mode, par = _validated_parallel_mode(rc, kind)
    rc["parallel_mode"] = mode
    rc["parallel"] = par
    _validated_shard_pair(rc, kind)


def _role_may_set_deps_prepare(username: str) -> bool:
    from .execution import User
    u = User.query.filter_by(username=username).first()
    return bool(u and u.role.value in ("admin", "test_manager"))


def _snapshot_suite_name(source_item, suite):
    if source_item is not None:
        return source_item.name
    if suite is not None:
        return suite.name
    return "native-collection"


def _snapshot_binding_id(binding, source_item):
    if binding:
        return binding.id
    if source_item:
        return source_item.binding_id
    return None


def create_execution(username: str, suite: Suite | None = None,  # NOSONAR — stable internal construction API
                     binding: GitBinding | None = None,
                     plan_id: str = "",
                     release_id: str | None = None,
                     source_sha: str = "", run_config: dict | None = None,
                     extra_snapshot: dict | None = None,
                     schedule_id: str = "",
                     source_item=None,
                     trigger_origin: str = "",
                     role: str = "", parent_id: str = "",
                     unit_index=None, unit_key: str = "",
                     commit: bool = True) -> Execution:
    """Create an immutable execution snapshot (§4, A07). Exactly one
    target: a TO suite OR a repository DiscoveredItem — never both,
    never neither. Repo-def runs snapshot their durable identity
    (binding+kind+path+sha) so history survives inventory replacement."""
    trigger_origin = (trigger_origin or "unknown").strip()
    if trigger_origin not in TRIGGER_ORIGINS:
        raise DispatchError("invalid trigger origin")
    rc0 = run_config or {}
    if rc0.get("native_collect"):
        pass                    # collection op — no test target
    elif role == "parent" and rc0.get("collection_run"):
        pass  # sequential-collection aggregator parent — member
        # children carry the targets; the parent owns no process.
    elif bool(suite) == bool(source_item):
        raise DispatchError(
            "exactly one execution target required: suite or "
            "source item")

    if rc0.get("native_collect"):
        project_id = binding.project_id
    elif role == "parent" and rc0.get("collection_run"):
        project_id = rc0.get("project_id")
    elif suite:
        project_id = suite.project_id
    else:
        project_id = source_item.project_id
    if release_id:
        rel = db.session.get(Release, release_id)
        if rel is None or rel.project_id != project_id:
            raise DispatchError(
                "selected release is unavailable or out of scope for "
                "this project")

    rc = dict(run_config or {})
    if not source_sha and binding is not None:
        # Reproducibility: the snapshot must pin the exact content it
        # runs against. UI callers pass this explicitly; headless/API
        # callers get the same pin from the binding's synced state.
        source_sha = (binding.last_synced_sha or "")
    if "deps_prepare" in rc and not _role_may_set_deps_prepare(username):
        raise DispatchError(
            "setting or changing deps_prepare requires the test manager "
            "or admin role — npm ci runs dependency install scripts on "
            "the target")
    if source_item is not None:
        _fp_item_gate(source_item, rc)
        suite_path = source_item.path
        # Discovered paths are REPO-ROOT-relative, but a binding with
        # `subdirectory` stages that subdir as the source root — the
        # verbatim path does not exist under the shifted root and the
        # runner exits with 'file or directory not found' before writing
        # any results ( surfaced as 'no result data (path not found)').
        # Rebase against the subdirectory: node_ids are already
        # location-relative and unaffected; only the file/suite path
        # carries the stale base.
        eff_binding = binding
        if eff_binding is None and getattr(source_item, "binding_id", ""):
            eff_binding = db.session.get(GitBinding, source_item.binding_id)
        sub = canonical_repo_path(
            eff_binding.subdirectory or "").strip("/") \
            if eff_binding is not None else ""
        suite_path = canonical_repo_path(suite_path or "")
        if sub and suite_path:
            sp = suite_path.strip("/")
            if sp == sub:
                suite_path = ""
            elif sp.startswith(sub + "/"):
                suite_path = sp[len(sub) + 1:]
        rc.setdefault("suite_path", suite_path)
        rc.setdefault("collection", source_item.kind == "collection")
        if source_item.node_id and \
                source_item.granularity in ("test", "scenario"):
            fw = source_item.framework or ""
            if fw in ("pytest", "pytest-bdd", "playwright-pytest"):
                rc.setdefault("node_ids", [source_item.node_id])
            elif fw == "jest" and source_item.node_id.startswith(
                    "t:"):
                # t:<fullName> — jest -t matches the complete name
                # path; anchored + regex-escaped so literals can't
                # widen. File context via --runTestsByPath.
                import re as _re
                rc.setdefault("test_pattern",
                              "^" + _re.escape(
                                  source_item.node_id[2:]) + "$")
                rc.setdefault("spec", source_item.path)
            elif fw == "playwright" and \
                    source_item.node_id.startswith("t:"):
                # t:<title path>;;<project> — playwright --grep is a
                # regex over the title; anchored+escaped, project
                # selected by name, file as positional arg.
                import re as _re
                _tp, _, _pj = source_item.node_id[2:].partition(";;")
                rc.setdefault("test_pattern",
                              "^" + _re.escape(_tp) + "$")
                if _pj:
                    rc.setdefault("projects", [_pj])
                rc.setdefault("spec", source_item.path)
            elif fw == "behave":
                rc.setdefault("behave_targets",
                              [source_item.node_id])
            elif fw == "robot":
                rc.setdefault("robot_test", source_item.node_id)
            elif fw == "gtest" and "||" in source_item.node_id:
                # <exe>||Suite.Test — exe selects the binary, the
                # test part becomes an exact --gtest_filter (covers
                # parameterized instances AddsUp/0 verbatim).
                exe, _, tst = source_item.node_id.partition("||")
                if exe:
                    rc.setdefault("spec", exe)
                    rc["suite_path"] = exe
                if tst:
                    rc.setdefault("gtest_filter", tst)
        elif source_item.node_id and \
                source_item.granularity == "file":
            fw = source_item.framework or ""
            if fw == "pytest-bdd":
                # pytest never collects a bare .feature positional —
                # collection happens through the python modules that
                # bind scenarios (ISS-026). Translate the feature
                # selection into the exact node IDs of its bound
                # scenarios from the discovery inventory; unbound
                # scenarios simply have no node ID and stay unrun,
                # which keeps negative selection intact.
                from .execution import DiscoveredItem
                scenario_rows = DiscoveredItem.query.filter_by(
                    framework_project_id=source_item.framework_project_id,
                    granularity="scenario", selectable=True).filter(
                    DiscoveredItem.path.in_(repo_path_spellings(
                        source_item.path or ""))).all()
                nids = [r.node_id for r in scenario_rows if r.node_id]
                if not nids:
                    raise DispatchError(
                        "pytest-bdd feature has no exact @scenario "
                        "bindings — feature-level selection cannot "
                        "resolve node IDs; bind scenarios with "
                        "@scenario(feature, name) or select a "
                        "bound scenario directly")
                # suite_path stays in the snapshot for provenance;
                # the argv builder already drops the positional when
                # node_ids are present.
                rc.setdefault("node_ids", nids)
            elif fw in ("cypress", "playwright", "jest"):
                rc.setdefault("spec", source_item.node_id)
            elif fw == "postman":
                rc.setdefault("postman_collection",
                              source_item.node_id)
                if FORMAT_V3 in (source_item.tags or ""):
                    rc.setdefault("postman_format", "v3")
        elif source_item.node_id and \
                source_item.granularity in ("folder", "request") and \
                (source_item.framework or "") == "postman":
            # Selection semantics differ by engine/format — v3 uses
            # path selectors (definition.yaml folder / request file);
            # v2.1 folders are newman --folder NAME selectors.
            col = source_item.path
            if FORMAT_V3 in (source_item.tags or ""):
                # v3: the collection arg is the ROOT dir (in: tag),
                # not the folder/request file.
                for t in (source_item.tags or "").split(";"):
                    if t.startswith("in:"):
                        col = t[3:]
            rc.setdefault("postman_collection", col)
            if FORMAT_V3 in (source_item.tags or ""):
                rc.setdefault("postman_format", "v3")
                rc.setdefault("postman_paths",
                              [source_item.node_id])
            else:
                rc.setdefault("postman_folder",
                              source_item.node_id.split("/")[-1])
        elif (source_item.framework or "") == "bruno":
            # bru runs FROM the collection root; selectors are
            # collection-relative paths in selection order.
            col_root = ""
            for t in (source_item.tags or "").split(";"):
                if t.startswith("in:"):
                    col_root = t[3:]
            if source_item.granularity == "collection":
                col_root = source_item.node_id
                paths = []
            else:
                paths = [source_item.node_id]
            rc.setdefault("bruno_collection", col_root)
            rc.setdefault("bruno_paths", paths)
    _validate_parallel(rc, _snapshot_runtime_kind(rc))
    snapshot = {
        "plan_id": plan_id,
        "plan_run_id": (extra_snapshot or {}).get("plan_run_id", ""),
        "source_target": ({
            "binding_id": source_item.binding_id,
            "item_id": source_item.id,
            "kind": source_item.kind,
            "path": canonical_repo_path(source_item.path or ""),
            "name": source_item.name,
            "sha": source_item.sha,
            "framework": source_item.framework,
            "framework_project_id": source_item.framework_project_id or "",
            "tags": source_item.tags or "",
            "node_id": source_item.node_id,
            "granularity": source_item.granularity,
        } if source_item is not None else None),
        "suite_id": suite.id if suite else "",
        "suite_name": _snapshot_suite_name(source_item, suite),
        "suite_version": suite.version if suite else 0,
        "suite_hash": suite.content_hash if suite else "",
        "entries": ([
            {
                "order": e.order,
                "case_ref": canonical_repo_path(e.case_ref),
                "enabled": e.enabled,
                "config": json.loads(e.config_json or "{}"),
            }
            for e in suite.entries
        ] if suite else []),
        "run_config": {
            "profile": str(rc.get("profile") or "default")[:128],
            # KRE default applies to KRE runtimes only — node runtimes
            # record the framework browser ("" = framework default).
            "browser": (str(rc.get("browser")
                            or CHROME_HEADLESS)[:128]
                        if _snapshot_runtime_kind(rc) == "kre"
                        else str(rc.get("browser") or "")[:128]),
            # Remote WebDriver (opt-in): browser runs on the WebDriver
            # service, not the KRE host — overrides -browserType=.
            "remote_webdriver_url":
                str(rc.get("remote_webdriver_url") or "")[:512],
            "remote_webdriver_type":
                str(rc.get("remote_webdriver_type") or "")[:64],
            # Requested execution target ("" = auto pick at dispatch).
            "requested_runner": str(rc.get("runner_id") or "")[:32],
            "requested_runtime": str(rc.get("runtime_id") or "")[:32],
            "collection": bool(rc.get("collection")),
            "suite_path": canonical_repo_path(
                str(rc.get("suite_path") or ""))[:512],
            # Robot Framework selection knobs (kind=robot only —
            # ignored by other runtime kinds).
            "robot_suite": str(rc.get("robot_suite") or "")[:256],
            "robot_test": str(rc.get("robot_test") or "")[:256],
            "robot_include": str(rc.get("robot_include") or "")[:512],
            "robot_exclude": str(rc.get("robot_exclude") or "")[:512],
            # pytest selection knobs (kind=pytest only).
            "pytest_keyword": str(rc.get("pytest_keyword") or "")[:256],
            "pytest_markers": str(rc.get("pytest_markers") or "")[:256],
            # Framework-discovery selectors (2.7.0): exact node IDs
            # for pytest-family items, behave path:LINE targets, and
            # a single spec path for cypress/playwright file-level
            # items. Server-side validated — only `selectable` items
            # produce these.
            "node_ids": [str(x)[:512]
                         for x in list(rc.get("node_ids") or [])
                         [:256]],
            "behave_targets": [str(x)[:512]
                               for x in list(rc.get("behave_targets")
                                             or [])[:256]],
            "spec": canonical_repo_path(
                str(rc.get("spec") or ""))[:512],
            # jest: multi-project selection + natively-validated
            # -t pattern; gtest: configured build/drive settings.
            "projects": [str(x)[:64]
                         for x in list(rc.get("projects") or [])
                         [:16]],
            "test_pattern": str(rc.get("test_pattern") or "")[:512],
            "gtest_filter":
                str(rc.get("gtest_filter") or "")[:512],
            "gtest": {str(k)[:32]: v for k, v in
                      dict(rc.get("gtest") or {}).items()},
            # postman: engine settings resolved from the framework
            # project; collection/folder from the selected item.
            "postman_collection":
                canonical_repo_path(
                    str(rc.get("postman_collection") or ""))[:512],
            "postman_folder":
                str(rc.get("postman_folder") or "")[:512],
            "postman_format":
                str(rc.get("postman_format") or "")[:16],
            "postman_paths": [canonical_repo_path(str(x))[:512]
                              for x in list(rc.get("postman_paths") or [])
                              [:128]],
            "postman": {str(k)[:32]: v for k, v in
                        dict(rc.get("postman") or {}).items()},
            # bruno: collection root + ordered collection-relative
            # paths + explicit recursion + engine settings.
            "bruno_collection":
                canonical_repo_path(
                    str(rc.get("bruno_collection") or ""))[:512],
            "bruno_paths": [canonical_repo_path(str(x))[:512]
                            for x in list(rc.get("bruno_paths") or [])
                            [:128]],
            "bruno_recurse": bool(rc.get("bruno_recurse")),
            "bruno": {str(k)[:32]: v for k, v in
                      dict(rc.get("bruno") or {}).items()},
            # Artifact capture permissions (§storage-5): immutable
            # per-execution snapshot of the project's collection
            # policy — editing the project policy never rewrites a
            # past run's recorded permissions.
            "capture_policy":
                _project_capture_policy(project_id),
            # Native-collection operation (M6): the worker runs the
            # framework's own collector and returns structured JSON
            # instead of executing tests. fp_id ties the result to
            # the originating framework project.
            "native_collect": bool(rc.get("native_collect")),
            "fp_id": str(rc.get("fp_id") or "")[:32],
            "collect_roots": [canonical_repo_path(str(x))[:256]
                              for x in list(rc.get("collect_roots")
                                            or [])[:32]],
            # Running-time limit in seconds (process-launch clock,
            # not queue time); absent/0 = adapter default 3600.
            "timeout_seconds":
                int(rc.get("timeout_seconds") or 0),
            # Framework-local parallelism (2.6): validated in
            # _validate_parallel() — mode is explicit:
            #   default    = no flags; the framework decides
            #   sequential = forced single process (playwright
            #                --workers 1; others already sequential)
            #   parallel   = playwright --workers N, pytest -n N
            #                (xdist), robot pabot --processes N
            "parallel_mode": rc.get("parallel_mode") or "default",
            "parallel": int(rc.get("parallel") or 0),
            # Playwright shard i/N — assignment only, never implied
            # by a worker count. Validated pairwise.
            "shard_index": int(rc.get("shard_index") or 0),
            "shard_total": int(rc.get("shard_total") or 0),
            # Requested version-gated KRE options — applied only if the
            # detected runtime version supports them (adapters/kre.py).
            "kre_options": {
                str(k)[:32]: str(v)[:64]
                for k, v in dict(rc.get("kre_options") or {}).items()},
            # Operator acknowledgement for gated-option drops — opt-in,
            # audited in kre-gating.log when used.
            "kre_options_allow_drop":
                bool(rc.get("kre_options_allow_drop")),
            # Interruption retry policy — enforced worker-side by the
            # prep attempt counter (TO_RETRY_BLOCKED → UNKNOWN when a
            # resubmit exceeds it). Defaults: enabled, 3 attempts
            # including the original launch.
            "retry_enabled": bool(rc.get("retry_enabled", True)),
            "max_attempts":
                max(1, min(int(rc.get("max_attempts") or 3), 10)),
        },
        "binding_id": binding.id if binding else None,
        "source_sha": source_sha,
        "created_by": username,
    }
    # disabled runtime connections must not launch — selectors
    # filter them, but a direct submission is rejected here too.
    rt_id = (run_config or {}).get("runtime_id")
    if rt_id:
        from .execution import RuntimeConnection as _RC
        _rt = db.session.get(_RC, rt_id)
        if _rt is None or not _rt.enabled:
            raise DispatchError(
                "runtime connection unavailable or disabled")
        if _runtime_probe_blocked(_rt):
            raise DispatchError(
                f"runtime {_rt.name!r} is not dispatch-ready "
                f"({ _rt.readiness_state}) — fix the toolchain or "
                "re-run the readiness probe")
        exec_block = _exec_ready_block(_rt, project_id,
                                       run_config or {})
        if exec_block:
            raise DispatchError(exec_block)
        # Project-scope authorization on an explicit pick — the same
        # gate pick_runtime/pick_runner apply to auto-selection:
        # a scoped submitter (API token, project member) must not
        # route a run through a runtime (or its bound target) an
        # admin restricted to other projects — for KRE runtimes this
        # also decides where the managed credential may be sent.
        _rt_allowed = json.loads(_rt.allowed_projects or "[]")
        if _rt_allowed and project_id not in _rt_allowed:
            raise DispatchError(
                f"runtime {_rt.name!r} is restricted to other "
                "projects — an administrator must associate it "
                "before it can run this project")
        if _rt.runner is not None:
            _rn_allowed = json.loads(
                _rt.runner.allowed_projects or "[]")
            if _rn_allowed and project_id not in _rn_allowed:
                raise DispatchError(
                    f"target {_rt.runner.name!r} is restricted to "
                    "other projects — an administrator must "
                    "associate it before it can run this project")
        # worker_label runtimes are bindings to a removed worker
        # transport. They fail VISIBLY here rather than silently
        # rerouting: the runtime must be re-registered against a
        # Buildbot target.
        if _rt.worker_label:
            raise DispatchError(
                "remote execution is not configured/available — "
                "this installation is bound to a removed worker "
                "transport; re-register it against a Buildbot target")
        # Buildbot targets: the runner's target_type picks the
        # orchestrated transport.
        elif _buildbot_configured() and _rt.runner is not None \
                and _rt.runner.target_type in (
                    "local", "buildbot-worker", "ssh"):
            snapshot["dispatch_transport"] = "buildbot"
    # Every evidence row carries the exact deployed code it ran on —
    # module path + git state catches stale-tree mismatches where the
    # running process is not the tree acceptance believes was tested.
    from . import deploy_info
    snapshot["deployed_rev"] = deploy_info.deployed_revision()
    snapshot.update(extra_snapshot or {})
    # Producer-framework attribution: framework-project items stamp
    # their own framework; native collection ops derive it from their
    # framework project; KRE suite/repository-targeted runs keep the
    # legacy 'katalon' producer. The column feeds webhook payloads,
    # execution-history framework filtering, and the KRE termination
    # scan gate — the static default misattributed every non-KRE run.
    framework = ""
    if source_item is not None:
        framework = (source_item.framework or "")[:32]
    if not framework and rc0.get("native_collect") and rc0.get("fp_id"):
        from .execution import FrameworkProject
        fp_row = db.session.get(FrameworkProject, rc0.get("fp_id"))
        if fp_row is not None:
            framework = (fp_row.framework or "")[:32]
    if not framework:
        framework = "katalon"
    execution = Execution(
        project_id=project_id,
        framework=framework,
        suite_id=suite.id if suite else None,
        release_id=release_id or None,
        source_item_id=source_item.id if source_item else None,
        binding_id=_snapshot_binding_id(binding, source_item),
        snapshot_json=json.dumps(snapshot),
        source_sha=source_sha,
        # source_ref = the SELECTED ref (selector), distinct from the
        # resolved source_sha. environment = effective run_config value.
        source_ref=((binding.ref or None) if binding else None),
        environment=(rc.get("environment") or None),
        created_by=username,
        schedule_id=schedule_id or None,
        trigger_origin=trigger_origin,
        role=role, parent_id=parent_id or None,
        unit_index=unit_index, unit_key=(unit_key or "")[:128],
    )
    db.session.add(execution)
    try:
        qd = int(rc.get("queue_timeout_seconds") or 0)
        if qd > 0:
            execution.queue_deadline_at = utcnow() + timedelta(
                seconds=qd)
    except (TypeError, ValueError):
        pass
    db.session.flush()  # id assigned before outbox references it

    # Dispatch route: Buildbot is the sole orchestrator — persisted in
    # the same transaction as the execution (§7). The transport is
    # stamped so capacity-blocked QUEUED executions are redrivable —
    # their one-shot event is consumed even when no runner was
    # eligible at that tick. A "parent" execution owns no process —
    # it aggregates its unit children, never dispatches itself.
    if role != "parent":
        # Dispatch route: the orchestrator claim is persisted in the
        # same transaction as the execution (§7) — unless the caller
        # is composing a larger atomic unit (create_unit_run).
        # A seq_hold child (sequential collection member beyond the
        # first) gets NO dispatch event: it is released by the parent
        # collector tick clearing the hold, after which the ordinary
        # QUEUED redrive path submits it with its existing reconciliation
        # safety. Until release it must remain invisible to dispatch.
        kind = "orchestrator-dispatch"
        if "dispatch_transport" not in snapshot:
            snapshot["dispatch_transport"] = "buildbot"
            execution.snapshot_json = json.dumps(snapshot)
        if not snapshot.get("seq_hold"):
            db.session.add(OutboxEvent(
                kind=kind,
                payload_json=json.dumps({"execution_id": execution.id})))
    if commit:
        db.session.commit()
    return execution


def create_unit_run(username: str, units: list[dict], commit: bool = True,
                    **kw) -> tuple:
    """Partitioned parallel run: a durable "parent" execution plus N
    identifiable "unit" children. Each unit dict is the frozen child
    assignment — {"index": i, "key": "shard 1/2", "shard": "1/2",
    "specs": [...]} — recorded in the child's immutable snapshot.
    Children dispatch independently through the normal capacity
    pipeline with isolated workspaces/report dirs; the parent
    aggregates their outcomes (aggregate_parent_runs) and propagates
    cancellation (request_cancel)."""
    if not units:
        raise DispatchError(
            "unit run requires at least one unit — an intentionally "
            "empty selection is a config error, not a zero-unit run")
    # ONE transaction: parent + every unit child + the expected count.
    # A crash mid-creation leaves no parent row at all — a parent with
    # unit_count unset can never exist, so a partially formed unit set
    # can never aggregate as if complete.
    parent = create_execution(username, role="parent",
                              commit=False, **kw)
    exs = []
    for u in units:
        i = int(u["index"])
        exs.append(create_execution(
            username, role="unit", parent_id=parent.id, unit_index=i,
            unit_key=str(u.get("key") or f"unit {i + 1}"),
            commit=False,
            extra_snapshot={"parent_id": parent.id,
                            "unit": u}, **kw))
    parent.unit_count = len(exs)
    if commit:
        db.session.commit()
    return parent, exs


_UNIT_TERMINAL = (ExecutionState.COMPLETED, ExecutionState.FAILED,
                  ExecutionState.CANCELED, ExecutionState.UNKNOWN)


# ---------- partitioned runs (Stage 4) ----------

def _cypress_discovery_base(binding):
    base = Path(binding.worktree_path or "")
    if binding.subdirectory:
        base = base / canonical_repo_path(binding.subdirectory)
    if not base.is_dir():
        raise DispatchError(
            "bound worktree is missing — sync the binding before "
            "partitioning")
    return base


def _validate_cypress_revision(binding, sha):
    if sha and sha != (binding.last_synced_sha or ""):
        raise DispatchError(
            f"spec manifest cannot be resolved at {sha[:12]} — the "
            f"worktree is at {(binding.last_synced_sha or '?')[:12]}; "
            "sync the binding so discovery matches the frozen "
            "revision")


def _cypress_config_patterns(base):
    """Literal specPattern/excludeSpecPattern from cypress.config.*."""
    cfg_file = next(
        (f for f in ("cypress.config.js", "cypress.config.ts",
                     "cypress.config.mjs", "cypress.config.cjs")
         if (base / f).is_file()), None)
    if not cfg_file:
        return "", ""
    import re as _re
    txt = (base / cfg_file).read_text(errors="replace")
    pat = ""
    m = _re.search(r"specPattern\s*:\s*[\"\']([^\"\']+)[\"\']",
                   txt)
    if m:
        pat = m.group(1)
    elif _re.search(r"specPattern\s*:", txt):
        raise DispatchError(
            f"{cfg_file} declares a non-literal specPattern "
            "(array/expression) — unsupported for automatic "
            "discovery; pass an explicit spec pattern")
    m = _re.search(
        r"excludeSpecPattern\s*:\s*[\"\']([^\"\']+)[\"\']",
        txt)
    return pat, (m.group(1) if m else "")


def _cypress_match(fnmatch, rel: str, glob_pat: str) -> bool:
    # fnmatch has no recursive-glob semantics: `**/` must also
    # match ZERO directories (cypress glob convention).
    if fnmatch.fnmatch(rel, glob_pat):
        return True
    return "**/" in glob_pat and fnmatch.fnmatch(
        rel, glob_pat.replace("**/", ""))


def _cypress_candidate_specs(base, pat, fnmatch):
    return sorted(repo_rel_posix(p, base) for p in base.glob(
        "**/*") if p.is_file() and _cypress_match(
            fnmatch, repo_rel_posix(p, base), pat)
        and not any(part.startswith(".") for part in
                    p.relative_to(base).parts))


def _apply_cypress_exclusions(specs, exclude_pattern, excl_from_cfg,
                              fnmatch):
    excl = [x.strip() for x in (
        exclude_pattern.strip() or excl_from_cfg).split(",")
        if x.strip()]
    for x in excl:
        specs = [s for s in specs
                 if not _cypress_match(fnmatch, s, x)]
    return specs


def _apply_cypress_selection(specs, selection):
    if not selection:
        return specs
    sel = set(selection)
    missing = sel - set(specs)
    if missing:
        raise DispatchError(
            "selected specs are not in the resolved manifest: "
            + ", ".join(sorted(missing)[:5]))
    return [s for s in specs if s in sel]


def _validate_cypress_manifest(specs):
    if not specs:
        raise DispatchError(
            "spec discovery resolved an empty manifest — check the "
            "spec pattern, exclusions and selection")
    # Invocation safety: Cypress --spec takes a comma-separated list
    # inside ONE argv element — a literal comma or newline in a path
    # would corrupt the invocation, so those paths are rejected
    # explicitly rather than mislaunched. Spaces and POSIX
    # separators are safe inside a single argv.
    unsafe = [sp for sp in specs
              if "," in sp or "\n" in sp or "\r" in sp
              or "\x00" in sp]
    if unsafe:
        raise DispatchError(
            "spec paths cannot be represented safely in a --spec "
            "list (comma/control characters): "
            + ", ".join(unsafe[:3]))


def discover_cypress_specs(binding, sha: str = "",
                           spec_pattern: str = "",
                           exclude_pattern: str = "",
                           selection=()) -> list:
    """Resolve the Cypress spec manifest at the selected revision —
    the frozen list a partitioned run is built from. Discovery is
    read-only on the bound worktree; a mismatched/stale revision is
    an explicit error, never a silent re-scan of a different tree."""
    import fnmatch
    base = _cypress_discovery_base(binding)
    _validate_cypress_revision(binding, sha)

    pat = spec_pattern.strip()
    excl_from_cfg = ""
    if not pat:
        # Honor the project's OWN effective configuration: read
        # specPattern/excludeSpecPattern out of cypress.config.*.
        # Simple string literals only — arrays, functions, env-
        # dependent config are rejected explicitly, never replaced by
        # a guessed fallback manifest.
        pat, excl_from_cfg = _cypress_config_patterns(base)
        pat = pat or "cypress/e2e/**/*.cy.*"
    specs = _cypress_candidate_specs(base, pat, fnmatch)
    specs = _apply_cypress_exclusions(
        specs, exclude_pattern, excl_from_cfg, fnmatch)
    specs = _apply_cypress_selection(specs, selection)
    _validate_cypress_manifest(specs)
    return specs


def partition_units(items: list, n: int, key_prefix: str,
                    payload_key: str) -> list:
    """Contiguous deterministic split — every item assigned to
    exactly one unit, assignments frozen in each child's snapshot.
    Requesting more units than items is an explicit error, not a
    silent empty unit."""
    if n < 1:
        raise DispatchError("unit count must be >= 1")
    if n > len(items):
        raise DispatchError(
            f"cannot split {len(items)} item(s) into {n} units — "
            f"at most {len(items)} non-empty units")
    base, extra = divmod(len(items), n)
    units, off = [], 0
    for i in range(n):
        take = base + (1 if i < extra else 0)
        part = items[off:off + take]
        off += take
        units.append({"index": i, "key": f"{key_prefix} {i + 1}/{n}",
                      payload_key: part})
    return units


def playwright_shard_units(n: int) -> list:
    """N playwright shard units — explicit i/N assignments; the
    framework does its own internal split, we freeze WHICH shard each
    unit owns."""
    if n < 2:
        raise DispatchError("sharded run requires at least 2 shards")
    if n > 64:
        raise DispatchError("shard count must be <= 64")
    return [{"index": i, "key": f"shard {i + 1}/{n}",
             "shard": f"{i + 1}/{n}"} for i in range(n)]


def _release_sequential_child(parent, children):
    if not parent.snapshot().get("collection_sequential"):
        return
    ordered = sorted(children, key=lambda child: (
        child.unit_index is None, child.unit_index or 0))
    changed = False
    for child in ordered:
        snapshot = child.snapshot()
        if not snapshot.get("seq_hold"):
            continue
        lower = [sibling for sibling in ordered
                 if (sibling.unit_index or 0) < (child.unit_index or 0)]
        if all(sibling.state in _UNIT_TERMINAL for sibling in lower):
            snapshot.pop("seq_hold", None)
            child.snapshot_json = json.dumps(snapshot)
            changed = True
        break
    if changed:
        db.session.commit()


def _propagate_parent_cancel(children):
    if all(child.state in _UNIT_TERMINAL for child in children):
        return False
    for child in children:
        if child.state not in _UNIT_TERMINAL and \
                child.state != ExecutionState.CANCEL_REQUESTED:
            request_cancel(child.id, "system", "parent run cancelled")
    return True


def _parent_rollup_outcome(children):
    if any(child.outcome == Outcome.FAILED for child in children):
        return Outcome.FAILED
    if any(child.outcome in (Outcome.INCOMPLETE, Outcome.NONE)
           or child.state in (ExecutionState.FAILED,
                              ExecutionState.UNKNOWN)
           for child in children):
        return Outcome.INCOMPLETE
    return Outcome.PASSED


def _finish_parent(parent, children, cancel_was_requested):
    parent.outcome = _parent_rollup_outcome(children)
    parent.state = ExecutionState.COMPLETED
    if cancel_was_requested or all(
            child.state == ExecutionState.CANCELED for child in children):
        parent.state = ExecutionState.CANCELED
        parent.outcome = Outcome.INCOMPLETE
    parent.finished_at = parent.finished_at or utcnow()
    unresolved = [child.id[:8] for child in children
                  if child.state in (ExecutionState.FAILED,
                                     ExecutionState.UNKNOWN)]
    if unresolved:
        parent.error_kind = "infrastructure"
        parent.error_text = ("unit execution(s) ended unresolved: "
                             + ", ".join(unresolved))


def aggregate_parent_runs() -> int:
    """Recompute parent executions from their unit children."""
    count = 0
    parents = Execution.query.filter(
        Execution.role == "parent",
        Execution.state.in_([ExecutionState.QUEUED,
                             ExecutionState.RUNNING,
                             ExecutionState.CANCEL_REQUESTED])).all()
    for parent in parents:
        if parent.unit_count is None:
            continue
        children = Execution.query.filter_by(parent_id=parent.id).all()
        if not children or len(children) < parent.unit_count:
            continue
        _release_sequential_child(parent, children)
        cancel_was_requested = (
            parent.state == ExecutionState.CANCEL_REQUESTED)
        if cancel_was_requested and _propagate_parent_cancel(children):
            continue
        if parent.state == ExecutionState.QUEUED and any(
                child.state != ExecutionState.QUEUED for child in children):
            parent.state = ExecutionState.RUNNING
            parent.started_at = parent.started_at or utcnow()
        if not all(child.state in _UNIT_TERMINAL for child in children):
            db.session.commit()
            count += 1
            continue
        _finish_parent(parent, children, cancel_was_requested)
        db.session.commit()
        count += 1
    return count


def queue_plan_executions(username: str, plan: Plan,
                          binding: GitBinding = None,
                          source_sha: str = "",
                          entries: list = None,
                          plan_run_id: str = "",
                          schedule_id: str = "",
                          trigger_origin: str = "",
                          run_config: dict = None,
                          extra_snapshot: dict = None,
                          commit: bool = True) -> tuple:
    """Queue one execution per plan entry under a shared plan_run_id —
    the durable handle that lets summaries, stop-on-failure and
    rerun-failed group attempts of the same run (§10)."""
    run_id = plan_run_id or new_plan_run_id()
    exs = []
    for entry in (entries if entries is not None else plan.entries):
        exs.append(create_execution(
            username, entry.suite, binding=binding, source_sha=source_sha,
            plan_id=plan.id, run_config=run_config,
            extra_snapshot={**(extra_snapshot or {}),
                            "plan_run_id": run_id},
            schedule_id=schedule_id, trigger_origin=trigger_origin,
            commit=False))
    if commit:
        db.session.commit()
    return run_id, exs


def new_plan_run_id() -> str:
    import uuid
    return uuid.uuid4().hex


def _retry_source_item(ex):
    if ex.suite is not None:
        return None
    source_item = (db.session.get(DiscoveredItem, ex.source_item_id)
                   if ex.source_item_id else None)
    if source_item is None:
        raise DispatchError(
            "the repository item this execution ran is no longer present "
            "in discovery — re-run it from the Discovered page instead of "
            "retrying")
    return source_item


def _retry_run_config(rc):
    # The snapshot stores normalized keys; create_execution consumes
    # the raw request keys — translate back so the retried execution
    # keeps its requested runner/runtime (and thus its transport).
    if rc.get("requested_runtime") and not rc.get("runtime_id"):
        rc["runtime_id"] = rc["requested_runtime"]
    if rc.get("requested_runner") and not rc.get("runner_id"):
        rc["runner_id"] = rc["requested_runner"]
    return rc


def retry_execution(username: str, ex: Execution, *,
                    extra_audit_event: str | None = None) -> Execution:
    """Queue the NEXT attempt as a new immutable execution (§10):
    retry_of links the chain, attempt increments, plan_run_id is kept so
    plan aggregation counts the latest attempt — never a rerun/mutation
    of the original row."""
    terminal = (ExecutionState.COMPLETED, ExecutionState.FAILED,
                ExecutionState.CANCELED, ExecutionState.UNKNOWN)
    if ex.state not in terminal:
        raise DispatchError(
            "only terminal executions can be retried — cancel first")
    snap = ex.snapshot()
    binding = (db.session.get(GitBinding, ex.binding_id)
               if ex.binding_id else None)
    source_item = _retry_source_item(ex)
    rc = _retry_run_config(dict(snap.get("run_config") or {}))
    new_ex = create_execution(
        username, ex.suite, binding=binding, source_sha=ex.source_sha,
        source_item=source_item,
        plan_id=snap.get("plan_id") or "",
        run_config=rc,
        extra_snapshot={
            "plan_run_id": snap.get("plan_run_id") or "",
            "retry_of": ex.id,
            "attempt": int(snap.get("attempt") or 1) + 1,
        },
        trigger_origin=("api" if username.startswith("api:") else "manual"),
        commit=False)
    audit_rows = [record_audit(
        username, "execution.retry_queued",
        f"{new_ex.id} (retry of {ex.id}, attempt "
        f"{int(snap.get('attempt') or 1) + 1})", commit=False)]
    if extra_audit_event is not None:
        audit_rows.append(record_audit(
            username, extra_audit_event, f"{ex.id} -> {new_ex.id}",
            commit=False))
    commit_audit_records(audit_rows)
    return new_ex


def _buildbot_configured() -> bool:
    """Buildbot is the sole orchestrator — 'configured' just means the
    loopback REST endpoint is known (installer/provisioner sets it)."""
    return bool(settings_mod.get("buildbot_endpoint"))


def _ssh_remote_cancel(ex: Execution) -> "bool | None":
    """Kill the detached remote process GROUP of an agentless-SSH run.

    The spec (host/user/key materialized at dispatch) lives in
    run-specs/<exid>.json; the remote pgid is <workdir>/run.pid —
    written by to_ssh_exec's setsid launch. Returns True only when
    remote death is verified (or nothing was ever launched), False on
    kill-attempted-but-unconfirmed, None when no SSH spec exists."""
    spec_path = buildbot_cfg.run_specs_dir() / f"{ex.id}.json"
    if not spec_path.is_file():
        return None
    try:
        spec = json.loads(spec_path.read_text())
        import base64
        import hashlib
        import shlex
        import socket as _sock
        import paramiko
        pkey = None
        for cls in (paramiko.Ed25519Key, paramiko.RSAKey,
                    paramiko.ECDSAKey):
            try:
                pkey = cls.from_private_key_file(spec["key_file"])
                break
            except paramiko.SSHException:
                continue
        if pkey is None:
            return False
        wd = spec["remote_workdir"]
        qwd = shlex.quote(wd)
        transport = paramiko.Transport(_sock.create_connection(
            (spec["host"], int(spec.get("port") or 22)), timeout=15))
        try:
            transport.start_client(timeout=15)
            approved = spec.get("host_key_fingerprint") or ""
            if approved:
                rk = transport.get_remote_server_key()
                fp = ("SHA256:" + base64.b64encode(
                    hashlib.sha256(rk.asbytes()).digest()
                ).decode().rstrip("="))
                if fp != approved:
                    return False  # never authenticate to the wrong host
            transport.auth_publickey(spec["username"], pkey)

            def _run(cmd, timeout=15):
                chan = transport.open_session(timeout=timeout)
                chan.settimeout(timeout)
                chan.exec_command(cmd)
                out = chan.makefile("rb").read()
                err = chan.makefile_stderr("rb").read()
                return chan.recv_exit_status(), (
                    out + err).decode(errors="replace").strip()

            _, pid = _run(f"cat {qwd}/run.pid 2>/dev/null || true")
            if not pid.isdigit():
                return True  # never launched — nothing to kill
            _run(f"kill -TERM -{pid} 2>/dev/null; sleep 1; "
                 f"kill -KILL -{pid} 2>/dev/null; true", timeout=20)
            # Wipe any delivered credential file — a killed run
            # must not leave secret material on the target. The
            # license pack is per-run staging too — installed
            # licenses under ~/.katalon/license persist.
            _run(f"rm -f {qwd}/.to_kre_cred {qwd}/.to_licpack.tar "
                 f"{qwd}/to-*.lic 2>/dev/null; true")
            time.sleep(1)
            _, out = _run(f"kill -0 {pid} 2>/dev/null "
                          "&& echo alive || echo dead")
            return out == "dead"
        finally:
            transport.close()
    except Exception:
        return False


def _request_buildbot_cancel(ex: Execution, reason: str) -> str:
    if not ex.dispatch_id:
        return reason
    try:
        transport = ex.snapshot().get("dispatch_transport")
        if transport != "buildbot":
            return reason
        # One call covers queued AND running (verified 4.3.0):
        # a claimed buildrequest's cancel stops the build and
        # the worker kills the remote process tree. A refused
        # call is surfaced — _redrive_cancels re-issues it each
        # tick until the buildrequest completes.
        if BuildbotAdapter.from_settings().cancel(_bb_brid(ex)):
            return reason
        return (reason + " " if reason else "") \
            + "[buildrequest cancel unconfirmed]"
    except Exception:
        return reason  # flag + lease expiry still bound the run


def _append_ssh_cancel_reason(reason: str, ssh_kill) -> str:
    prefix = (reason + " " if reason else "")
    if ssh_kill is True:
        return prefix + "[ssh remote group terminated]"
    if ssh_kill is False:
        return prefix + "[ssh remote kill UNCONFIRMED]"
    return reason


def _cancel_unit_children(ex: Execution, username: str, audit_rows) -> None:
    for c in Execution.query.filter_by(parent_id=ex.id).all():
        if c.state not in _UNIT_TERMINAL:
            _request_cancel_in_transaction(
                c.id, username, "parent run cancelled", audit_rows)


def _request_cancel_in_transaction(execution_id: str, username: str,
                                   reason: str, audit_rows) -> bool:
    ex = db.session.get(Execution, execution_id)
    if ex is None:
        return False
    if ex.state in (ExecutionState.COMPLETED, ExecutionState.FAILED,
                    ExecutionState.CANCELED):
        return False
    reason = _request_buildbot_cancel(ex, reason)
    # Agentless-SSH runs detach via setsid and the buildbot worker
    # SIGKILLs the dispatcher step (to_ssh_exec's SIGTERM handler never
    # runs) — the remote group survives unless the portal kills it
    # itself. CANCELED is only honest after remote death is confirmed.
    reason = _append_ssh_cancel_reason(reason, _ssh_remote_cancel(ex))
    ex.state = ExecutionState.CANCEL_REQUESTED
    ex.cancel_reason = reason[:256]
    audit_rows.append(record_audit(
        username, "execution.cancel_requested", execution_id, commit=False))
    # Parent cancellation owns the whole unit tree: every non-terminal
    # child — running AND queued — is cancelled (queued children are
    # blocked from ever launching). aggregate_parent_runs repeats this
    # sweep each tick, so propagation is restart-safe.
    if ex.role == "parent":
        _cancel_unit_children(ex, username, audit_rows)
    return True


def request_cancel(execution_id: str, username: str, reason: str = "", *,
                   extra_audit: tuple[str, str] | None = None) -> bool:
    """Cancel targets the actual process tree (§6); stays CANCEL_REQUESTED
    until termination is acknowledged — uncertainty is surfaced."""
    audit_rows = []
    try:
        ok = _request_cancel_in_transaction(
            execution_id, username, reason, audit_rows)
        if ok and extra_audit is not None:
            event, detail = extra_audit
            audit_rows.append(record_audit(username, event, detail,
                                           commit=False))
        if audit_rows:
            commit_audit_records(audit_rows)
        return ok
    except Exception:
        db.session.rollback()
        raise


# ---------- runner selection (§6) ----------

def capacity_limit(runner: Runner) -> int:
    """Dispatch ceiling = min(hardware slots, declared licence seats).
    Unset licence means unconstrained, never an assumed seat count."""
    if runner.license_slots:
        return min(runner.max_slots, runner.license_slots)
    return runner.max_slots


def effective_slots(runner: Runner) -> int:
    """Free capacity = capacity_limit - currently leased executions.
    A floating KRE licence is consumed per concurrent SESSION — the
    limit here prevents dispatching more KRE processes than either the
    hardware or the licence allowance permits (never multiplied)."""
    active = Execution.query.filter(
        Execution.runner_id == runner.id,
        Execution.state.in_(_ACTIVE_STATES),
    ).count()
    return max(0, capacity_limit(runner) - active)


def pick_runner(execution: Execution) -> Runner | None:
    """Enabled, non-draining runners with project scope and free slots —
    local and remote modes both eligible. PB workers known-unreachable
    are skipped: a healthy alternative with capacity should win (the
    health field is refreshed by the reconcile sweep each tick;
    explicit picks are unaffected — master queues honestly)."""
    runners = Runner.query.filter_by(enabled=True, draining=False).all()
    for runner in runners:
        allowed = json.loads(runner.allowed_projects or "[]")
        if allowed and execution.project_id not in allowed:
            continue
        if runner.target_type == "buildbot-worker" \
                and runner.health == "unreachable":
            continue
        if effective_slots(runner) <= 0:
            continue
        return runner
    return None


def _runtime_probe_blocked(rt) -> bool:
    """Non-KRE runtimes whose last probe returned a definitive
    negative readiness outcome are not dispatch candidates —
    scheduling onto a toolchain already proven absent would just
    produce a failed run. Uncertain states (not-checked,
    evidence-stale, checking) stay selectable; positive evidence is
    per the structured readiness_state set at probe time. KRE
    runtimes are untouched ("" / missing state → kre, no gate)."""
    if (rt.runtime_kind or "kre") == "kre":
        return False
    return rt.readiness_state in ("missing-dependency",
                                  "target-unavailable")


def _exec_readiness_detail(state):
    if state == "project-validation-required":
        return "project validation is required and incomplete"
    if state in ("ready-discovery", "not-checked", "checking",
                 "evidence-stale"):
        return (f"toolchain state is {state} — execution needs a "
                "positive probe plus per-project validation")
    return f"state is {state}"


def _exec_ready_block(rt, project_id: str, rc: dict) -> str:
    """Error string when an EXECUTION may not launch on this runtime
    for this project. Repository-discovery/collection operations
    (native_collect) need only toolchain readiness — the
    ready-execution pair evidence gates real runs. KRE untouched."""
    if (rt.runtime_kind or "kre") == "kre":
        return ""
    if rc.get("native_collect"):
        return ""
    from . import execution_readiness
    if execution_readiness.execution_ready(rt, project_id):
        return ""
    detail = _exec_readiness_detail(rt.readiness_state)
    return (f"runtime {rt.name!r} is not ready-execution for this "
            f"project ({detail}) — run 'Validate for project' on "
            "the infrastructure page")


def _runtime_at_capacity(runner, rt, execution) -> bool:
    rt_cap = _runtime_cap(rt)
    if rt_cap is None:
        return False
    used = int(db.session.execute(
        db.select(_runtime_active_subquery(runner, rt, execution.id))
    ).scalar() or 0)
    return used >= rt_cap


def _runtime_candidate(rt, execution, runner, rc):
    if not rt.enabled or _runtime_probe_blocked(rt):
        return "ineligible"
    if _exec_ready_block(rt, execution.project_id, rc):
        return "ineligible"
    allowed = json.loads(rt.allowed_projects or "[]")
    if allowed and execution.project_id not in allowed:
        return "ineligible"
    return "busy" if _runtime_at_capacity(runner, rt, execution) else "eligible"


def pick_runtime(execution: Execution, runner: Runner):
    rc = execution.snapshot().get("run_config") or {}
    eligible, busy = [], []
    for rt in runner.runtimes:
        candidate = _runtime_candidate(rt, execution, runner, rc)
        if candidate == "eligible":
            eligible.append(rt)
        elif candidate == "busy":
            # A full runtime is still eligible — the execution queues on
            # the capacity claim. Prefer a runtime with headroom, never
            # report "no compatible runtime" just for being busy.
            busy.append(rt)
    return (eligible or busy or [None])[0]


# ---------- worker ----------

def _cancel_check(execution_id: str):
    """Polls the durable cancel flag — the DB is the only authority, so a
    request-handler cancel reaches a worker in another process."""
    def check() -> bool:
        state = db.session.execute(
            db.text("SELECT state FROM executions WHERE id = :i"),
            {"i": execution_id},
        ).scalar()
        # db.Enum persists member names, not values.
        return state == ExecutionState.CANCEL_REQUESTED.name
    return check


class _DbCancelEvent:
    def __init__(self, execution_id):
        self.execution_id = execution_id
        self._check = _cancel_check(execution_id)

    def is_set(self):
        try:
            return self._check()
        except Exception:
            return False


def _transition(ex: Execution, state: ExecutionState) -> None:
    ex.state = state
    ex.heartbeat_at = utcnow()
    db.session.commit()


# States that consume a runner's capacity. UNKNOWN is included
# deliberately — an uncertain execution may still have a live process;
# it must not silently free a slot until an operator resolves it.
_ACTIVE_STATES = [
    ExecutionState.DISPATCHED, ExecutionState.PREPARING,
    ExecutionState.RUNNING, ExecutionState.COLLECTING,
    ExecutionState.NORMALIZING, ExecutionState.CANCEL_REQUESTED,
    ExecutionState.UNKNOWN,
]


def _active_count_subquery(runner: Runner, exclude_id):
    return (db.session.query(db.func.count(Execution.id))
            .filter(Execution.runner_id == runner.id,
                    Execution.id != exclude_id,
                    Execution.state.in_(_ACTIVE_STATES))
            .scalar_subquery())


def _pick_slot(ex: Execution, runner: Runner) -> int:
    """Free slot-builder index for this runner. A (builder, worker)
    pair serializes builds, so a runner's max_slots concurrency needs
    one builder per slot — we pick the lowest slot no other ACTIVE
    execution on this runner holds (hash offset spreads collisions;
    a collision only queues inside the slot's builder — never lost)."""
    slots = buildbot_cfg.slot_count(runner)
    if slots <= 1:
        return 0
    used = {s for (s,) in db.session.query(Execution.bb_slot).filter(
        Execution.runner_id == runner.id,
        Execution.id != ex.id,
        Execution.state.in_(_ACTIVE_STATES),
        Execution.bb_slot.isnot(None))}
    start = int(ex.id[:8], 16) % slots
    for k in range(slots):
        cand = (start + k) % slots
        if cand not in used:
            return cand
    return start


def requested_procs(ex: Execution) -> int:
    """Framework processes this run requests — the charge against
    runners.max_procs. It counts REQUESTED concurrency only:

      sequential        -> 1
      parallel N        -> N   (playwright --workers / pytest -n /
                                pabot --processes)
      framework-default -> kind-dependent: playwright auto-scales to
                           ~cpu/2 which is UNBOUNDED — charged
                           UNBOUNDED so a configured budget can never
                           be bypassed through unknown concurrency;
                           pytest/robot/cypress default is one process.
      parent            -> 0   (an aggregation parent owns no process;
                           only its unit children are charged)
      unit shard        -> its own requested count (a playwright shard
                           still launches --workers internally)

    This is NOT a cap on operating-system processes — node/npx/pytest
    helpers and browser subprocesses are outside the count."""
    if getattr(ex, "role", "") == "parent":
        return 0
    try:
        snap = ex.snapshot()
        rc = snap.get("run_config") or {}
    except Exception:
        return 1
    mode = rc.get("parallel_mode") or "default"
    if mode == "parallel":
        return max(1, int(rc.get("parallel") or 1))
    if mode == "default":
        # Kind resolves from the requested runtime (pre-assignment the
        # execution's runtime_id is still empty).
        rt = db.session.get(
            RuntimeConnection, rc.get("requested_runtime") or "")
        kind = getattr(rt, "runtime_kind", "") or ""
        if not kind and ex.runtime_id:
            rt = db.session.get(RuntimeConnection, ex.runtime_id)
            kind = getattr(rt, "runtime_kind", "") or ""
        if kind == "playwright":
            return UNBOUNDED_PROCS
    return 1


UNBOUNDED_PROCS = 1 << 20





def _active_procs_subquery(runner: Runner, exclude_id):
    """Sum of requested procs across active executions on the runner.
    Stored per execution in snapshot_json — dialect-aware JSON extraction
    reads it directly inside the CAS."""
    from sqlalchemy import Integer, cast, func
    procs = func.coalesce(cast(json_text(
        Execution.snapshot_json,
        "run_config", "parallel", coalesce_empty=False), Integer), 0)
    mode = json_text(Execution.snapshot_json,
                     "run_config", "parallel_mode")
    eff = db.case((mode == "parallel", procs), else_=1)
    return (db.session.query(func.coalesce(func.sum(eff), 0))
            .filter(Execution.runner_id == runner.id,
                    Execution.id != exclude_id,
                    Execution.state.in_(_ACTIVE_STATES))
            .scalar_subquery())


def _runner_cap(runner: Runner) -> int:
    return capacity_limit(runner)


def _runtime_cap(runtime: RuntimeConnection) -> int | None:
    """Effective per-runtime concurrent-session cap. Only KRE exposes
    the saved "Max parallel sessions" setting; other kinds return None
    (runner-level slots govern — the default 1 must not suddenly
    serialize them)."""
    if (runtime.runtime_kind or "") != "kre":
        return None
    try:
        return max(1, int(runtime.concurrency or 1))
    except (TypeError, ValueError):
        return 1


def _runtime_active_subquery(runner: Runner,
                             runtime: RuntimeConnection, exclude_id):
    """Active executions sharing this runtime's capacity group. For
    KRE the group is (runner, executable_path): duplicate runtime
    registrations pointing at the same install share ONE limit — a
    second RuntimeConnection row cannot bypass it."""
    group_ids = (db.session.query(RuntimeConnection.id)
                 .filter(RuntimeConnection.runner_id == runner.id,
                         RuntimeConnection.executable_path ==
                         runtime.executable_path,
                         RuntimeConnection.runtime_kind == "kre")
                 .scalar_subquery())
    return (db.session.query(db.func.count(Execution.id))
            .filter(Execution.runner_id == runner.id,
                    Execution.id != exclude_id,
                    Execution.runtime_id.in_(group_ids),
                    Execution.state.in_(_ACTIVE_STATES))
            .scalar_subquery())


def _assign_runner(ex: Execution, runner: Runner,
                   runtime: RuntimeConnection) -> bool:
    """Atomic QUEUED -> DISPATCHED assignment: runner/runtime/lease
    fields and the capacity check land in ONE conditional UPDATE, so
    two dispatchers can neither double-assign nor over-subscribe a
    runner's slots. Both the local path (then claims PREPARING) and
    the remote/agent path (agent picks up DISPATCHED) consume the slot
    here — capacity is reserved from assignment, not launch."""
    # Serialize capacity admission per runner: the conditional UPDATE
    # below evaluates its active-count subquery against a statement-
    # start snapshot under READ COMMITTED, so two dispatchers assigning
    # different executions concurrently both count zero active and
    # over-subscribe the runner (PostgreSQL failure mode; sqlite's
    # single-writer lock serialized the statements and masked this).
    # Locking the runner row FOR UPDATE makes the loser wait for the
    # winner's commit, then evaluate against committed state.
    (db.session.query(Runner)
     .filter(Runner.id == runner.id)
     .with_for_update()
     .first())
    conds = [
        Execution.id == ex.id,
        Execution.state == ExecutionState.QUEUED,
        _active_count_subquery(runner, ex.id) < _runner_cap(runner)]
    # Combined capacity: the new job's requested procs plus the
    # already-active proc sum must fit the process budget — an
    # admitted job can never bypass the intended budget through its
    # own parallel setting. NULL max_procs = job slots only.
    if runner.max_procs:
        conds.append(
            _active_procs_subquery(runner, ex.id)
            + requested_procs(ex) <= runner.max_procs)
    # Saved runtime-level concurrency (KRE "Max parallel sessions"):
    # enforced in the same atomic CAS — race-safe, and shared across
    # duplicate registrations of the same executable on this runner.
    rt_cap = _runtime_cap(runtime)
    if rt_cap is not None:
        conds.append(
            _runtime_active_subquery(runner, runtime, ex.id) < rt_cap)
    n = db.session.query(Execution).filter(*conds).update(
        {"state": ExecutionState.DISPATCHED,
              "runner_id": runner.id,
              "runtime_id": runtime.id,
              "lease_expires_at": utcnow() + timedelta(
                  seconds=LEASE_SECONDS),
              "heartbeat_at": utcnow(),
              "wait_reason": ""},
             synchronize_session=False)
    if n:
        # Durable ownership ledger — written in the SAME transaction
        # as the assignment: the reservation exists before the run
        # launches, keyed to this execution, released only on a
        # confirmed terminal state (UNKNOWN keeps it).
        db.session.add(ResourceReservation(
            execution_id=ex.id, runner_id=runner.id,
            resource_kind="slot", quantity=1,
            acquired_at=utcnow()))
        procs = requested_procs(ex)
        if procs:
            db.session.add(ResourceReservation(
                execution_id=ex.id, runner_id=runner.id,
                resource_kind="procs", quantity=procs,
                acquired_at=utcnow()))
    db.session.commit()
    if n:
        db.session.refresh(ex)
    else:
        db.session.rollback()
        ex.wait_reason = _capacity_block_reason(runner, ex, runtime)
        db.session.commit()
    return bool(n)


def _runtime_capacity_block(runner: Runner, ex: Execution,
                            rt: RuntimeConnection) -> str | None:
    rt_cap = _runtime_cap(rt)
    if rt_cap is None:
        return None
    used = int(db.session.execute(
        db.select(_runtime_active_subquery(runner, rt, ex.id))).scalar() or 0)
    if used < rt_cap:
        return None
    return (f"capacity: runtime '{rt.name}' parallel-session limit reached "
            f"({used}/{rt_cap} concurrent on this executable — raise the "
            "runtime's 'Max parallel sessions' or wait for a session to "
            "finish)")


def _process_budget_block(runner: Runner, ex: Execution) -> str | None:
    if not runner.max_procs:
        return None
    used = int(db.session.execute(
        db.select(_active_procs_subquery(runner, ex.id))).scalar() or 0)
    need = requested_procs(ex)
    if used + need <= runner.max_procs:
        return None
    free = max(0, runner.max_procs - used)
    return (f"capacity: '{runner.name}' process budget "
            f"{used}/{runner.max_procs} in use; this run requests {need} "
            f"(only {free} free)")


def _capacity_block_reason(runner: Runner, ex: Execution,
                           runtime: RuntimeConnection = None) -> str:
    """Why this runner could not admit the execution — the actionable
    wait reason surfaced instead of a silent QUEUED stall."""
    active = Execution.query.filter(
        Execution.runner_id == runner.id,
        Execution.id != ex.id,
        Execution.state.in_(_ACTIVE_STATES)).count()
    cap = capacity_limit(runner)
    if active >= cap:
        lic = (f" (licence seats {runner.license_slots})"
               if runner.license_slots else "")
        return (f"capacity: runner '{runner.name}' job slots full "
                f"({active}/{cap} in use{lic})")
    rt = runtime or (db.session.get(RuntimeConnection, ex.runtime_id)
                     if ex.runtime_id else None)
    if rt is not None:
        reason = _runtime_capacity_block(runner, ex, rt)
        if reason:
            return reason
    reason = _process_budget_block(runner, ex)
    if reason:
        return reason
    return f"capacity: assignment race on '{runner.name}' — retrying"


def _claim_for_start(ex: Execution,
                     runner: Runner | None = None) -> bool:
    """Atomic QUEUED|DISPATCHED -> PREPARING claim — the precise launch
    boundary AND the capacity check, in one UPDATE. Below it the
    execution is cancel-scope; at/above it, started work runs (or takes
    CANCEL_REQUESTED). When a runner is given, the same conditional
    UPDATE also requires the runner's active count < its effective
    capacity — a slot is consumed atomically with the launch claim, so
    two dispatchers racing one remaining slot cannot both win."""
    q = db.session.query(Execution).filter(
        Execution.id == ex.id,
        Execution.state.in_([ExecutionState.QUEUED,
                             ExecutionState.DISPATCHED]))
    if runner is not None:
        # Serialize capacity claims per runner: two dispatchers racing
        # one remaining slot both evaluate the active-count subquery
        # against pre-commit state under READ COMMITTED and could both
        # win (sqlite never exposed this — its write lock serializes
        # whole transactions). Locking the runner row FOR UPDATE makes
        # the loser wait for the winner's commit and re-evaluate
        # against committed state. No-op on sqlite (no row locking),
        # where the file lock already provides the serialization.
        (db.session.query(Runner)
         .filter(Runner.id == runner.id)
         .with_for_update()
         .first())
        q = q.filter(_active_count_subquery(runner, ex.id)
                     < _runner_cap(runner))
        rt = (db.session.get(RuntimeConnection, ex.runtime_id)
              if ex.runtime_id else None)
        rt_cap = _runtime_cap(rt) if rt is not None else None
        if rt_cap is not None:
            q = q.filter(
                _runtime_active_subquery(runner, rt, ex.id) < rt_cap)
    n = q.update({"state": ExecutionState.PREPARING,
                  "heartbeat_at": utcnow()},
                 synchronize_session=False)
    db.session.commit()
    if n:
        db.session.refresh(ex)
    else:
        db.session.rollback()
    return bool(n)


def _explicit_runner(ex, runner_id):
    runner = db.session.get(Runner, runner_id)
    allowed = json.loads(runner.allowed_projects or "[]") if runner else []
    if (not runner or not runner.enabled or runner.draining
            or (allowed and ex.project_id not in allowed)):
        return None, (f"explicitly selected runner {runner_id[:12]}… is "
                      "unavailable or out of scope for this project — no "
                      "fallback to another target")
    return runner, ""


def _runtime_requested_runner(ex, runtime_id):
    runtime = db.session.get(RuntimeConnection, runtime_id)
    runner = (runtime.runner if runtime and runtime.runner
              and runtime.runner.enabled and not runtime.runner.draining
              else None)
    if runner is None and runtime:
        return None, (f"runtime {runtime_id[:12]}… target is disabled or "
                      "draining — no fallback")
    runner = runner or ex.runner or pick_runner(ex)
    return runner, "" if runner else None


def _select_dispatch_runner(ex, requested_runner, requested_runtime):
    if requested_runner:
        return _explicit_runner(ex, requested_runner)
    if requested_runtime:
        runner, error = _runtime_requested_runner(ex, requested_runtime)
        if error is None:
            return None, ""
        return runner, error
    runner = ex.runner or pick_runner(ex)
    return runner, "" if runner else None


def _explicit_runtime(ex, runner, runtime_id, run_config):
    runtime = db.session.get(RuntimeConnection, runtime_id)
    allowed = json.loads(runtime.allowed_projects or "[]") if runtime else []
    if (not runtime or not runtime.enabled
            or runtime.runner_id != runner.id
            or _runtime_probe_blocked(runtime)
            or (allowed and ex.project_id not in allowed)):
        return None, (f"explicitly selected runtime {runtime_id[:12]}… is "
                      "unavailable or incompatible with the selected "
                      "runner — no fallback")
    blocked = _exec_ready_block(runtime, ex.project_id, run_config)
    return (None, blocked) if blocked else (runtime, "")


def _select_runner_runtime(ex: Execution):
    """Resolve the runner/runtime pair without retargeting explicit picks."""
    run_config = ex.snapshot().get("run_config") or {}
    requested_runner = run_config.get("requested_runner") or ""
    requested_runtime = run_config.get("requested_runtime") or ""
    runner, error = _select_dispatch_runner(ex, requested_runner,
                                            requested_runtime)
    if error:
        return None, None, error
    if runner is None:
        return None, None, ""
    if requested_runtime:
        runtime, error = _explicit_runtime(ex, runner, requested_runtime,
                                           run_config)
        return (None, None, error) if error else (runner, runtime, "")
    runtime = ex.runtime or pick_runtime(ex, runner)
    if runtime is None:
        return None, None, (
            "no enabled compatible runtime connection on runner "
            f"{runner.name!r} — register an existing KRE installation")
    return runner, runtime, ""


def _api_creator_allowed(token_name, project_id, user_model):
    toks = ApiToken.query.filter_by(name=token_name, revoked_at=None).all()
    for tok in toks:
        if not tok.project_allowed(project_id):
            continue
        owner = user_model.query.filter_by(username=tok.created_by).first()
        if owner is None or (owner.is_active and
                             owner.project_allowed(project_id)):
            return True
    return False


def _creator_still_allowed(ex: Execution) -> bool:
    """Dispatch-time authorization recheck for pending work.

    - Portal-created runs carry the creator's username: the user must
      still exist, be active, and hold membership on the execution's
      project. Scheduled runs stamp the schedule's creator — the same
      rule makes a member-removed user's schedules stop launching
      (they never become anonymous system work).
    - API-created runs carry ``api:<token name>``: at least one live
      token by that name must exist whose project scope covers the
      execution — and whose owner, if a known user, is active and
      still a member.
    - Any other identity (system, imports, legacy rows) is not
      portal-authorized work — no membership check applies."""
    from .models import User
    uname = ex.created_by or ""
    if uname.startswith("api:"):
        return _api_creator_allowed(uname[4:], ex.project_id or "", User)
    u = User.query.filter_by(username=uname).first()
    if u is None:
        return True
    return bool(u.is_active and u.project_allowed(ex.project_id or ""))


def _revalidate_source_target(ex):
    target = ex.snapshot().get("source_target")
    if not target:
        return ""
    current = DiscoveredItem.query.filter_by(
        binding_id=target["binding_id"], kind=target["kind"],
        path=target["path"]).first()
    if current is not None:
        return ""
    return (f"source definition {target['kind']} {target['path']!r} is "
            "no longer in the binding's inventory — run rejected "
            "(no retargeting)")


def _dispatch_prechecks(ex) -> bool:
    """Validate state, authorization, and inventory target at the
    dispatch boundary. Returns False after recording the visible skip or
    failure when launch must not proceed."""
    # Dispatch boundary: only still-pending work may enter the machine —
    # an execution cancelled while its outbox event waited (user cancel
    # or plan stop-on-failure enforcement) is skipped, never launched.
    if ex.state not in (ExecutionState.QUEUED, ExecutionState.DISPATCHED):
        record_audit("system", EXECUTION_DISPATCH_SKIPPED,
                     f"{ex.id}: state={ex.state.value}")
        return False
    # Authorization recheck at the dispatch boundary: work queued by a
    # user who has since lost project membership (or been deactivated)
    # — or by an API token that was revoked / whose owner lost access —
    # must NOT launch. Membership removal takes effect on the next
    # protected request; queued-but-unlaunched work IS a pending
    # request, so it is rechecked here and fails visibly rather than
    # running detached from any current authorization.
    if not _creator_still_allowed(ex):
        _fail(ex, "access",
              "submitter no longer has access to this project "
              "(membership removed, account deactivated, or token "
              "revoked) — pending work blocked at dispatch",
              commit=False)
        record_audit("system", "execution.access_blocked",
                     f"{ex.id}: created_by={ex.created_by}")
        return False
    # The inventory row is replaceable per-SHA — re-validate the durable
    # triple, not the row id. A removed/renamed/type-changed definition
    # fails VISIBLY, never silently retargets.
    target_error = _revalidate_source_target(ex)
    if target_error:
        _fail(ex, "config", target_error)
        return False
    return True


def _prepare_attempt_workspace(ex, runner, attempt_dir: Path,
                               report_dir: Path):
    """Claim the start boundary and prepare the isolated attempt tree."""
    if not _claim_for_start(ex, runner):
        db.session.refresh(ex)
        if ex.state in (ExecutionState.CANCELED,
                        ExecutionState.CANCEL_REQUESTED):
            record_audit("system", EXECUTION_DISPATCH_SKIPPED,
                         f"{ex.id}: cancelled before launch boundary")
        # else: capacity won the race — stays queued for the next
        # tick; runner_id assignment is harmless until it starts.
        return None
    attempt_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    source_dir = _resolve_source(ex)
    project_dir = kre_adapter.prepare_workspace(
        source_dir, attempt_dir, ex.source_sha
    )
    ex.workspace_path = str(attempt_dir)
    ex.report_dir = str(report_dir)
    ex.started_at = utcnow()
    return project_dir


def _register_gating_log(ex, gating_log: Path, *, commit: bool = True) -> None:
    db.session.add(Artifact(
        execution_id=ex.id, kind="log",
        rel_path="logs/kre-gating.log",
        sha256=results_mod.sha256_file(gating_log),
        size=gating_log.stat().st_size,
        mime="text/plain", mapped=False))
    if commit:
        db.session.commit()


def _apply_kre_option_gating(ex, runtime, rc, log_dir: Path):
    """Apply version-gated KRE options. Returns ``(flags, accepted)``;
    rejected launches are failed and their evidence registered here."""
    # Version-gated options (§5): requested flags the detected KRE
    # build does not support are dropped with an evidence note —
    # never emitted as guessed flags.
    flags, dropped = kre_adapter.gated_flags(
        runtime.detected_version, rc.get("kre_options") or {})
    if not dropped:
        return flags, True
    # Explicit options the runtime cannot accept are REJECTED
    # before the process launches — the requested execution
    # semantics would change silently otherwise. Acknowledgement
    # (run_config.kre_options_allow_drop) is opt-in and audited.
    allow = bool(rc.get("kre_options_allow_drop"))
    log_dir.mkdir(parents=True, exist_ok=True)
    decision = "drop (operator-acknowledged)" if allow else "reject"
    note = (
        f"version-gated options for KRE "
        f"{runtime.detected_version or 'unknown'} — "
        f"dropped: {', '.join(dropped)}; requested: "
        f"{json.dumps(rc.get('kre_options') or {})}; "
        f"decision: {decision}")
    (log_dir / "kre-gating.log").write_text(note + "\n",
                                          encoding="utf-8")
    if allow:
        record_audit("system", "kre.options_gated", f"{ex.id}: {note}")
        return flags, True
    _fail(ex, "infrastructure",
          f"KRE option gating rejected {len(dropped)} "
          f"requested option(s) for detected version "
          f"{runtime.detected_version or 'unknown'}: "
          + ", ".join(dropped)
          + " — launch aborted before dispatch; acknowledge "
            "in run config to proceed without them", commit=False)
    # The rejection record is registered evidence — _fail
    # skips _collect, so the gating log is filed here.
    _register_gating_log(ex, log_dir / "kre-gating.log", commit=False)
    record_audit("system", "kre.options_rejected", f"{ex.id}: {note}")
    return flags, False


def _install_offline_licenses(ex, runtime) -> bool:
    _lic_mode = (runtime.licensing_mode or "online").strip() or "online"
    if _lic_mode != "offline":
        return True
    # Managed offline licenses: install into the execution
    # account's ~/.katalon/license BEFORE launch — KRE
    # verifies the .lic itself; a missing/invalid file can
    # only produce a license failure, never a false pass.
    try:
        _lics = _resolve_license_secrets(runtime, project_id=ex.project_id)
    except DispatchError as exc:
        _fail(ex, getattr(exc, "credential_kind", "config"), str(exc))
        return False
    if not _lics:
        return True
    try:
        _install_licenses_local(runtime, _lics)
    except OSError as exc:
        _fail(ex, "infrastructure",
              f"to_license: local license install failed: {exc}")
        return False
    return True


def _build_local_kre_args(ex, runner, runtime, rc, project_dir,
                          report_dir, flags):
    """Validate runtime choices, licensing, and build the KRE argv."""
    ok_b, browser_val = kre_adapter.validate_browser(
        rc.get("browser", ""), runner.os_arch if runner else "")
    if not ok_b:
        _fail(ex, "config", browser_val)
        return None
    # Licensing gate (licensing-mode aware — the local path had
    # no gate at all and would launch katalonc unlicensed).
    lic_gate = _kre_licensing_gate(runtime)
    if lic_gate:
        _fail(ex, "config", lic_gate)
        return None
    if not _install_offline_licenses(ex, runtime):
        return None
    _lic_mode = (runtime.licensing_mode or "online").strip() or "online"
    _srv_url = ((runtime.license_server_url or "").strip()
                if _lic_mode == "private" else "")
    return kre_adapter.build_args(
        executable=runtime.executable_path,
        project_path=str(project_dir),
        suite_path=_snapshot_suite_path(ex),
        report_dir=str(report_dir),
        profile=rc.get("profile", "default"),
        browser=browser_val or CHROME_HEADLESS,
        remote_webdriver_url=rc.get("remote_webdriver_url", ""),
        remote_webdriver_type=rc.get("remote_webdriver_type", ""),
        collection=bool(rc.get("collection")),
        extra=flags,
        server_url=_srv_url,
        org_id=(runtime.license_org_id or "").strip(),
    )


def _invoke_local_kre(ex, args, runtime, rc, attempt_dir: Path,
                      log_dir: Path):
    """Run KRE with credential redaction and secure-credential cleanup."""
    _transition(ex, ExecutionState.RUNNING)
    # Invocation credential (§5): the VALUE reaches KRE through the
    # documented console.properties mechanism, never -apiKey argv —
    # Katalon records launcher argv into the engine workspace
    # .metadata/.log. run_invocation still scrubs every log/artifact.
    creds = _redact_values(runtime)
    # Remote WebDriver URL may embed user:pass@ — scrub the
    # userinfo portion from logs/audit/artifacts like any secret.
    rw_url = rc.get("remote_webdriver_url") or ""
    if "://" in rw_url and "@" in rw_url:
        creds.append(rw_url.split("@", 1)[0].split("://", 1)[1])
    secure_dir = None
    if creds:
        try:
            args, secure_dir = kre_adapter.console_properties_invocation(
                args, creds[0], attempt_dir)
        except kre_adapter.KreError as exc:
            _fail(ex, "config", str(exc))
            return None
    # Timeout: run_invocation's process-group kill is the same safe
    # path as cancel — a timed-out tree is never left running while
    # its slot reports free (wait/force-kill before release).
    try:
        return kre_adapter.run_invocation(
            args, log_dir, cancel_event=_DbCancelEvent(ex.id),
            timeout_s=int(rc.get("timeout_seconds") or 3600),
            redact=creds,
        )
    finally:
        if secure_dir is not None:
            shutil.rmtree(secure_dir, ignore_errors=True)


def _finish_local_execution(ex, result, canceled: bool) -> None:
    if canceled:
        ex.outcome = Outcome.INCOMPLETE
        db.session.commit()
    else:
        error_kind = kre_adapter.classify_error(result)
        if error_kind:
            ex.error_kind = error_kind
            ex.error_text = f"KRE reported a {error_kind} error"
            db.session.commit()

    # Evidence export still runs for canceled executions —
    # partial evidence is real. Only the terminal state differs.
    _transition(ex, ExecutionState.FINALIZING)
    _sync_git(ex)

    if canceled:
        ex.state = ExecutionState.CANCELED
    else:
        ex.state = (ExecutionState.FAILED if ex.error_kind
                    else ExecutionState.COMPLETED)
    db.session.commit()


def run_execution(execution_id: str) -> None:
    """Run one execution through the full state machine. Any infra error is
    recorded; test failures do not stop collection (§7)."""
    ex = db.session.get(Execution, execution_id)
    if ex is None:
        return
    if not _dispatch_prechecks(ex):
        return
    # Explicit execution target (run_config.requested_runner/runtime):
    # re-validate eligibility HERE — drain/disable/mismatch may have
    # happened since the form was filled. An unavailable explicit pick
    # REJECTS visibly — never silently falls back to another target.
    runner, runtime, sel_err = _select_runner_runtime(ex)
    if sel_err:
        _fail(ex, "infrastructure", sel_err)
        return
    if runner is None:
        # Stay QUEUED — retry the next worker tick; do NOT mark
        # DISPATCHED (the assignment CAS requires QUEUED).
        return
    # Local path: consume the slot atomically, then claim PREPARING.
    if not _assign_runner(ex, runner, runtime):
        return   # lost race — another dispatcher owns it, or cancelled

    workspace_root = Path(
        runtime.workspace_root or runner.workspace_root
        or Path(current_app.instance_path) / "workspaces"
    )
    attempt_dir = workspace_root / execution_id
    report_dir = attempt_dir / "Reports"
    log_dir = attempt_dir / "logs"

    try:
        project_dir = _prepare_attempt_workspace(ex, runner, attempt_dir, report_dir)
        if project_dir is None:
            return
        rc = ex.snapshot().get("run_config") or {}
        flags, accepted = _apply_kre_option_gating(
            ex, runtime, rc, log_dir)
        if not accepted:
            return
        args = _build_local_kre_args(
            ex, runner, runtime, rc, project_dir, report_dir, flags)
        if args is None:
            return
        result = _invoke_local_kre(
            ex, args, runtime, rc, attempt_dir, log_dir)
        if result is None:
            return
        ex.exit_status = result.exit_status
        ex.finished_at = utcnow()

        # Collection ALWAYS runs — including after failures (§5, §7).
        _transition(ex, ExecutionState.COLLECTING)
        _collect(ex, report_dir, log_dir, result.exit_status)

        _transition(ex, ExecutionState.NORMALIZING)
        _normalize(ex)

        canceled = (result.canceled
                    or ex.state == ExecutionState.CANCEL_REQUESTED)
        _finish_local_execution(ex, result, canceled)
    except DispatchError as exc:  # configuration problem — name it
        _fail(ex, "config", str(exc))
    except Exception as exc:  # infrastructure failure — record honestly
        _fail(ex, "infrastructure", f"{type(exc).__name__}: {exc}")
    finally:
        runner.heartbeat_at = utcnow()
        runner.health = "ok"
        db.session.commit()

def _resolve_runtime_secret(runtime: RuntimeConnection,
                            project_id: str = "") -> str:
    """Resolve ``runtime.credential_ref`` with distinct failure
    causes — never a secret value in the exception text.

    - unknown reference (no SecretRef row) → names the missing ref
    - denied access: ref exists but its kind is not ``runtime`` —
      git/ssh/buildbot secrets are not usable for KRE invocation
    - scope denial: no authorization grant covers this
      project/runtime/runner → ``credential-scope`` denial before any
      decryption or delivery (revocation is effective at claim time)
    - missing/undecryptable material → the store's masked SecretError
      propagates.
    """
    from .execution import SecretRef
    from .secrets_store import SecretError, read_secret, scope_allows
    ref = runtime.credential_ref
    row = SecretRef.query.filter_by(name=ref).first()
    if row is None:
        exc = DispatchError(
            f"runtime credential reference {ref!r} does not exist — "
            "create it under System → Secrets (kind 'runtime')")
        exc.credential_kind = "config"
        raise exc
    if row.kind != "runtime":
        exc = DispatchError(
            f"credential {ref!r} is a {row.kind!r}-kind secret — only "
            "'runtime' secrets may be used for KRE invocation")
        exc.credential_kind = "config"
        raise exc
    if not scope_allows(ref, project_id=project_id,
                        runtime_id=runtime.id,
                        runner_id=runtime.runner_id):
        exc = DispatchError(
            f"credential-scope: credential {ref!r} is not authorized "
            "for this project/runtime — an administrator must grant "
            "scope under System → Secrets")
        exc.credential_kind = "config"
        raise exc
    try:
        return read_secret(current_app._get_current_object(), ref)
    except SecretError as exc:
        err = DispatchError(
            f"runtime credential {ref!r} could not be resolved: "
            f"{exc}")
        err.credential_kind = "infrastructure"
        raise err from exc


def _offline_license_config_error(runtime):
    for ref in runtime.license_ref_names():
        from .execution import SecretRef
        row = SecretRef.query.filter_by(name=ref).first()
        if row is None:
            return (f"license secret {ref!r} does not exist — create it "
                    "under System → Secrets (kind 'license')")
        if row.kind != "license":
            return (f"license reference {ref!r} is a {row.kind!r}-kind "
                    "secret — only 'license' secrets may be provisioned "
                    "as offline licenses")
    return ""


def _private_license_config_error(runtime, has_cred):
    if not (runtime.license_server_url or "").strip():
        return ("private licensing mode requires a license server URL — "
                "set it on the runtime; an empty URL never silently "
                "falls back to the public Katalon service")
    if not has_cred:
        return ("private licensing mode requires an API-key credential — "
                "set a 'runtime' credential_ref (System → Secrets) or a "
                "legacy credential_file")
    return ""


def _kre_licensing_gate(runtime: RuntimeConnection) -> str:
    """Licensing-mode-aware pre-dispatch gate
    (docs/kre-licensing-modes.md). Returns the failure text (config
    error) or "" when the runtime's licensing config is dispatchable.

    - online (default): the historical contract — a managed
      credential_ref or operator-placed credential_file is required;
      KRE would otherwise launch unlicensed and still report
      completion.
    - offline: an API key is NOT required — the license is the
      machine-bound .lic under the execution account's
      ~/.katalon/license. Managed refs (license-kind secrets) are
      validated here; an empty set means operator-provisioned — the
      probe reports presence and KRE's own verdict governs (it can
      never yield a false PASS: ISS-013/ISS-014 classification).
    - private: online semantics plus license_server_url — a private
      instance without its URL is a config error, not a silent
      fallback to the public service.
    """
    mode = (runtime.licensing_mode or "online").strip() or "online"
    if mode == "offline":
        return _offline_license_config_error(runtime)
    org_error = kre_adapter.validate_org_id(runtime.license_org_id or "")
    if org_error:
        return org_error
    has_cred = bool(runtime.credential_ref
                    or (runtime.credential_file or "").strip())
    if mode == "private":
        return _private_license_config_error(runtime, has_cred)
    # online (and any unrecognised value is treated as online — a
    # mistyped mode must not silently weaken the credential gate)
    if not has_cred:
        return ("KRE credential configuration missing — set a "
                "'runtime' credential_ref (System → Secrets) or a "
                "legacy credential_file on the runtime before "
                "dispatch")
    return ""


def _resolve_license_secrets(runtime: RuntimeConnection,
                             project_id: str = "") -> list:
    """Resolve each license-kind secret to bytes for managed offline
    provisioning — scope-enforced like runtime credentials: a grant
    covering this project/runtime/runner must exist BEFORE any
    decryption. Returns [bytes]."""
    from .secrets_store import SecretError, read_secret, scope_allows
    out = []
    for ref in runtime.license_ref_names():
        if not scope_allows(ref, project_id=project_id,
                            runtime_id=runtime.id,
                            runner_id=runtime.runner_id):
            exc = DispatchError(
                f"credential-scope: license {ref!r} is not "
                "authorized for this project/runtime — an "
                "administrator must grant scope under "
                "System → Secrets")
            exc.credential_kind = "config"
            raise exc
        try:
            out.append(read_secret(current_app._get_current_object(),
                                   ref).encode())
        except SecretError as exc:
            err = DispatchError(
                f"license {ref!r} could not be resolved: {exc}")
            err.credential_kind = "infrastructure"
            raise err from exc
    return out


def _stage_license_pack(ex: Execution,
                        runtime: RuntimeConnection) -> dict:
    """Resolve + stage managed offline licenses for this run.
    Returns the spec's license_install dict, or {} when the runtime
    has no managed licenses (operator-provisioned or online mode).
    The .lic bodies are Katalon-issued material — staged 0600,
    pushed by FileDownload/SFTP, never in argv/properties/logs."""
    names = runtime.license_ref_names()
    if not names:
        return {}
    items = _resolve_license_secrets(runtime, project_id=ex.project_id)
    stage, files = buildbot_cfg.write_run_license_pack(ex.id, items)
    return {"mastersrc": stage, "stage": stage, "files": files}


def _lic_dir_home() -> str:
    """Controller-local license dir for offline KRE on a local
    target — the execution account's own home."""
    return str(Path.home() / ".katalon" / "license")


def _install_licenses_local(_runtime: RuntimeConnection,
                            items: list) -> list:
    """Install managed .lic bodies into ~/.katalon/license on the
    controller host (local target) — the same to-<sha>.lic ownership
    contract as remote installs: only to-* names, content-addressed
    idempotency, .to_managed ledger. Returns installed names."""
    import hashlib
    ldir = Path(_lic_dir_home())
    ldir.mkdir(parents=True, exist_ok=True)
    marker = ldir / ".to_managed"
    installed = []
    for value in items:
        digest = hashlib.sha256(value).hexdigest()
        name = f"to-{digest[:12]}.lic"
        dest = ldir / name
        if not dest.exists():
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(value)
        installed.append(name)
        line = f"{digest}  {name}  user={os.environ.get('USER', '?')}"
        existing = marker.read_text() if marker.exists() else ""
        if line.split("  user=")[0] not in existing:
            with open(marker, "a") as f:
                f.write(line + "\n")
    return installed


def _redact_values(runtime: RuntimeConnection) -> list:
    """Resolve a runtime credential ref to VALUES for log scrubbing only —
    the secret itself never enters argv, artifacts, audit, or exports."""
    if not runtime or not runtime.credential_ref:
        return []
    from .secrets_store import SecretError, read_secret
    try:
        return [read_secret(current_app._get_current_object(),
                            runtime.credential_ref)]
    except SecretError as exc:
        err = DispatchError(
            f"runtime credential {runtime.credential_ref!r} is "
            f"configured but cannot be resolved: {exc}")
        err.credential_kind = "infrastructure"
        raise err from exc


def _fail(ex: Execution, kind: str, text: str, *, commit: bool = True) -> None:
    ex.state = ExecutionState.FAILED
    ex.error_kind = kind
    ex.error_text = text[:2000]
    ex.finished_at = utcnow()
    ex.outcome = Outcome.INCOMPLETE
    if commit:
        db.session.commit()


def _collect_framework(ex: Execution) -> str:
    """Framework for a native-collect run — from the referenced
    FrameworkProject, or the source item's framework."""
    fp_id = (ex.snapshot().get("run_config") or {}).get("fp_id", "")
    if fp_id:
        from .execution import FrameworkProject
        fp = db.session.get(FrameworkProject, fp_id)
        if fp:
            return fp.framework
    st = (ex.snapshot().get("source_target") or {})
    return st.get("framework", "")


def _resolve_source(ex: Execution) -> Path:
    """Source contents for the isolated workspace: the binding's synced
    worktree (recorded SHA), never project code executed at index time."""
    if ex.binding_id:
        binding = db.session.get(GitBinding, ex.binding_id)
        if binding and binding.worktree_path:
            base = Path(binding.worktree_path)
            if binding.subdirectory:
                base = base / canonical_repo_path(binding.subdirectory)
            return base
    return Path(ex.workspace_path or "/nonexistent")


def _snapshot_suite_path(ex: Execution) -> str:
    # An explicitly selected discovered suite/collection path takes
    # precedence; otherwise the first entry's case_ref (existing
    # suite-list semantics).
    rc = ex.snapshot().get("run_config") or {}
    if rc.get("suite_path"):
        return canonical_repo_path(rc["suite_path"])
    entries = [e for e in ex.snapshot().get("entries", []) if e.get("enabled")]
    first = canonical_repo_path(entries[0]["case_ref"]) if entries else ""
    return first or "Test Suites/suite"


def _project_capture_policy(project_id: str) -> dict:
    """Resolve the project's capture policy for snapshotting —
    missing projects default to collect-everything (historical)."""
    from .capture import normalize_policy
    p = db.session.get(Project, project_id) if project_id else None
    return p.capture_policy() if p else normalize_policy({})


# Supported input bound for a single junit document (see _normalize):
# hashing+parsing is one blocking in-memory operation with no intra-op
# lease renewal — unbounded input could outlive the collection lease
# and defeat dead-owner recovery, or exhaust memory in the hash read.
# Larger files are rejected as unsupported input and surfaced, never
# silently swallowed. Module-level so tests can monkeypatch the bound.
JUNIT_PARSE_CAP_BYTES = 256 * 1024 * 1024


# Slow-parse protection: one junit document within the 256 MiB input
# bound is still a single blocking parse. Within the bound, parse time
# is CPU-bound and short for realistic reports, but pathological-yet-
# valid documents (deep nesting, huge attribute fan-out) can stretch
# it. Rather than trusting a rate estimate, large-enough files are
# parsed on a worker thread while the collector thread renews the
# lease — with two hard safety properties:
#   1. renewal is cancellation/ownership-aware: it stops the moment the
#      row leaves the collector's live states, so a cancel or terminal
#      transition is never masked;
#   2. renewal is BOUNDED (cap below): past the cap the collector stops
#      renewing, lease expiry restores dead-owner recovery exactly as
#      before, and replay idempotence covers the redrive. A wedged
#      parse can therefore never pin the execution forever.
PARSE_RENEWAL_THRESHOLD_BYTES = 8 * 1024 * 1024
PARSE_RENEWAL_CAP_SECONDS = 600


class ParseRenewalExpired(Exception):
    """The parse outlasted even the bounded renewal window — surfaced
    as unparsable evidence, never silent."""


def _value_or_default(value, default):
    return value if value else default


def _parsed_case_from_json(item: dict):
    from .results import ParsedCase
    return ParsedCase(
        name=str(_value_or_default(item.get("name"), "<unnamed>")),
        classname=str(_value_or_default(item.get("classname"), "")),
        status=str(_value_or_default(item.get("status"), "error")),
        duration_s=float(_value_or_default(item.get("duration_s"), 0.0)),
        message=str(_value_or_default(item.get("message"), "")),
        iteration=int(_value_or_default(item.get("iteration"), 0)),
        attempt=int(_value_or_default(item.get("attempt"), 1)),
        suite_id=str(_value_or_default(item.get("suite_id"), "")),
        suite_name=str(_value_or_default(item.get("suite_name"), "")),
        suite_timestamp=str(_value_or_default(
            item.get("suite_timestamp"), "")),
        suite_hostname=str(_value_or_default(
            item.get("suite_hostname"), "")))


def _parsed_run_from_json(data: dict):
    from .results import ParsedRun
    run = ParsedRun(
        producer_tests=int(_value_or_default(
            data.get("producer_tests"), 0)),
        producer_failures=int(_value_or_default(
            data.get("producer_failures"), 0)),
        producer_errors=int(_value_or_default(
            data.get("producer_errors"), 0)),
        producer_skipped=int(_value_or_default(
            data.get("producer_skipped"), 0)),
        partial=bool(data.get("partial")),
        discrepant=bool(data.get("discrepant")),
        suites=list(_value_or_default(data.get("suites"), [])))
    for item in _value_or_default(data.get("cases"), []):
        run.cases.append(_parsed_case_from_json(item))
    return run


def _raise_parse_worker_error(payload: dict) -> None:
    from .results import JunitParseError
    message = str(payload.get("error") or "isolated parser failed")
    if payload.get("error_type") == "JunitParseError":
        raise JunitParseError(message)
    raise JunitParseError(
        f"isolated parser failed ({payload.get('error_type') or 'error'}): "
        f"{message}")


def _stop_parse_process(proc) -> None:
    import subprocess
    if proc.poll() is not None:
        return
    proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _renew_parse_lease(ex: Execution, live_states) -> None:
    touched = Execution.query.filter(
        Execution.id == ex.id,
        Execution.state.in_(live_states)).update(
        {"lease_expires_at": utcnow() + timedelta(seconds=LEASE_SECONDS),
         "heartbeat_at": utcnow()}, synchronize_session=False)
    db.session.commit()
    if not touched:
        raise ParseRenewalExpired(
            "execution left live collection state mid-parse — "
            "renewal stopped (cancel/ownership safety)")


def _wait_for_parse_process(proc, ex: Execution, deadline: float,
                            interval: float, live_states) -> None:
    import subprocess
    import time as _time
    while True:
        try:
            proc.wait(timeout=interval)
            return
        except subprocess.TimeoutExpired:
            pass
        if _time.monotonic() > deadline:
            raise ParseRenewalExpired(
                f"parse exceeded the bounded renewal window "
                f"({PARSE_RENEWAL_CAP_SECONDS}s) — lease renewal stopped "
                f"so dead-owner recovery can proceed")
        _renew_parse_lease(ex, live_states)


def _read_parse_worker_result(path: Path, output: Path):
    from .results import JunitParseError
    if not output.exists():
        raise JunitParseError(
            f"{path.name}: isolated parser exited without a result")
    try:
        payload = json.loads(output.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise JunitParseError(
            f"{path.name}: isolated parser result is unreadable") from exc
    if not payload.get("ok"):
        _raise_parse_worker_error(payload)
    return _parsed_run_from_json(payload.get("doc") or {})


def _junit_parse_worker_command(path: Path, output: Path) -> list[str]:
    """Command for the isolated parser in both source and frozen builds.

    In the frozen onedir, ``sys.executable`` is the ``toctl`` binary rather
    than a Python interpreter, so ``python -m`` is not available; the CLI
    exposes the same worker as an internal subcommand there.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "junit-parse",
                str(path), str(output), str(os.getpid())]
    return [sys.executable, "-m", "testorchestrator.junit_parse_worker",
            str(path), str(output), str(os.getpid())]


def _parse_junit_with_renewal(ex: Execution, path):
    """parse_junit with lease renewal for large documents. Small files
    parse inline; files over PARSE_RENEWAL_THRESHOLD_BYTES parse in an
    isolated memory-limited process while the collector renews the lease
    every fraction of the lease interval, conditioned on the row still
    being in a live collection state (cancellation/ownership check)."""
    import subprocess
    import sys
    import tempfile
    import time as _time
    from .results import JunitParseError
    from .results import parse_junit as _pj
    size = path.stat().st_size
    if size <= PARSE_RENEWAL_THRESHOLD_BYTES:
        return _pj(path)
    deadline = _time.monotonic() + PARSE_RENEWAL_CAP_SECONDS
    interval = max(LEASE_SECONDS / 3.0, 1.0)
    live_states = (ExecutionState.COLLECTING, ExecutionState.NORMALIZING)
    with tempfile.TemporaryDirectory(prefix="to-junit-parse-") as tempdir:
        output = Path(tempdir) / "parsed.json"
        proc = subprocess.Popen(
            _junit_parse_worker_command(path, output),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        try:
            _wait_for_parse_process(
                proc, ex, deadline, interval, live_states)
        finally:
            _stop_parse_process(proc)
        if proc.returncode != 0:
            raise JunitParseError(
                f"{path.name}: isolated parser exited without a result")
        return _read_parse_worker_result(path, output)


def _touch_collection_lease(ex: Execution) -> None:
    """A LIVE collector keeps its lease fresh — reconcile_stale must
    never redrive an execution whose collector is merely slow (large
    artifact transfer, big report trees). Lease expiry remains the
    death signal: only a collector that stops renewing loses the row,
    so another worker's existence never protects a dead claim, and a
    live one never loses it to a timeout."""
    Execution.query.filter(Execution.id == ex.id).update(
        {"lease_expires_at": utcnow() + timedelta(seconds=LEASE_SECONDS),
         "heartbeat_at": utcnow()}, synchronize_session=False)
    db.session.commit()


def _mirror_runner_logs(report_dir: Path, log_dir: Path) -> None:
    logs_in = report_dir / "logs"
    try:
        for log_path in sorted(log_dir.glob("kre-*.log")):
            logs_in.mkdir(parents=True, exist_ok=True)
            (logs_in / log_path.name).write_bytes(log_path.read_bytes())
    except OSError:
        pass  # log mirroring is best-effort; producers keep log_dir


def _ingest_native_collection(ex: Execution, report_dir: Path,
                              results_code) -> None:
    # Native-collection runs return collect.json instead of junit —
    # reconcile it into the framework project's inventory.
    if not (ex.snapshot().get("run_config") or {}).get("native_collect"):
        return
    cj = report_dir / "collect.json"
    if not cj.exists():
        # SSH evidence preserves the remote report path below
        # proj/src/<framework>/Reports; Buildbot workers upload the
        # report directory contents at the artifact root. Both layouts
        # are valid transport representations of the same report.
        nested = sorted(report_dir.glob(
            "proj/src/**/Reports/collect.json"))
        if nested:
            cj = nested[0]
    if not cj.exists():
        ex.error_text = (
            "native collection produced no collect.json")[:512]
        return
    from .gitsync import apply_native_inventory
    out = apply_native_inventory(ex, cj, outcome_rc=results_code)
    if out.get("error"):
        ex.error_text = (
            "collection ingest failed: " + out["error"])[:512]
    elif out.get("untrusted"):
        ex.error_text = (
            "collection result not trustworthy — inventory preserved, "
            "re-run collection")[:512]


def _insert_collected_artifact(ex: Execution, item) -> bool:
    """Insert one artifact row; return True when an existing row has
    conflicting content."""
    # Conflict-tolerant insertion: the collection claim serializes
    # ownership, but a crash/replay window or a duplicated worker
    # can still reach insertion twice for the same logical artifact.
    # The (execution_id, rel_path) uniqueness is enforced at the DB
    # level — an exact re-insert is skipped, never doubled; distinct
    # files (distinct rel_path) are never affected.
    try:
        with db.session.begin_nested():
            db.session.add(Artifact(
                execution_id=ex.id,
                kind=item["kind"], rel_path=item["rel_path"],
                sha256=item["sha256"], size=item["size"],
                mime=item["mime"],
                mapped=item["kind"] == "junit",
            ))
            db.session.flush()
    except IntegrityError:
        # Replay of the SAME pass is benign — same content. If the
        # stored row differs meaningfully, this is NOT a duplicate:
        # the file changed between passes (or identities collided)
        # and skipping it silently would discard evidence.
        existing = Artifact.query.filter_by(
            execution_id=ex.id, rel_path=item["rel_path"]).first()
        return existing is None or (
            existing.kind, existing.sha256, existing.size) != (
            item["kind"], item["sha256"], item["size"])
    return False


def _collect_manifest_item(ex: Execution, item, policy):
    """Collect one manifest entry. Returns ``(excluded, conflicted)``."""
    if item["rel_path"].startswith("logs/"):
        item["kind"] = "log"
    from .capture import policy_allows
    allowed, cat = policy_allows(policy, item["rel_path"], item["kind"])
    if not allowed:
        return {
            "rel_path": item["rel_path"], "category": cat,
            "sha256": item["sha256"], "size": item["size"],
        }, False
    return None, _insert_collected_artifact(ex, item)


def _collect_manifest_items(ex: Execution, manifest, policy):
    excluded = []
    artifact_conflicts = []
    import time as _time
    last_touch = _time.monotonic()
    for item in manifest:
        if item["rel_path"] == MANIFEST_JSON:
            continue  # sealed index — rewritten+registered separately
        if _time.monotonic() - last_touch > 15:
            _touch_collection_lease(ex)
            last_touch = _time.monotonic()
        excluded_item, conflicted = _collect_manifest_item(ex, item, policy)
        if excluded_item is not None:
            excluded.append(excluded_item)
        elif conflicted:
            artifact_conflicts.append(item["rel_path"])
    return excluded, artifact_conflicts


def _record_artifact_conflicts(ex: Execution, artifact_conflicts) -> None:
    if not artifact_conflicts:
        return
    ex.error_text = ((ex.error_text + "\n") if ex.error_text else "") + (
        "artifact content conflict on re-collection — stored "
        "originals kept for: " + ", ".join(artifact_conflicts[:5]))
    record_audit(
        "system", "artifacts.content_conflict",
        f"{ex.id}: {len(artifact_conflicts)} artifact row(s) already "
        "existed with DIFFERENT content — stored originals kept, "
        "conflicting re-collection discarded: "
        + ", ".join(artifact_conflicts[:5]))


def _store_durable_artifacts(ex: Execution, report_dir: Path) -> None:
    # Durable storage (M9): stage → store → verify; staging is kept
    # — workspace cleanup may only drop confirmed `stored` copies.
    try:
        from .storage import store_execution_artifacts
        out = store_execution_artifacts(ex, report_dir, commit=False)
        if out["failed"]:
            record_audit("system", "artifacts.store_failed",
                         f"{ex.id}: {out['failed']} artifact(s) "
                         "failed durable storage — staging kept, "
                         "retry via artifact re-transfer")
        else:
            db.session.commit()
    except Exception as exc:                        # noqa: BLE001
        try:
            record_audit("system", "artifacts.store_failed",
                         f"{ex.id}: storage layer error {exc}")
        except Exception:
            pass  # storage must never break the execution pipeline


def _refresh_local_report_status(ex: Execution) -> None:
    # Local-report status is tracked separately from state/outcome.
    try:
        from . import reporting
        reporting.refresh_report_status(ex)
    except Exception as exc:
        try:
            reporting.refresh_failed(ex, exc)
        except Exception:
            pass  # reporting must never break the execution pipeline


def _collect(ex: Execution, report_dir: Path, log_dir: Path,
           results_code=None) -> None:
    """Evidence collection: JUnit discovery + manifest with checksums;
    every file is registered, unmapped files stay at run level (§9).
    Runner logs are mirrored INTO the evidence root so every rel_path
    resolves under report_dir — a logs/ entry is never registered for
    a file the download path cannot reach."""
    _mirror_runner_logs(report_dir, log_dir)
    _ingest_native_collection(ex, report_dir, results_code)
    junit_files = set(kre_adapter.discover_reports(report_dir))
    manifest = results_mod.build_evidence_manifest(report_dir, junit_files)
    # Capture policy (§storage-5): the immutable run_config snapshot
    # controls which categories are COLLECTED. Excluded files are
    # still generated on the worker — toggles never imply
    # generation-time suppression — and are recorded in the sealed
    # manifest so the evidence index stays honest about what the run
    # produced vs. what was transferred.
    from .capture import normalize_policy
    policy = normalize_policy(
        (ex.snapshot().get("run_config") or {}).get("capture_policy"))
    excluded, artifact_conflicts = _collect_manifest_items(
        ex, manifest, policy)
    _record_artifact_conflicts(ex, artifact_conflicts)
    if excluded:
        record_audit("system", "artifacts.capture_excluded",
                     f"{ex.id}: {len(excluded)} generated file(s) "
                     "excluded by capture policy")
    else:
        db.session.commit()
    _write_evidence_manifest(ex, report_dir, excluded)
    _store_durable_artifacts(ex, report_dir)
    _refresh_local_report_status(ex)

def _write_evidence_manifest(ex: Execution, report_dir: Path,
                             excluded: list = None) -> None:
    """Sealed evidence index: manifest.json lands INSIDE the report
    dir listing every registered artifact (path/kind/sha256/size) plus
    execution identity + deployed source state — then it is registered
    as an artifact itself, so the standard checksum contract covers
    the manifest too. Tampering with any artifact OR the manifest
    breaks a recorded hash; deletion removes both honestly."""
    try:
        rows = [a for a in Artifact.query.filter_by(
            execution_id=ex.id).all() if a.kind != "manifest"]
        from .deploy_info import deployed_revision
        snap = ex.snapshot()
        doc = {
            "schema": "to-evidence-manifest/1",
            "execution_id": ex.id,
            "generated_at": utcnow().isoformat(),
            "deployed_rev": deployed_revision(),
            "dispatch_id": ex.dispatch_id,
            "bb_slot": ex.bb_slot,
            "attempts": snap.get("bb_attempts", []),
            "artifacts": [{
                "rel_path": a.rel_path, "kind": a.kind,
                "sha256": a.sha256, "size": a.size, "mime": a.mime,
                "mapped": a.mapped,
            } for a in sorted(rows, key=lambda r: r.rel_path)],
            # Files the worker generated but the capture policy
            # excluded — recorded (not collected) so generation is
            # never silently conflated with collection.
            "excluded": sorted(excluded or [],
                               key=lambda e: e["rel_path"]),
        }
        path = report_dir / MANIFEST_JSON
        path.write_text(json.dumps(doc, indent=2, sort_keys=True),
                        encoding="utf-8")
        Artifact.query.filter_by(execution_id=ex.id,
                                 kind="manifest").delete()
        db.session.add(Artifact(
            execution_id=ex.id, kind="manifest",
            rel_path=MANIFEST_JSON,
            sha256=results_mod.sha256_file(path),
            size=path.stat().st_size, mime=APPLICATION_JSON,
            mapped=False))
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "evidence manifest write failed for %s", ex.id)


def _same_report_source(a: str, b: str) -> bool:
    """True when two collected rel_paths resolve to the same source
    file reached through different collection layouts — one path's
    trailing components equal the other's whole path (Reports/junit.xml
    inside proj/src/Reports/junit.xml). Sibling unit/shard directories
    never match, so identical reports from distinct execution units
    stay distinct."""
    pa = a.replace("\\", "/").split("/")
    pb = b.replace("\\", "/").split("/")
    if len(pa) == len(pb):
        return pa == pb
    longer, shorter = (pa, pb) if len(pa) > len(pb) else (pb, pa)
    return longer[-len(shorter):] == shorter


KRE_PREMATURE_SUITE_TERMINATION = (
    b"The test suite execution ended unexpectedly.")


def _katalon_engine_termination_logs(ex: Execution) -> list:
    """Collected runner logs where Katalon itself reports premature suite
    termination. The scan is byte-oriented and bounded per read; the exact
    engine sentence is treated as an execution-completeness signal, never
    as a test assertion. It does not reject legitimate filtering or skips."""
    if (ex.framework or "") != "katalon" or not ex.report_dir:
        return []
    marker = KRE_PREMATURE_SUITE_TERMINATION
    hits = []
    logs = Artifact.query.filter_by(
        execution_id=ex.id, kind="log").order_by(Artifact.rel_path).all()
    for artifact in logs:
        path = Path(ex.report_dir) / artifact.rel_path
        try:
            with path.open("rb") as fh:
                overlap = b""
                while chunk := fh.read(1024 * 1024):
                    data = overlap + chunk
                    if marker in data:
                        hits.append(artifact.rel_path)
                        break
                    overlap = data[-len(marker):]
        except OSError:
            continue
    return hits


def _report_digest(path: Path, enforce_cap: bool):
    if enforce_cap and path.stat().st_size > JUNIT_PARSE_CAP_BYTES:
        return None, ("result file exceeds the supported 256 MiB parse "
                      "bound — split the report or reduce captured output")
    try:
        return results_mod.sha256_file(path), None
    except OSError:
        return None, None


def _duplicate_report(seen_hash, digest: str, rel_path: str) -> bool:
    prior = seen_hash.get(digest)
    if prior is not None and _same_report_source(prior, rel_path):
        return True
    seen_hash.setdefault(digest, rel_path)
    return False


def _parse_report_artifact(ex: Execution, artifact, seen_hash, parser,
                           unparsable, enforce_cap: bool,
                           skip_not_junit: bool):
    path = Path(ex.report_dir) / artifact.rel_path
    try:
        digest, error = _report_digest(path, enforce_cap)
    except OSError:
        return None
    if error:
        unparsable.append((artifact.rel_path, error))
        return None
    if digest is None:
        return None
    if _duplicate_report(seen_hash, digest, artifact.rel_path):
        return None
    try:
        return parser(path)
    except Exception as exc:
        # "not JUnit XML" means a well-formed non-junit document was
        # collected as evidence (e.g. Robot's native output.xml) —
        # it was never a result report and is skipped quietly.
        # Anything else (malformed syntax, broken structure) is
        # corrupted result evidence: surfaced, never silent.
        if not (skip_not_junit and "not JUnit XML" in str(exc)):
            unparsable.append((artifact.rel_path,
                               " ".join(str(exc).split())[:200]))
        return None


def _append_parsed_cases(cases, parsed, source_rel: str) -> None:
    # Occurrence numbering is PER REPORT FILE, never global: a
    # case's identity depends only on its source report's content —
    # discovery order, interrupted passes and partial commits of
    # OTHER reports cannot shift it. source_rel is recorded so the
    # same case in two different reports is distinct even when the
    # per-file counters coincide.
    per_file = {}
    for case in parsed.cases:
        key = (case.classname, case.name)
        per_file[key] = per_file.get(key, 0) + 1
        cases.append((case, per_file[key], parsed, source_rel))


def _suite_evidence_key(case):
    """Stable producer identity for one suite execution, or None when
    the report does not carry enough evidence to dedup safely."""
    suite = case.suite_id or case.suite_name
    if not suite or not case.suite_timestamp:
        return None
    return (suite, case.suite_timestamp, case.suite_hostname)


def _dedup_replayed_suite_cases(cases):
    """Remove aggregate/detail duplicates of the same suite execution.

    Katalon suite collections write both a collection-level JUnit file
    and member-suite JUnit files. Those are distinct artifacts, but the
    testcase rows inside them can describe the *same* suite execution
    (same suite id/name, timestamp and host). Counting both inflates
    collection results. Timestamp-less shard/unit reports have no such
    identity and stay distinct; divergent rows also stay distinct so a
    failure is never hidden by dedup.
    """
    out = []
    per_report_occurrence = {}
    seen = {}
    for case, occurrence, parsed, source_rel in cases:
        suite_key = _suite_evidence_key(case)
        if suite_key is None:
            out.append((case, occurrence, parsed, source_rel))
            continue
        occurrence_key = (source_rel, suite_key, case.classname,
                          case.name, case.iteration)
        logical_occurrence = per_report_occurrence.get(occurrence_key, 0) + 1
        per_report_occurrence[occurrence_key] = logical_occurrence
        evidence_key = (suite_key, case.classname, case.name,
                        case.iteration, logical_occurrence)
        content = (case.status, case.duration_s, case.message)
        if evidence_key in seen and seen[evidence_key] == content:
            continue
        seen.setdefault(evidence_key, content)
        out.append((case, occurrence, parsed, source_rel))
    return out


def _parse_artifact_set(ex: Execution, artifacts, seen_hash, parser,
                        cases, unparsable, parsed_docs,
                        enforce_cap: bool, skip_not_junit: bool) -> None:
    for artifact in artifacts:
        parsed = _parse_report_artifact(
            ex, artifact, seen_hash, parser, unparsable,
            enforce_cap, skip_not_junit)
        if parsed is not None:
            parsed_docs.append(parsed)
            _append_parsed_cases(cases, parsed, artifact.rel_path)


def _source_item_framework(ex: Execution) -> str:
    if not ex.source_item_id:
        return ""
    item = db.session.get(DiscoveredItem, ex.source_item_id)
    return (item.framework or "") if item else ""


def _jest_result_artifacts(ex: Execution):
    if _source_item_framework(ex) != "jest":
        return []
    return [artifact for artifact in Artifact.query.filter_by(
            execution_id=ex.id).all()
            if Path(artifact.rel_path).name == "jest.json"]


def _insert_test_result(ex: Execution, case, occurrence: int,
                        parsed, source_rel: str):
    """Insert one canonical result row; return a conflict key when the
    existing row carries different content."""
    # Same conflict tolerance as artifact insertion. The identity
    # key (execution_id, classname, case_name, iteration, attempt)
    # is unique by construction within one pass — `attempt` is the
    # per-pass occurrence counter that keeps identical test names
    # from DIFFERENT reports distinct — so only an exact re-insert
    # from a replayed/duplicated pass can ever conflict.
    try:
        with db.session.begin_nested():
            db.session.add(TestResult(
                execution_id=ex.id,
                case_ref=case.classname or case.name,
                case_name=case.name,
                classname=case.classname,
                iteration=case.iteration,
                attempt=occurrence,
                source_rel=source_rel,
                status=case.status,
                duration_s=case.duration_s,
                message=case.message[:4000],
                unresolved=parsed.discrepant,
            ))
            db.session.flush()
    except IntegrityError:
        # Same content-comparison rule as artifacts: an exact
        # replay is benign; DIFFERENT content under the same
        # identity means the report changed between passes and the
        # skip discarded real divergence — surfaced, never silent.
        existing_r = TestResult.query.filter_by(
            execution_id=ex.id, source_rel=source_rel,
            classname=case.classname, case_name=case.name,
            iteration=case.iteration, attempt=occurrence).first()
        if existing_r is None or (
                existing_r.status, existing_r.duration_s,
                existing_r.message) != (
                case.status, case.duration_s, case.message[:4000]):
            return (f"{source_rel}:{case.classname}.{case.name}"
                    f"#{occurrence}")
    return None


def _insert_case_results(ex: Execution, cases):
    result_conflicts = []
    import time as _time
    last_touch_n = _time.monotonic()
    for case, occurrence, parsed, source_rel in cases:
        # A long normalize must not look dead: without renewal here a
        # report large enough to outlast the lease would be redriven
        # mid-pass by reconcile_stale even though the collector is alive.
        if _time.monotonic() - last_touch_n > 15:
            _touch_collection_lease(ex)
            last_touch_n = _time.monotonic()
        conflict = _insert_test_result(ex, case, occurrence, parsed,
                                       source_rel)
        if conflict:
            result_conflicts.append(conflict)
    return result_conflicts


def _record_result_conflicts(ex: Execution, result_conflicts) -> bool:
    if not result_conflicts:
        return False
    ex.error_text = ((ex.error_text + "\n") if ex.error_text else "") + (
        "result content conflict on re-collection — stored "
        "originals kept for: " + ", ".join(result_conflicts[:5]))
    record_audit(
        "system", "results.content_conflict",
        f"{ex.id}: {len(result_conflicts)} result row(s) conflicted "
        "with different content — stored originals kept: "
        + ", ".join(result_conflicts[:5]))
    return True


def _base_normalized_outcome(ex: Execution, cases, completed: bool):
    if (ex.snapshot().get("run_config") or {}).get("native_collect"):
        # A collection op carries no test results — junit aggregation
        # over zero cases would always read INCOMPLETE, even when the
        # collection itself succeeded. The outcome reflects the
        # operation: ingestion success = PASSED, ingest failure or a
        # missing collect.json (error_message set above) = INCOMPLETE.
        return Outcome.INCOMPLETE if ex.error_text else Outcome.PASSED
    return Outcome(
        aggregate_outcome([c[0] for c in cases], completed=completed))


def _apply_engine_termination(ex: Execution) -> None:
    termination_logs = _katalon_engine_termination_logs(ex)
    if not termination_logs:
        return
    note = ("Katalon engine reported premature suite termination in "
            + ", ".join(termination_logs[:3])
            + " — collected results do not establish a complete pass")
    ex.error_text = ((ex.error_text + "\n") if ex.error_text else "") + note
    if ex.outcome == Outcome.PASSED:
        # A passing prefix of a suite is only a partial report when the
        # engine says the suite ended unexpectedly. Never convert it to
        # a green execution merely because KRE exited zero.
        ex.outcome = Outcome.INCOMPLETE
    record_audit(
        "system", "execution.engine_termination",
        f"{ex.id}: premature suite termination evidence in "
        + ", ".join(termination_logs[:5]))


def _apply_unparsable_reports(ex: Execution, unparsable) -> None:
    if not unparsable:
        return
    detail = "; ".join(f"{rel}: {err}" for rel, err in unparsable[:5])
    note = (f"{len(unparsable)} report artifact(s) unparsable — "
            "their results are missing: " + detail)
    ex.error_text = ((ex.error_text + "\n") if ex.error_text else "") + note
    if ex.outcome == Outcome.PASSED:
        # Missing evidence cannot prove a pass: the dropped report may
        # have carried failures. Incomplete, never a silent green.
        ex.outcome = Outcome.INCOMPLETE
    record_audit(
        "system", "execution.unparsable_report",
        f"{ex.id}: {len(unparsable)} report artifact(s) could not be "
        f"parsed — {detail}")


def _audit_interrupted_partial(ex: Execution, cases) -> None:
    if (ex.outcome == Outcome.INCOMPLETE
            and ex.exit_status not in (None, 0) and cases):
        record_audit(
            "system", "execution.interrupted_partial",
            f"{ex.id}: exit={ex.exit_status} — {len(cases)} collected "
            "case(s) from interrupted run; no-failure evidence cannot "
            "assert a pass")


def _fingerprint_inputs(parsed_docs):
    suite_keys, timestamps, totals = [], [], 0
    for parsed in parsed_docs:
        for suite in parsed.suites:
            suite_keys.append((suite["id"] or suite["name"],
                               suite["timestamp"]))
            if suite["timestamp"]:
                timestamps.append(suite["timestamp"])
        totals += parsed.producer_tests
    return suite_keys, timestamps, totals


def _stamp_content_fingerprint(ex: Execution, cases, parsed_docs) -> None:
    # Stamp dedup fingerprints so repository imports match this
    # live run — same canonicalisation the importer applies.
    try:
        from . import importer as _imp
        _uuid_f = Path(ex.report_dir or "") / "execution.uuid"
        if _uuid_f.is_file() and not ex.run_uuid:
            ex.run_uuid = _uuid_f.read_text().strip()[:64]
        if not ex.content_hash and cases:
            suite_keys, timestamps, totals = _fingerprint_inputs(parsed_docs)
            ex.content_hash = _imp.content_fingerprint(
                suite_keys, timestamps, [c[0] for c in cases], totals)
            if ex.suite_keys_json is None:
                ex.suite_keys_json = json.dumps(
                    sorted({tuple(k) for k in suite_keys}))
    except Exception:
        pass                        # fingerprinting never breaks normalize


def _normalize(ex: Execution) -> None:
    """Canonical result rows from actual JUnit output. Discrepant producer
    totals and unmapped cases are surfaced, not guessed away (§8)."""
    # Deterministic iteration order: occurrence identity must not depend
    # on database row ordering, or replay/partial-commit windows assign
    # the same case a different identity in different passes.
    junit_artifacts = Artifact.query.filter_by(
        execution_id=ex.id, kind="junit").order_by(
        Artifact.rel_path).all()
    cases = []
    unparsable = []  # (rel_path, error) — malformed evidence is surfaced,
                     # never silently dropped (a dropped report can hide
                     # failures and manufacture a false pass)
    seen_hash = {}  # digest -> first rel_path. Identical bytes only
                    # dedup when the paths resolve to the same source
                    # file collected via two layouts (SSH Reports/ +
                    # proj/src/Reports/) — identical reports from
                    # distinct units stay distinct.
    parsed_docs = []  # each artifact parsed once — reused for dedup
    # Supported input bound: one junit document is hashed+parsed as a
    # single in-memory blocking operation with no intra-operation lease
    # renewal — an unbounded document could outlast the collection lease
    # and defeat dead-owner recovery (or exhaust memory in the whole-file
    # hash read). The supported bound is explicit: larger result files
    # are rejected as UNSUPPORTED INPUT — surfaced in the unparsable/
    # error machinery, never silent — rather than blocking normalize.
    # 256 MiB is orders above any realistic junit report (large suites
    # produce tens of MB; even 1M-case reports stay well under it).
    _parse_artifact_set(
        ex, junit_artifacts, seen_hash,
        lambda path: _parse_junit_with_renewal(ex, path),
        cases, unparsable, parsed_docs,
        enforce_cap=True, skip_not_junit=True)
    # Jest's structured contract is Reports/jest.json, not junit XML —
    # without this its runs ingest zero result rows and a clean pass
    # still verdicts "incomplete".
    _parse_artifact_set(
        ex, _jest_result_artifacts(ex), seen_hash, results_mod.parse_jest,
        cases, unparsable, parsed_docs,
        enforce_cap=False, skip_not_junit=False)
    # ISS-014: an interrupted run (killed step, nonzero exit) may assert
    # observed failures but never a pass — all-pass evidence that
    # survived a kill cannot prove the untested remainder passed.
    completed = (ex.exit_status == 0) or any(
        c.status in ("failed", "error") for c, _, _, _ in cases)
    cases = _dedup_replayed_suite_cases(cases)
    result_conflicts = _insert_case_results(ex, cases)
    conflicted_results = _record_result_conflicts(ex, result_conflicts)
    ex.outcome = _base_normalized_outcome(ex, cases, completed)
    _apply_engine_termination(ex)
    if conflicted_results and ex.outcome == Outcome.PASSED:
        # Conflicting re-collection means the stored evidence may not
        # represent the latest pass content — a clean green would be
        # misleading. Incomplete, never a cosmetic pass.
        ex.outcome = Outcome.INCOMPLETE
    _apply_unparsable_reports(ex, unparsable)
    _audit_interrupted_partial(ex, cases)
    _stamp_content_fingerprint(ex, cases, parsed_docs)
    db.session.commit()

def _sync_git(ex: Execution) -> None:
    """Git export outbox (§11). Sync state is independent of outcome."""
    from . import gitsync
    try:
        gitsync.export_execution(ex)
        ex.git_state = SyncState.DONE
    except gitsync.NotConfigured:
        ex.git_state = SyncState.NOT_CONFIGURED
    except Exception as exc:
        ex.git_state = SyncState.FAILED
        ex.error_text = (ex.error_text + f" | git: {exc}")[:2000]
    db.session.commit()


# ---------- outbox processing ----------

OUTBOX_PROCESSING_LEASE_S = 600
OUTBOX_DONE_RETENTION = timedelta(hours=24)
OUTBOX_FAILED_RETENTION = timedelta(days=7)
OUTBOX_PRUNE_BATCH = 500
OUTBOX_HISTORY_PRUNE_INTERVAL_S = 300.0
_last_outbox_history_prune_monotonic = None


def prune_outbox_history(now=None, limit: int = OUTBOX_PRUNE_BATCH) -> int:
    """Delete aged terminal outbox rows while preserving retry evidence."""
    now = now or utcnow()
    removed = 0
    finished_at = db.func.coalesce(OutboxEvent.processed_at,
                                   OutboxEvent.created_at)
    for status, retention in (("done", OUTBOX_DONE_RETENTION),
                              ("failed", OUTBOX_FAILED_RETENTION)):
        ids = [row[0] for row in db.session.query(OutboxEvent.id).filter(
            OutboxEvent.status == status,
            finished_at <= datetime_bound(now - retention)).order_by(
            finished_at).limit(limit).all()]
        if ids:
            removed += OutboxEvent.query.filter(
                OutboxEvent.id.in_(ids)).delete(synchronize_session=False)
    if removed:
        db.session.commit()
    return removed


def finalize_event(event, status: str, claim_at=None,
                   error: str = "") -> bool:
    """Conditional terminal write — the fencing half of the claim
    lease. At-least-once delivery means a handler may legitimately run
    twice (handlers must be idempotent), but a STALE claimant — one
    whose lease expired and whose event was reclaimed and completed by
    another worker — must not overwrite the ledger. The write is
    conditional on the event still being in 'processing' with the same
    claim timestamp; zero rows means ownership was lost. Returns True
    when the write landed."""
    if claim_at is None:
        # no claim context (legacy caller) — unconditional write
        event.status = status
        if status == "done":
            event.processed_at = utcnow()
        if error:
            event.last_error = error[:1000]
        db.session.commit()
        return True
    from .dbcompat import datetime_bound as _db
    res = db.session.execute(
        db.text("update outbox_events set status = :st, "
                "processed_at = :pa, last_error = :le "
                "where id = :eid and status = 'processing' "
                "and available_at = :claim"),
        {"st": status,
         "pa": utcnow() if status == "done" else None,
         "le": (error or "")[:1000],
         "eid": event.id, "claim": claim_at})
    db.session.commit()
    if res.rowcount:
        db.session.expire(event)
        return True
    return False



def prune_outbox_history_periodically() -> int:
    """Throttle terminal-row pruning; the worker invokes outbox processing
    every couple of seconds and even an empty unindexed pruning scan must
    not become a constant database-taxing loop."""
    global _last_outbox_history_prune_monotonic
    now_monotonic = time.monotonic()
    if (_last_outbox_history_prune_monotonic is not None
            and now_monotonic - _last_outbox_history_prune_monotonic
            < OUTBOX_HISTORY_PRUNE_INTERVAL_S):
        return 0
    _last_outbox_history_prune_monotonic = now_monotonic
    return prune_outbox_history()


def process_outbox(limit: int = 10) -> int:
    """Claim and process pending durable events. Status transitions are
    committed before side effects; failures leave a retryable record with
    the error — an ambiguous timeout is reconciled, never blind-duplicated."""
    try:
        prune_outbox_history_periodically()
    except Exception:
        db.session.rollback()
    now = utcnow()
    # Crash recovery: a worker that dies between claiming an event
    # ('processing') and committing its outcome strands the event
    # forever — the pending filter never sees it again (observed live:
    # watchdog VM stop left a git-sync event in 'processing' for days).
    # Claims older than the processing lease are stale by definition —
    # no legitimate handler runs that long — so the claim is released
    # back to pending with its attempts preserved. Events inside the
    # lease are left strictly alone: a live worker may be processing
    # them right now, and double-processing is worse than waiting.
    lease = timedelta(seconds=OUTBOX_PROCESSING_LEASE_S)
    stale = OutboxEvent.query.filter(
        OutboxEvent.status == "processing",
        OutboxEvent.available_at <= datetime_bound(now - lease),
    ).order_by(OutboxEvent.available_at).limit(limit).all()
    for event in stale:
        event.status = "pending"
        event.last_error = (event.last_error or "") +             " [processing claim expired — released for retry]"
        db.session.commit()
    events = OutboxEvent.query.filter(
        OutboxEvent.status == "pending",
        OutboxEvent.available_at <= datetime_bound(now),
    ).order_by(OutboxEvent.created_at).limit(limit).all()
    processed = 0
    for event in events:
        event.status = "processing"
        event.attempts += 1
        event.available_at = now  # claim timestamp — the stale-claim
        # lease keys on this, never on created_at: an event that queued
        # for hours before being claimed must not look stale mid-run.
        db.session.commit()
        claim_at = event.available_at
        try:
            _handle_event(event)
            finalize_event(event, "done", claim_at=claim_at)
        except Exception as exc:
            finalize_event(
                event,
                "pending" if event.attempts < 5 else "failed",
                claim_at=claim_at,
                error=f"{type(exc).__name__}: {exc}")
            db.session.refresh(event)
            if event.status in ("pending", "failed"):
                event.available_at = utcnow() + timedelta(
                    seconds=min(300, 2 ** event.attempts))
                db.session.commit()
        processed += 1
    return processed


def _bb_brid(ex: Execution) -> str:
    return ex.dispatch_id.split(":", 1)[1] \
        if ex.dispatch_id.startswith("bb:") else ex.dispatch_id


class SubmissionDeferred(Exception):
    """Another claimant's submission is actively in flight — back off
    and let the redrive retry. NEVER a failure and never a duplicate:
    the execution stays QUEUED."""


class SubmissionUncertain(Exception):
    """A previous submission attempt crashed with its remote outcome
    unknowable and reconciliation found nothing — NOT proof that no
    submission occurred. The execution must not be blindly
    resubmitted: it is held QUEUED with an explicit uncertainty
    diagnostic, and every redrive re-reconciles (adopting the original
    buildrequest if it ever surfaces). Automatic resubmission on an
    empty reconcile is exactly the duplication this design exists to
    prevent."""


def _grant_db_path() -> str:
    """Controller-local submission ledger. Deliberately a SEPARATE
    sqlite file even when the main backend is PostgreSQL: contenders
    are same-host controller processes only, and ledger traffic must
    never block or be blocked by main-db writes. The file location is
    derived from the instance path the same way in every controller
    process (portal + flask worker) — verified stable across restarts
    and upgrades because instance state survives both by design.
    IMPORTANT: an inaccessible ledger must NEVER silently disable the
    protection — open failures propagate and prevent submission
    entirely (fail-safe direction)."""
    import os
    from flask import current_app
    return os.path.join(current_app.instance_path, "submit-grants.db")


def _open_grant_db():
    import sqlite3
    conn = sqlite3.connect(_grant_db_path(), timeout=10)
    # CREATE IF NOT EXISTS on every open — never cached: the ledger
    # file is per-instance and can rotate within one process lifetime
    # (fresh installs, instance migration); a stale cache would leave
    # the table missing and masquerade as a deferral. Idempotent and
    # one roundtrip — correctness over micro-optimization.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS submit_grant ("
        "execution_id TEXT PRIMARY KEY, "
        "state TEXT NOT NULL, "
        "brid TEXT NOT NULL DEFAULT '', "
        "created_at REAL NOT NULL, "
        "updated_at REAL NOT NULL)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_submit_grant_state_updated "
        "ON submit_grant(state, updated_at)")
    conn.execute(
        "DELETE FROM submit_grant WHERE state = 'submitted'"
        " AND updated_at < ?",
        (time.time() - SUBMITTED_GRANT_RETENTION_S,))
    conn.commit()
    return conn


# Generous bound over the adapter's 30s-per-operation submit timeout.
# A 'submitting' row younger than this belongs to a plausibly-live
# claimant — defer. Older: the holder is dead or pathologically
# stalled; recovery reconciles instead of deferring forever.
SUBMIT_ACTIVE_BOUND_S = 120
SUBMITTED_GRANT_RETENTION_S = 7 * 24 * 3600


def _grant_classify(conn, execution_id: str):
    row = conn.execute(
        "SELECT state, brid, updated_at FROM submit_grant"
        " WHERE execution_id = ?", (execution_id,)).fetchone()
    return row


def _submit_grant_begin(execution_id: str):
    """Committed-row state machine — correctness comes from the
    states, not from holding a lock across the network. NOTHING is
    ever held over the submission call: every ledger write is a short
    committed transaction, so unrelated executions never head-of-line
    block each other (the failed v1 design serialized all submissions
    behind sqlite's whole-database writer lock).

    Returns (outcome, conn_or_none, info):
      'owner'     — intent row inserted+committed; we are the sole
                    submitter. The INSERT race is atomic: exactly one
                    claimant can ever win it.
      'adopt'     — a submitted row exists; info carries the brid.
      'defer'     — a fresh 'submitting' row: another claimant is
                    plausibly live. Caller backs off.
      'stale'     — an aged 'submitting' row: the previous holder is
                    dead or pathological. Caller MUST reconcile the
                    remote before any decision — an empty reconcile is
                    uncertainty, never proof of non-delivery.
    """
    import sqlite3
    import time as _time
    conn = _open_grant_db()
    now = _time.time()
    try:
        conn.execute(
            "INSERT INTO submit_grant (execution_id, state,"
            " created_at, updated_at) VALUES (?, 'submitting', ?, ?)",
            (execution_id, now, now))
        conn.commit()
        return "owner", conn, None
    except sqlite3.IntegrityError:
        conn.rollback()
    row = _grant_classify(conn, execution_id)
    if row is None:  # pragma: no cover — insert raced a delete
        conn.close()
        raise SubmissionDeferred(
            f"grant row for {execution_id} vanished mid-classification")
    state, brid, updated_at = row
    if state == "submitted" and brid:
        conn.close()
        return "adopt", None, brid
    if state == "submitting":
        if now - float(updated_at or 0) < SUBMIT_ACTIVE_BOUND_S:
            conn.close()
            return "defer", None, None
        conn.close()
        return "stale", None, None
    conn.close()
    raise SubmissionDeferred(
        f"grant row for {execution_id} in unexpected state {state!r}")


def _grant_mark_submitted(conn, execution_id: str, brid: str) -> None:
    import time as _time
    conn.execute(
        "UPDATE submit_grant SET state = 'submitted', brid = ?,"
        " updated_at = ? WHERE execution_id = ?",
        (brid, _time.time(), execution_id))
    conn.commit()
    conn.close()


def _grant_abandon(conn, execution_id: str) -> None:
    """Provable non-delivery (connection never established, or a
    pre-submission gate failed before any network call): remove the
    intent row entirely — nothing was or could have been sent, so a
    later attempt starts clean. NEVER used for ambiguous failures:
    those keep the row as crash-equivalent evidence."""
    conn.execute("DELETE FROM submit_grant WHERE execution_id = ?"
                 " AND state = 'submitting'", (execution_id,))
    conn.commit()
    conn.close()


def _provably_undelivered(exc: BaseException) -> bool:
    """True only when the failure proves no request bytes reached the
    master: connection-establishment failures. Read timeouts and
    everything after a successful connect are ambiguous — a server may
    have received and processed the force call."""
    try:
        import requests as _req
    except Exception:  # pragma: no cover
        return False
    if isinstance(exc, _req.exceptions.ConnectTimeout):
        return True
    if isinstance(exc, _req.exceptions.ConnectionError):
        text = str(exc).lower()
        return ("failed to establish a new connection" in text
                or "connection refused" in text
                or "name or service not known" in text
                or "no route to host" in text)
    return False


def _submit_buildbot(ex: Execution, runner: Runner,
                     runtime: RuntimeConnection) -> None:
    """Submission-ledger wrapper — closes the overlapping-claimant
    race without serializing unrelated executions. The intent row is
    committed BEFORE any network call: its absence proves no attempt
    was ever made; its presence means the remote outcome is unknown
    until reconciled. No lock is held across the network — correctness
    comes from the state machine:
      owner   — sole submitter (atomic INSERT race).
      adopt   — committed success; never resubmit.
      defer   — plausibly-live claimant in flight; back off.
      stale   — crashed/pathological holder: reconcile the master.
                found → adopt + heal the row. not found → uncertainty
                is EXPLICIT (SubmissionUncertain) — never treated as
                proof of non-delivery, never blind-resubmitted."""
    if ex.dispatch_id:
        # Submission already recorded for this execution — the
        # question is permanently settled; never re-enter the
        # submission body (its force calls are unconditional once
        # reached).
        return
    outcome, conn, info = _submit_grant_begin(ex.id)
    if outcome == "adopt":
        ex.dispatch_id = "bb:" + info
        record_audit("system", EXECUTION_BUILDBOT_ADOPTED,
                     f"{ex.id}: brid {ex.dispatch_id} (grant ledger)")
        return
    if outcome == "defer":
        raise SubmissionDeferred(
            f"submission for {ex.id} actively in flight under another"
            " claimant — deferring rather than duplicating")
    if outcome == "stale":
        adapter = BuildbotAdapter.from_settings()
        live = [br for br in adapter.find_buildrequests(ex.id)
                if not br.get("complete")]
        if live:
            brid = str(live[0]["buildrequestid"])
            ex.dispatch_id = "bb:" + brid
            conn2 = _open_grant_db()
            conn2.execute(
                "UPDATE submit_grant SET state = 'submitted',"
                " brid = ?, updated_at = ? WHERE execution_id = ?",
                (brid, __import__("time").time(), ex.id))
            conn2.commit()
            conn2.close()
            record_audit("system", EXECUTION_BUILDBOT_ADOPTED,
                         f"{ex.id}: brid {ex.dispatch_id} "
                         "(stale-grant reconcile)")
            return
        raise SubmissionUncertain(
            f"a previous submission attempt for {ex.id} crashed with"
            " the remote outcome unknowable and reconciliation found"
            " no buildrequest — NOT proof of non-delivery; held"
           " against blind resubmission")
    # owner: sole submitter. Run the inner body; settle the row by
    # outcome.
    try:
        _submit_buildbot_inner(ex, runner, runtime)
    except Exception as exc:
        if _provably_undelivered(exc):
            _grant_abandon(conn, ex.id)
        else:
            # ambiguous failure — the force call may have landed.
            # Keep the row as crash-equivalent evidence; recovery is
            # the stale-reconcile path, never blind resubmission.
            conn.close()
        raise
    brid = ""
    if ex.dispatch_id and ex.dispatch_id.startswith("bb:"):
        brid = ex.dispatch_id.split(":", 1)[1]
    if brid:
        _grant_mark_submitted(conn, ex.id, brid)
    else:
        # inner finished without submitting (pre-submission gates) —
        # provably nothing was sent.
        _grant_abandon(conn, ex.id)


def _fp_project_root(rc: dict, st: dict) -> str:
    """Discovery scopes item paths to binding.subdirectory +
    fp.project_root (see discovery.resolve_base) — the execution
    working directory must be rebased the same way or the runner
    cannot find the selected files ('no result data' from a bare
    file-not-found exit). Returns the project-root fragment without
    slashes, '' when the project lives at the checkout root."""
    from .execution import FrameworkProject as _FP
    from .execution import DiscoveredItem as _DI
    fp = None
    if rc.get("fp_id"):
        fp = db.session.get(_FP, rc["fp_id"])
    elif st.get("item_id"):
        _it = db.session.get(_DI, st["item_id"])
        if _it is not None and getattr(
                _it, "framework_project_id", ""):
            fp = db.session.get(_FP, _it.framework_project_id)
    if fp is None:
        return ""
    return canonical_repo_path(fp.project_root or "").strip("/")


def _submit_buildbot_spec(ctx, spec, builder: str,
                          audit_detail: str = "") -> None:
    ex = ctx.ex
    brid = ctx.adapter.submit(
        builder, ex.id,
        {"exec_spec": BuildbotAdapter.encode_props(spec),
         "exec_timeout": str(ctx.timeout_s)})
    ex.dispatch_id = "bb:" + str(brid)
    ex.bb_slot = ctx.slot
    record_audit("system", EXECUTION_BUILDBOT_DISPATCHED,
                 f"{ex.id}: {builder}{audit_detail} brid {brid}")


def _node_parallel_workers(node_kind: str, rc) -> int:
    _pmode = rc.get("parallel_mode") or "default"
    if _pmode == "sequential":
        workers = 1
    elif _pmode == "parallel":
        workers = int(rc.get("parallel") or 0)
    else:
        workers = 0
    if node_kind == "cypress" and workers > 1:
        raise DispatchError(
            "parallel is not supported for cypress — use spec "
            "partitioning (unit run) instead")
    return workers


def _node_shard(unit, rc) -> str:
    if str(unit.get("shard") or ""):
        return str(unit.get("shard") or "")
    if rc.get("shard_index"):
        return f"{int(rc['shard_index'])}/{int(rc['shard_total'])}"
    return ""


def _node_project_test_root(rc, st) -> str:
    fp_root = ""
    from .execution import FrameworkProject as _FP
    from .execution import DiscoveredItem as _DI
    _fp = None
    if rc.get("fp_id"):
        _fp = db.session.get(_FP, rc["fp_id"])
    elif st.get("item_id"):
        _it = db.session.get(_DI, st["item_id"])
        if _it is not None and getattr(
                _it, "framework_project_id", ""):
            _fp = db.session.get(_FP, _it.framework_project_id)
    if _fp is not None:
        fp_root = canonical_repo_path(_fp.project_root or "").strip("/")
        if fp_root:
            return fp_root
        _roots = [canonical_repo_path(r).strip("/")
                  for r in (_fp.test_roots() or [])]
        fp_root = next((r for r in _roots if r and r != "."), "")
    return fp_root


def _rebase_node_path(fp_root: str, path: str) -> str:
    fp_root = canonical_repo_path(fp_root or "").strip("/")
    path = canonical_repo_path(path or "").strip()
    if fp_root and path == fp_root:
        return ""
    if fp_root and path.startswith(fp_root + "/"):
        return path[len(fp_root) + 1:]
    return path


def _node_exec_args(node_kind: str, browser_val: str, rc, specs,
                    shard: str, fp_root: str, node_wd: str,
                    workers: int):
    if rc.get("native_collect"):
        # node collectors are .js scripts — run under `node`,
        # not npx. The script is staged at the src root while the
        # exec cwd may be a framework subdirectory (monorepo), so
        # the reference is relative to the actual workdir.
        rc["collect_roots"] = [
            _rebase_node_path(fp_root, r) or "." for r in
            (rc.get("collect_roots") or ["."])]
        return [posixpath.relpath("build/src/.to_collect.js", node_wd)]
    return nodefw.build_args(
        node_kind, browser_val,
        spec=(",".join(_rebase_node_path(fp_root, s) for s in specs)
              if specs
              else _rebase_node_path(fp_root, str(rc.get("spec") or ""))),
        workers=workers,
        shard=shard,
        projects=rc.get("projects") or (),
        test_pattern=rc.get("test_pattern") or "",
        path_pattern=rc.get("jest_path_pattern") or "")


def _node_npm_paths(runtime: RuntimeConnection, win: bool,
                    native_collect: bool):
    # npm and node sit next to npx — an explicit executable_path
    # resolves the siblings, otherwise PATH does. Native collection
    # executes the .js collector under node directly, but dependency
    # preparation must still use the configured toolchain's npm.
    configured = runtime.executable_path or (
        "npx.cmd" if win else "npx")
    # The path flavour belongs to the TARGET, not the controller OS.
    # A Windows controller dispatching to a POSIX SSH runner must keep
    # ``/home/.../npx`` POSIX-shaped; pathlib.Path would otherwise emit
    # backslashes and the remote dependency-prepare step cannot start.
    pathmod = ntpath if win else posixpath
    parent = pathmod.dirname(configured)
    if native_collect:
        node_name = "node.exe" if win else "node"
        npx_path = pathmod.join(parent, node_name) if parent else node_name
    else:
        npx_path = configured
    npm_name = "npm.cmd" if win else "npm"
    npm = pathmod.join(parent, npm_name) if parent else npm_name
    return npx_path, npm


def _node_project_base(ex: Execution, fp_root: str):
    binding = db.session.get(GitBinding, ex.binding_id) \
        if ex.binding_id else None
    base = Path(binding.worktree_path or "") if binding else None
    if binding is not None and binding.subdirectory:
        base = base / canonical_repo_path(binding.subdirectory)
    if fp_root:
        base = base / canonical_repo_path(fp_root)
    return binding, base


def _validate_node_deps_off_collect(ex: Execution,
                                    fp_root: str) -> None:
    # Owner condition: deps-off collect must never silently skip
    # the install and then fail opaquely — jest --listTests needs
    # project deps. Vendored node_modules in the bound root is
    # the documented alternative; otherwise refuse with a clear
    # message before anything is staged.
    _binding, base = _node_project_base(ex, fp_root)
    vendored = bool(base and base.is_dir()
                    and (base / "node_modules").is_dir())
    if not vendored:
        raise DispatchError(
            "deps_prepare is off — jest native collection "
            "requires project dependencies for --listTests. "
            "Enable deps_prepare (npm ci, lockfile required) or "
            "commit node_modules to the project. Collection "
            "never skips dependency installation silently.")


def _audit_node_lockfile(ex: Execution, base: Path) -> None:
    # audit the prepare decision with the lockfile hash — npm ci
    # runs dependency install scripts on the target, so what
    # was approved must be exactly what runs.
    try:
        import hashlib as _hl
        lockfile = next(base / name for name in
                        ("package-lock.json", "npm-shrinkwrap.json")
                        if (base / name).is_file())
        digest = _hl.sha256(lockfile.read_bytes()).hexdigest()[:16]
        record_audit(ex.created_by or "system",
                     "execution.deps_prepare",
                     f"ex={ex.id} npm ci lockfile {lockfile.name} "
                     f"sha256:{digest}")
    except Exception:
        pass


def _validate_node_lockfile(ex: Execution, base: Path) -> None:
    # npm ci runs in the exec workdir — the framework project
    # root for monorepo layouts (D-NODE-SUBDIR-WORKDIR) — so
    # the lockfile is valid exactly there.
    lock = any((base / lf).is_file() for lf in
               ("package-lock.json", "npm-shrinkwrap.json")) \
        if base.is_dir() else False
    if not lock:
        raise DispatchError(
            "deps_prepare is on but the project has no "
            "package-lock.json / npm-shrinkwrap.json in its "
            "bound root — npm ci requires a lockfile. Commit "
            "the lockfile or set deps_prepare=false in the run "
            "configuration.")
    _audit_node_lockfile(ex, base)


def _validate_node_dependencies(ex: Execution, rc, fp_root: str,
                                deps_on: bool) -> None:
    if rc.get("native_collect") and not deps_on:
        _validate_node_deps_off_collect(ex, fp_root)
    binding, base = _node_project_base(ex, fp_root)
    if deps_on and binding is not None:
        _validate_node_lockfile(ex, base)


def _node_ssh_spec(ex: Execution, runner: Runner,
                   runtime: RuntimeConnection, node_args,
                   node_env, deps_argv, fp_root: str, npx_path: str):
    buildbot_cfg.materialize_ssh_key(runner)
    subdir = "src" + ("/" + fp_root if fp_root else "")
    extra = {"exec_subdir": subdir, "env": node_env,
             "deps_argv": deps_argv,
             "report_rel": PROJ + subdir + REPORTS}
    npx_dir = str(Path(npx_path).parent)
    if Path(npx_path).is_absolute() and npx_dir != ".":
        extra["path_prefix"] = npx_dir
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, node_args, extra=extra,
        executable=npx_path)
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _node_exec_spec(ex: Execution, runner: Runner,
                    runtime: RuntimeConnection, node_args, node_env,
                    deps_argv, fp_root: str, node_wd: str,
                    npx_path: str, win: bool):
    if runner.target_type == "ssh":
        return _node_ssh_spec(ex, runner, runtime, node_args,
                              node_env, deps_argv, fp_root, npx_path)
    spec = buildbot_cfg.node_exec_spec(
        ex, npx_path, node_args, env=node_env,
        deps_argv=deps_argv, posix=not win, workdir=node_wd)
    buildbot_cfg.run_specs_dir().mkdir(parents=True, exist_ok=True)
    (buildbot_cfg.run_specs_dir() / f"{ex.id}.spec.json"
     ).write_text(json.dumps(spec))
    return spec


def _submit_node_buildbot(ctx) -> None:
    ex = ctx.ex
    runner = ctx.runner
    runtime = ctx.runtime
    rc = ctx.rc
    st = ctx.st
    node_kind = ctx.node_kind
    ok_b, browser_val = nodefw.validate_browser(
        node_kind, rc.get("browser", ""))
    if not ok_b:
        _fail(ex, "config", browser_val)
        return
    workers = _node_parallel_workers(node_kind, rc)
    shard = _node_shard(ctx.unit, rc)
    specs = ctx.unit.get("specs") or []
    # Monorepo layout (D-NODE-SUBDIR-WORKDIR): the framework
    # project root inside the repo (fp.test_roots, e.g. 'jest') is
    # the directory npm ci and the framework CLI must run FROM —
    # node_modules resolution, jest config discovery and the
    # lockfile are all cwd-relative. Discovered spec paths are
    # repo-root-relative, so they are rebased against the root.
    # Repos with the project at the root ('.') are unaffected.
    fp_root = _node_project_test_root(rc, st)
    node_wd = BUILD_SRC + ("/" + fp_root if fp_root else "")
    node_args = _node_exec_args(
        node_kind, browser_val, rc, specs, shard, fp_root, node_wd,
        workers)
    win = (runner.os_arch or "").lower().startswith("win")
    node_env = nodefw.junit_env(node_kind, win=win)
    npx_path, npm = _node_npm_paths(
        runtime, win, bool(rc.get("native_collect")))
    # deps_prepare defaults ON (2.7.0 behaviour preserved — existing
    # projects keep the visible prepare step); an explicit
    # deps_prepare=false in the run config turns it off. Lockfile
    # required as a clear early refusal: npm ci without
    # package-lock.json/npm-shrinkwrap.json is nondeterministic.
    # deps_prepare also runs for native collection: collection is
    # the approved repo-code execution path (UI ack), and jest's
    # --listTests enumeration genuinely needs project deps. The
    # same lockfile requirement, audit and caps apply.
    deps_on = rc.get("deps_prepare", True) not in \
        (False, "false", "0", 0)
    deps_argv = ([npm, "ci", "--no-audit", "--no-fund"]
                 if deps_on else [])
    _validate_node_dependencies(ex, rc, fp_root, deps_on)
    spec = _node_exec_spec(
        ex, runner, runtime, node_args, node_env, deps_argv,
        fp_root, node_wd, npx_path, win)
    builder = buildbot_cfg.builder_for(runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, f" ({node_kind})")

def _python_runtime_executable(runtime: RuntimeConnection,
                               win: bool) -> str:
    return ((runtime.executable_path or "").strip()
            or (PYTHON_EXE if win else "python3"))


def _adjust_native_collect_script(args, rc, fp_root: str,
                                  subdir: str) -> None:
    if rc.get("native_collect") and fp_root:
        args[0] = posixpath.relpath(
            BUILD_SRC_TO_COLLECT_PY, BUILD + subdir)


def _python_framework_ssh_spec(ex: Execution, runner: Runner,
                               runtime: RuntimeConnection, args,
                               py: str, subdir: str):
    buildbot_cfg.materialize_ssh_key(runner)
    extra = {"exec_subdir": subdir,
             "report_rel": PROJ + subdir + REPORTS}
    py_dir = str(Path(py).parent)
    if Path(py).is_absolute() and py_dir != ".":
        extra["path_prefix"] = py_dir
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, args, executable=py, extra=extra)
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _write_local_run_spec(ex: Execution, spec) -> None:
    buildbot_cfg.run_specs_dir().mkdir(parents=True, exist_ok=True)
    (buildbot_cfg.run_specs_dir() / f"{ex.id}.spec.json"
     ).write_text(json.dumps(spec))


def _python_framework_spec(ex: Execution, runner: Runner,
                           runtime: RuntimeConnection, args,
                           py: str, subdir: str, win: bool):
    if runner.target_type == "ssh":
        return _python_framework_ssh_spec(
            ex, runner, runtime, args, py, subdir)
    spec = buildbot_cfg.node_exec_spec(
        ex, py, args, posix=not win, workdir=BUILD + subdir)
    _write_local_run_spec(ex, spec)
    return spec


def _submit_python_framework(ctx, args, audit_detail: str) -> None:
    runner = ctx.runner
    runtime = ctx.runtime
    rc = ctx.rc
    win = (runner.os_arch or "").lower().startswith("win")
    py = _python_runtime_executable(runtime, win)
    fp_root = _fp_project_root(rc, ctx.st)
    subdir = "src" + ("/" + fp_root if fp_root else "")
    _adjust_native_collect_script(args, rc, fp_root, subdir)
    spec = _python_framework_spec(
        ctx.ex, runner, runtime, args, py, subdir, win)
    builder = buildbot_cfg.builder_for(runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, audit_detail)


def _robot_args(runtime: RuntimeConnection, rc):
    if rc.get("native_collect"):
        return [TO_COLLECT_PY] + list(rc.get("collect_roots") or ["."])
    return robotfw.build_args(
        suite_path=(rc.get("suite_path") or "").strip(),
        test=(rc.get("robot_test") or "").strip(),
        suite=(rc.get("robot_suite") or "").strip(),
        include=_tag_list(rc.get("robot_include")),
        exclude=_tag_list(rc.get("robot_exclude")),
        pabot_processes=(_gated_pabot(runtime, rc)))


def _pytest_parallel_settings(runtime: RuntimeConnection, rc):
    _pmode = rc.get("parallel_mode") or "default"
    _pprocs = (int(rc.get("parallel") or 0)
               if _pmode == "parallel" else 0)
    if _pprocs:
        _require_probe_opt(
            runtime, "opt_xdist",
            "pytest-xdist (parallel_mode=parallel, -n "
            f"{_pprocs})")
    _serial = False
    if _pmode == "sequential":
        # Enforce sequential even when the project's own config
        # enables xdist: -n 0 wins — but only where xdist exists.
        try:
            _m = json.loads(getattr(runtime, "probe_json", "")
                            or "{}")
        except Exception:
            _m = {}
        _serial = _m.get("opt_xdist") == "ok"
    return _pprocs, _serial


def _pytest_args(runtime: RuntimeConnection, rc):
    _pprocs, _serial = _pytest_parallel_settings(runtime, rc)
    if rc.get("native_collect"):
        return [TO_COLLECT_PY] + list(rc.get("collect_roots") or ["."])
    return pytestfw.build_args(
        suite_path=(rc.get("suite_path") or "").strip(),
        keyword=(rc.get("pytest_keyword") or "").strip(),
        markers=(rc.get("pytest_markers") or "").strip(),
        node_ids=rc.get("node_ids") or (),
        numprocesses=_pprocs, force_serial=_serial)


def _behave_args(rc):
    targets = list(rc.get("behave_targets") or [])
    sp = (rc.get("suite_path") or "").strip()
    if not targets and sp:
        targets = [sp]
    if rc.get("native_collect"):
        return [TO_COLLECT_PY] + targets
    return behavefw.build_args(targets=targets)


def _submit_robot_buildbot(ctx) -> None:
    # python -m robot under the runtime's configured interpreter —
    # no browser concept (browsers belong to the project and its
    # libraries), no deps step (deps live in the configured env).
    args = _robot_args(ctx.runtime, ctx.rc)
    _submit_python_framework(ctx, args, " (robot)")

def _submit_pytest_buildbot(ctx) -> None:
    # python -m pytest under the runtime's configured interpreter —
    # junit under Reports/, same spec/collect pipeline as robot.
    args = _pytest_args(ctx.runtime, ctx.rc)
    _submit_python_framework(ctx, args, " (pytest)")

def _submit_behave_buildbot(ctx) -> None:
    # python -m behave — junit under Reports/junit/, same
    # spec/collect pipeline; targets are feature paths or
    # path:LINE scenario selectors.
    args = _behave_args(ctx.rc)
    _submit_python_framework(ctx, args, " (behave)")

def _gtest_runs(ex: Execution, rc):
    g = dict(rc.get("gtest") or {})
    exe = (rc.get("spec") or "").strip()
    filt = (rc.get("gtest_filter") or "").strip()
    sp = (rc.get("suite_path") or "").strip()
    runs = []
    if exe:
        runs.append((exe, filt, Path(exe).name or "run"))
    elif sp:
        runs.append((sp, filt, Path(sp).name or "run"))
    if not runs and not rc.get("native_collect"):
        _fail(ex, "config",
              "no test executable selected — discovery lists "
              "binaries from build_dir + executables patterns")
        return g, runs, False
    return g, runs, True


def _submit_gtest_collection(ctx, py: str, win: bool, g) -> None:
    ex = ctx.ex
    # The gtest collector lists each configured/discovered
    # binary via --gtest_list_tests; its interpreter is the
    # runtime's configured python.
    gexes = list(g.get("executables") or [])
    # gtest binaries come from the project's executables
    # patterns — collect_roots are test-file roots for
    # tree-scanning frameworks and are meaningless here
    # (a "." root would be exec'd as a binary).
    exe_items = [e for e in gexes if e]
    fp_root = _fp_project_root(ctx.rc, ctx.st)
    subdir = "src" + ("/" + fp_root if fp_root else "")
    args = [TO_COLLECT_PY] + exe_items
    _adjust_native_collect_script(args, ctx.rc, fp_root, subdir)
    if ctx.runner.target_type == "ssh":
        spec = _python_framework_ssh_spec(
            ex, ctx.runner, ctx.runtime, args, py, subdir)
    else:
        spec = buildbot_cfg.node_exec_spec(
            ex, py, args, posix=not win,
            workdir=BUILD + subdir)
        _write_local_run_spec(ex, spec)
    builder = buildbot_cfg.builder_for(ctx.runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, " (gtest-collect)")


def _gtest_driver_script(rc, g, runs) -> str:
    return gtestfw.build_script(
        runs,
        prepare=str(g.get("prepare_cmd") or ""),
        configure=str(g.get("configure_cmd") or ""),
        build=str(g.get("build_cmd") or ""),
        extra_args=list(g.get("gtest_args") or []),
        timeout_s=int(rc.get("timeout_seconds") or 0),
        run_disabled=bool(g.get("run_disabled")),
        fail_if_no_test=bool(g.get("fail_if_no_test", True)))


def _gtest_ssh_spec(ex: Execution, runner: Runner,
                    runtime: RuntimeConnection, script: str,
                    project_root: str = ""):
    buildbot_cfg.materialize_ssh_key(runner)
    subdir = "src" + ("/" + project_root if project_root else "")
    extra = {"exec_subdir": subdir,
             "report_rel": "proj/" + subdir + REPORTS}
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, ["-c", script],
        executable="sh", extra=extra)
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _gtest_windows_spec(ex: Execution, py: str, rc, g, runs,
                        project_root: str = ""):
    # Windows PB: staged Python driver — subprocess argv
    # lists, no cmd quoting, Job-object kill semantics via
    # posix=False.
    manifest = gtestfw.run_manifest(
        runs,
        prepare=str(g.get("prepare_cmd") or ""),
        configure=str(g.get("configure_cmd") or ""),
        build=str(g.get("build_cmd") or ""),
        extra_args=list(g.get("gtest_args") or []),
        timeout_s=int(rc.get("timeout_seconds") or 0),
        run_disabled=bool(g.get("run_disabled")),
        fail_if_no_test=bool(g.get("fail_if_no_test", True)),
        posix=False)
    workdir = BUILD_SRC + ("/" + project_root if project_root else "")
    driver = posixpath.relpath(BUILD_SRC + "/.to_gtest_run.py", workdir)
    return buildbot_cfg.node_exec_spec(
        ex, py, [driver, manifest], posix=False, workdir=workdir)


def _gtest_local_spec(ex: Execution, py: str, rc, g, runs,
                      script: str, win: bool,
                      project_root: str = ""):
    if win:
        spec = _gtest_windows_spec(ex, py, rc, g, runs,
                                   project_root)
    else:
        spec = buildbot_cfg.node_exec_spec(
            ex, "sh", ["-c", script], posix=True,
            workdir=BUILD_SRC + ("/" + project_root if project_root else ""))
    _write_local_run_spec(ex, spec)
    return spec


def _gtest_exec_spec(ex: Execution, runner: Runner,
                     runtime: RuntimeConnection, py: str, rc, g,
                     runs, script: str, win: bool,
                     project_root: str = ""):
    # Driver runs inline as `sh -c <script>` — no file staged
    # into the checkout; the spec argv carries the whole driver.
    if runner.target_type == "ssh":
        return _gtest_ssh_spec(ex, runner, runtime, script,
                               project_root)
    return _gtest_local_spec(ex, py, rc, g, runs, script, win,
                             project_root)


def _submit_gtest_buildbot(ctx) -> None:
    ex = ctx.ex
    runner = ctx.runner
    runtime = ctx.runtime
    rc = ctx.rc
    # Driver script: optional configured prepare/configure/build
    # + per-binary --gtest_list_tests/--gtest_filter +
    # --gtest_output=xml:Reports/junit + build-manifest.json
    # (binary sha256). All under the staged checkout on the
    # target — never in the server process.
    g, runs, selected = _gtest_runs(ex, rc)
    if not selected:
        return
    win = ((runner.target_type or "local") != "ssh"
           and (runner.os_arch or "").lower().startswith("win"))
    # gtest runtimes' executable_path is the interpreter used for
    # collection and the Windows run driver — the test binary comes
    # from discovery/selection, never this field.
    py = ((runtime.executable_path or "").strip()
          or (PYTHON_EXE if win else "python3"))
    if rc.get("native_collect"):
        _submit_gtest_collection(ctx, py, win, g)
        return
    script = _gtest_driver_script(rc, g, runs)
    project_root = _fp_project_root(rc, ctx.st)
    spec = _gtest_exec_spec(
        ex, runner, runtime, py, rc, g, runs, script, win,
        project_root)
    builder = buildbot_cfg.builder_for(runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, " (gtest)")

def _postman_engine(ex: Execution, runtime: RuntimeConnection, pmc):
    engine = str(pmc.get("engine")
                 or runtime.config().get("engine") or "newman")
    if engine not in postmanfw.ENGINES:
        _fail(ex, "config",
              f"postman engine {engine!r} not supported "
              f"(choose {', '.join(postmanfw.ENGINES)})")
        return None
    return engine


def _postman_invocation(ex: Execution, runtime: RuntimeConnection,
                        rc, pmc, win: bool):
    engine = _postman_engine(ex, runtime, pmc)
    if engine is None:
        return None, None, None
    exe, prefix = postmanfw.build_invocation(
        engine, (runtime.executable_path or "").strip(), win)
    collection = str(rc.get("postman_collection") or "").strip()
    if not collection:
        _fail(ex, "config",
              "no Postman collection selected — discovery lists "
              "validated collections")
        return None, None, None
    pm_args = prefix + postmanfw.build_args(
        engine, collection,
        folder=str(rc.get("postman_folder") or ""),
        paths=list(rc.get("postman_paths") or []),
        collection_format=str(rc.get("postman_format") or "v2.1"),
        environment=str(rc.get("postman_environment") or
                        pmc.get("environment_file") or ""),
        globals_file=str(pmc.get("globals_file") or ""),
        data=str(pmc.get("data_file") or ""),
        iterations=int(rc.get("postman_iterations") or
                       pmc.get("iterations") or 0),
        delay_ms=int(pmc.get("delay_ms") or 0),
        timeout_ms=int(pmc.get("timeout_ms") or 0),
        insecure=bool(pmc.get("insecure")),
        capture_bodies=bool(pmc.get("capture_bodies")))
    return engine, exe, pm_args


def _postman_ssh_spec(ex: Execution, runner: Runner,
                      runtime: RuntimeConnection, rc, st,
                      exe: str, pm_args):
    buildbot_cfg.materialize_ssh_key(runner)
    root = _fp_project_root(rc, st)
    subdir = "src" + ("/" + root if root else "")
    extra = {"exec_subdir": subdir,
             "report_rel": PROJ + subdir + REPORTS}
    exe_dir = str(Path(exe).parent)
    if Path(exe).is_absolute() and exe_dir != ".":
        extra["path_prefix"] = exe_dir
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, pm_args, executable=exe,
        extra=extra)
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _postman_spec(ex: Execution, runner: Runner,
                  runtime: RuntimeConnection, rc, st,
                  exe: str, pm_args, win: bool):
    root = _fp_project_root(rc, st)
    if runner.target_type == "ssh":
        return _postman_ssh_spec(
            ex, runner, runtime, rc, st, exe, pm_args)
    spec = buildbot_cfg.node_exec_spec(
        ex, exe, pm_args, posix=not win,
        workdir=BUILD_SRC + ("/" + root if root else ""))
    _write_local_run_spec(ex, spec)
    return spec


def _submit_postman_buildbot(ctx) -> None:
    ex = ctx.ex
    runner = ctx.runner
    runtime = ctx.runtime
    rc = ctx.rc
    # Postman: engine binary runs the selected collection inside
    # the staged checkout. Settings come from the framework
    # project (fp.settings → rc["postman"] via _fp_item_gate).
    pmc = dict(rc.get("postman") or {})
    win = (runner.os_arch or "").lower().startswith("win")
    engine, exe, pm_args = _postman_invocation(
        ex, runtime, rc, pmc, win)
    if engine is None:
        return
    spec = _postman_spec(
        ex, runner, runtime, rc, ctx.st, exe, pm_args, win)
    builder = buildbot_cfg.builder_for(runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, f" (postman/{engine})")

def _bruno_collection_root(ex: Execution, rc):
    col_root = str(rc.get("bruno_collection") or "").strip()
    if col_root == "" and not rc.get("bruno_paths"):
        _fail(ex, "config",
              "no Bruno collection selected — discovery lists "
              "validated collection roots")
        return col_root, False
    return col_root, True


def _bruno_include_tags(rc, bs):
    if rc.get("bruno_tags"):
        return [t.strip() for t in str(
            rc.get("bruno_tags") or "").split(",") if t.strip()]
    return list(bs.get("include_tags") or [])


def _bruno_args(rc, bs, col_root: str):
    return brunofw.build_args(
        col_root, paths=list(rc.get("bruno_paths") or []),
        recurse=bool(rc.get("bruno_recurse")),
        environment=str(rc.get("bruno_environment") or
                        bs.get("environment") or ""),
        environment_file=str(bs.get("environment_file") or ""),
        global_environment=str(bs.get("global_environment") or ""),
        workspace_path=str(bs.get("workspace_path") or ""),
        env_vars=list(bs.get("env_vars") or []),
        global_env_vars=list(bs.get("global_env_vars") or []),
        include_tags=_bruno_include_tags(rc, bs),
        exclude_tags=list(bs.get("exclude_tags") or []),
        tests_only=bool(bs.get("tests_only")),
        bail=bool(bs.get("bail")),
        delay_ms=int(bs.get("delay_ms") or 0),
        iterations=int(bs.get("iterations") or 0),
        data_file=str(bs.get("data_file") or ""),
        insecure=bool(bs.get("insecure")),
        developer_mode=bool(bs.get("developer_mode")),
        module_cache=bool(bs.get("module_cache")),
        cacert=str(bs.get("cacert") or ""),
        client_cert=str(bs.get("client_cert") or ""),
        proxy=str(bs.get("proxy") or ""),
        no_proxy=bool(bs.get("no_proxy")))


def _bruno_workdirs(rc, st, col_root: str):
    root = _fp_project_root(rc, st)
    collection = col_root if col_root not in ("", ".") else ""
    workdir = (BUILD_SRC + ("/" + root if root else "")
               + ("/" + collection if collection else ""))
    subdir = ("src" + ("/" + root if root else "")
              + ("/" + collection if collection else ""))
    return workdir, subdir


def _bruno_ssh_spec(ex: Execution, runner: Runner,
                    runtime: RuntimeConnection, bru_exe: str,
                    bru_args, subdir: str):
    buildbot_cfg.materialize_ssh_key(runner)
    extra = {"exec_subdir": subdir,
             "report_rel": PROJ + subdir + REPORTS}
    bru_dir = str(Path(bru_exe).parent)
    if Path(bru_exe).is_absolute() and bru_dir != ".":
        extra["path_prefix"] = bru_dir
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, bru_args, executable=bru_exe,
        extra=extra)
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex, python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _bruno_spec(ex: Execution, runner: Runner,
                runtime: RuntimeConnection, bru_exe: str,
                bru_args, workdir: str, subdir: str, win: bool):
    if runner.target_type == "ssh":
        return _bruno_ssh_spec(
            ex, runner, runtime, bru_exe, bru_args, subdir)
    spec = buildbot_cfg.node_exec_spec(
        ex, bru_exe, bru_args, posix=not win, workdir=workdir)
    _write_local_run_spec(ex, spec)
    return spec


def _submit_bruno_buildbot(ctx) -> None:
    ex = ctx.ex
    runner = ctx.runner
    runtime = ctx.runtime
    rc = ctx.rc
    # Bruno: `bru run` executes FROM the collection root —
    # collection-relative paths in selection order, recursion
    # explicit only. Settings → rc["bruno"] via _fp_item_gate.
    bs = dict(rc.get("bruno") or {})
    col_root, selected = _bruno_collection_root(ex, rc)
    if not selected:
        return
    bru_args = _bruno_args(rc, bs, col_root)
    win = (runner.os_arch or "").lower().startswith("win")
    bru_exe = (runtime.executable_path or "").strip() or "bru"
    workdir, subdir = _bruno_workdirs(rc, ctx.st, col_root)
    spec = _bruno_spec(
        ex, runner, runtime, bru_exe, bru_args, workdir, subdir, win)
    builder = buildbot_cfg.builder_for(runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder, " (bruno)")

def _kre_remote_flags(ex: Execution, runtime: RuntimeConnection, rc):
    flags, dropped = kre_adapter.gated_flags(
        runtime.detected_version, rc.get("kre_options") or {})
    if dropped and not rc.get("kre_options_allow_drop"):
        _fail(ex, "infrastructure",
              f"version-gated options rejected for detected version "
              f"{runtime.detected_version or 'unknown'}: "
              + ", ".join(dropped))
        return flags, False
    return flags, True


def _kre_remote_browser(ex: Execution, rc):
    ok_b, browser_val = kre_adapter.validate_browser(
        rc.get("browser", ""), "linux")
    if not ok_b:
        _fail(ex, "config", browser_val)
        return browser_val, False
    return browser_val, True


def _kre_license_settings(ex: Execution,
                          runtime: RuntimeConnection):
    # Licensing gate — licensing-mode aware. Online/private need an
    # API-key credential (KRE cannot start a licensed console
    # session without one); offline validates its managed-license
    # refs instead and emits no -apiKey.
    _lic_gate = _kre_licensing_gate(runtime)
    if _lic_gate:
        _fail(ex, "config", _lic_gate)
        return "", {}, False
    _lic_mode = (runtime.licensing_mode or "online").strip() or "online"
    _srv_url = ((runtime.license_server_url or "").strip()
                if _lic_mode == "private" else "")
    _lic_install = {}
    if _lic_mode == "offline":
        try:
            _lic_install = _stage_license_pack(ex, runtime)
        except DispatchError as exc:
            _fail(ex, getattr(exc, "credential_kind", "config"),
                  str(exc))
            return "", {}, False
    return _srv_url, _lic_install, True


def _kre_build_args(ex: Execution, runtime: RuntimeConnection, rc,
                    browser_val: str, flags, project_path: str,
                    report_dir: str, server_url: str,
                    posix_selector: bool = False):
    return kre_adapter.build_args(
        executable=runtime.executable_path,
        project_path=project_path,
        suite_path=_snapshot_suite_path(ex),
        report_dir=report_dir,
        profile=rc.get("profile", "default"),
        browser=browser_val or CHROME_HEADLESS,
        remote_webdriver_url=rc.get("remote_webdriver_url", ""),
        remote_webdriver_type=rc.get("remote_webdriver_type", ""),
        collection=bool(rc.get("collection")),
        extra=flags,
        server_url=server_url,
        org_id=(runtime.license_org_id or "").strip(),
        posix_selector=posix_selector)


def _kre_ssh_credential(ex: Execution, runtime: RuntimeConnection,
                        remote: str):
    # credential_file stays the no-transfer option (operator-
    # placed 0600 file on the remote host). credential_ref is
    # resolved portal-side, written as a per-run 0600 staging
    # file, and SFTP'd into the run workdir as .to_kre_cred —
    # isolated per execution, removed with remote cleanup.
    # Precedence: a managed credential_ref wins over the legacy
    # operator-placed credential_file when both are set — the
    # UI documents the reference as the override, and the managed
    # path is the supported workflow. The file remains the
    # fallback when no reference is configured.
    cred_file = runtime.credential_file or ""
    cred_stage = ""
    if runtime.credential_ref:
        try:
            cred_stage = buildbot_cfg.write_run_credential(
                ex.id, _resolve_runtime_secret(
                    runtime, project_id=ex.project_id))
        except DispatchError as exc:
            _fail(ex, getattr(exc, "credential_kind", "license"),
                  str(exc))
            return "", "", False
        cred_file = remote + "/.to_kre_cred"
    return cred_file, cred_stage, True


def _kre_ssh_spec(ex: Execution, runner: Runner,
                  runtime: RuntimeConnection, rc, browser_val: str,
                  flags, server_url: str, lic_install):
    buildbot_cfg.materialize_ssh_key(runner)
    remote = runner.ssh_workdir.rstrip("/") + "/" + ex.id
    cred_file, cred_stage, ok = _kre_ssh_credential(ex, runtime, remote)
    if not ok:
        return None
    args = _kre_build_args(
        ex, runtime, rc, browser_val, flags,
        # source.tar holds a top-level src/ — the remote project
        # root after untar is <workdir>/proj/src. SSH execution is
        # POSIX even when the controller/discovery host is Windows.
        remote + "/proj/src", remote + REPORTS, server_url,
        posix_selector=True)
    spec_file = buildbot_cfg.write_ssh_run_spec(
        ex, runner, runtime, args[1:], cred_file,
        credential_stage=cred_stage,
        licenses=lic_install or None,
        extra={"exec_subdir": "src"})
    import sys as _sys
    return buildbot_cfg.ssh_exec_spec(
        ex,
        # The dispatcher runs on the controller host — this same
        # interpreter (payload venv in packaged installs) has
        # paramiko and the dispatcher script's deps.
        python=_sys.executable,
        dispatcher_script=str(
            Path(__file__).resolve().parent.parent / "scripts"
            / TO_SSH_EXEC_PY),
        spec_file=str(spec_file))


def _kre_local_credential(ex: Execution, runner: Runner,
                          runtime: RuntimeConnection):
    # credential_file stays the no-transfer option (operator-
    # placed 0600 file on the worker host). credential_ref is
    # resolved portal-side into a per-run 0600 staging file —
    # used directly on controller-local workers, delivered by
    # FileDownload to remote workers (build/.to_kre_cred; the
    # exec workdir is build/src so the path is ../.to_kre_cred).
    # Precedence: managed credential_ref wins over the legacy
    # operator-placed credential_file (same rule as the SSH
    # branch) — the reference is the documented override.
    cred_file = runtime.credential_file or ""
    cred_mastersrc = ""
    if runtime.credential_ref:
        try:
            staged = buildbot_cfg.write_run_credential(
                ex.id, _resolve_runtime_secret(
                    runtime, project_id=ex.project_id))
        except DispatchError as exc:
            _fail(ex, getattr(exc, "credential_kind", "license"),
                  str(exc))
            return "", "", False
        if runner.target_type == "local":
            cred_file = staged
        else:
            cred_mastersrc = staged
            # The FileDownload lands inside the prep-created
            # restricted drop dir (0700 / SYSTEM+Admins DACL).
            cred_file = "../.to_cred/cred"
    return cred_file, cred_mastersrc, True


def _kre_local_spec(ex: Execution, runner: Runner,
                    runtime: RuntimeConnection, rc, browser_val: str,
                    flags, server_url: str, lic_install,
                    helper_sha: str):
    cred_file, cred_mastersrc, ok = _kre_local_credential(
        ex, runner, runtime)
    if not ok:
        return None
    args = _kre_build_args(
        ex, runtime, rc, browser_val, flags,
        ".", "Reports", server_url)
    win = (runner.os_arch or "").lower().startswith("win")
    spec = buildbot_cfg.kre_exec_spec(
        ex, runtime, args[1:], credential_file=cred_file,
        credential_mastersrc=cred_mastersrc,
        licenses=lic_install or None,
        posix=not win,
        helper_launch=kre_adapter.helper_launch_for(runner.os_arch),
        helper_sha256=helper_sha)
    # Persist the rendered spec — collection re-renders it as the
    # kre-invocation.log evidence record (same contract the local
    # path had: the exact argv, never secret values).
    _write_local_run_spec(ex, spec)
    return spec


def _kre_spec(ctx, browser_val: str, flags, server_url: str,
              lic_install):
    if ctx.runner.target_type == "ssh":
        return _kre_ssh_spec(
            ctx.ex, ctx.runner, ctx.runtime, ctx.rc, browser_val,
            flags, server_url, lic_install)
    return _kre_local_spec(
        ctx.ex, ctx.runner, ctx.runtime, ctx.rc, browser_val,
        flags, server_url, lic_install, ctx.helper_sha)


def _submit_kre_buildbot(ctx) -> None:
    ex = ctx.ex
    runtime = ctx.runtime
    rc = ctx.rc
    flags, accepted = _kre_remote_flags(ex, runtime, rc)
    if not accepted:
        return
    browser_val, valid = _kre_remote_browser(ex, rc)
    if not valid:
        return
    server_url, lic_install, licensed = _kre_license_settings(
        ex, runtime)
    if not licensed:
        return
    spec = _kre_spec(ctx, browser_val, flags, server_url, lic_install)
    if spec is None:
        return
    builder = buildbot_cfg.builder_for(ctx.runner, ctx.slot)
    _submit_buildbot_spec(ctx, spec, builder)

def _adopt_live_buildrequest(adapter: BuildbotAdapter,
                             ex: Execution) -> bool:
    if ex.dispatch_id:
        return False
    # Reconcile-before-submit: a previous attempt may have created
    # the buildrequest without us reading the response — adopt an
    # existing live brid instead of creating a second run.
    live = [br for br in adapter.find_buildrequests(ex.id)
            if not br.get("complete")]
    if not live:
        return False
    ex.dispatch_id = "bb:" + str(live[0]["buildrequestid"])
    record_audit("system", EXECUTION_BUILDBOT_ADOPTED,
                 f"{ex.id}: brid {ex.dispatch_id}")
    return True


def _native_collect_scripts(ex: Execution, rc):
    _cfw = _collect_framework(ex) if rc.get("native_collect") else ""
    if not _cfw:
        return None
    from . import collectors
    _script = collectors.COLLECT_SCRIPTS.get(_cfw)
    if not _script:
        return None
    _fn = (".to_collect.js" if _cfw in collectors.NODE_SCRIPTS
           else TO_COLLECT_PY)
    return {_fn: _script}


def _stage_kre_credential_helper(ex: Execution, runner: Runner,
                                 runtime: RuntimeConnection,
                                 scripts):
    # Credentialed KRE on a PB worker: the credential resolver is
    # staged inside this run's source tar — remote workers can
    # never resolve controller-host paths, and each execution gets
    # its own copy under src/ (isolated, cleaned with the tree).
    # Platform-selected: .sh under `sh` on POSIX, .ps1 under
    # powershell on Windows — no PATH-resolved Python required.
    kind = getattr(runtime, "runtime_kind", "") or "kre"
    if (kind != "kre" or (runner.target_type or "local") == "ssh"
            or not (runtime.credential_file or runtime.credential_ref)):
        return scripts, "", True
    _hwin = (runner.os_arch or "").lower().startswith("win")
    try:
        _helper_text = buildbot_cfg.kre_cred_helper_source(_hwin) \
            .read_text(encoding="utf-8")
    except OSError as exc:
        _fail(ex, "infrastructure",
              f"KRE credential resolver missing from the "
              f"controller payload: {exc}")
        return scripts, "", False
    scripts = dict(scripts or {})
    scripts[buildbot_cfg.kre_cred_helper_name(_hwin)] = _helper_text
    import hashlib as _hl
    return scripts, _hl.sha256(_helper_text.encode()).hexdigest(), True


def _stage_gtest_run_driver(runner: Runner,
                            runtime: RuntimeConnection, scripts):
    kind = getattr(runtime, "runtime_kind", "") or "kre"
    if (kind == "gtest"
            and (runner.target_type or "local") != "ssh"
            and (runner.os_arch or "").lower().startswith("win")):
        # Windows PB gtest: the Python run driver is staged beside the
        # collector — no sh dependency on the target.
        scripts = dict(scripts or {})
        scripts[".to_gtest_run.py"] = gtestfw.RUN_PY
    return scripts


def _validate_framework_runtime(ex: Execution, st, node_kind: str) -> bool:
    # Framework-project items dispatch only through their matching
    # runtime kind — a mismatched pool pick is a config failure,
    # never a silent re-interpretation.
    if not st.get("framework"):
        return True
    want = FRAMEWORK_RUNTIME.get(st["framework"], "")
    if want and node_kind != want:
        _fail(ex, "config",
              f"{st['framework']} item requires a {want!r} "
              f"runtime — dispatched to {node_kind!r}")
        return False
    return True


def _dispatch_framework_build(ctx) -> None:
    if ctx.node_kind in nodefw.KINDS:
        _submit_node_buildbot(ctx)
        return
    if ctx.node_kind == robotfw.KIND:
        _submit_robot_buildbot(ctx)
        return
    if ctx.node_kind == pytestfw.KIND:
        _submit_pytest_buildbot(ctx)
        return
    if ctx.node_kind == "behave":
        _submit_behave_buildbot(ctx)
        return
    if ctx.node_kind == "gtest":
        _submit_gtest_buildbot(ctx)
        return
    if ctx.node_kind == postmanfw.KIND:
        _submit_postman_buildbot(ctx)
        return
    if ctx.node_kind == brunofw.KIND:
        _submit_bruno_buildbot(ctx)
        return
    _submit_kre_buildbot(ctx)


def _submit_buildbot_inner(ex: Execution, runner: Runner,
                           runtime: RuntimeConnection) -> None:
    """Submit one execution to its per-target builder. The brid is
    persisted as ``bb:<brid>`` dispatch identity; a lost/ambiguous
    submission is reconciled by the execution-id PROPERTY before any
    resubmit — never blind-duplicated. Assignment is already durable
    (caller) before the master sees the buildrequest."""
    adapter = BuildbotAdapter.from_settings()
    if _adopt_live_buildrequest(adapter, ex):
        return
    source = _resolve_source(ex)
    _snap = ex.snapshot()
    rc = _snap.get("run_config") or {}
    _unit = _snap.get("unit") or {}
    _cscripts = _native_collect_scripts(ex, rc)
    _cscripts, _helper_sha, staged = _stage_kre_credential_helper(
        ex, runner, runtime, _cscripts)
    if not staged:
        return
    _cscripts = _stage_gtest_run_driver(runner, runtime, _cscripts)
    buildbot_cfg.stage_source(ex, source, scripts=_cscripts)
    # Slot-builders: a (builder, worker) pair runs one build at a time,
    # so the runner's admitted slots map to distinct builders. Pick a
    # free slot; bb_slot is persisted with the dispatch identity.
    slot = _pick_slot(ex, runner)
    timeout_s = int(rc.get("timeout_seconds") or 3600)
    node_kind = getattr(runtime, "runtime_kind", "") or "kre"
    st = (ex.snapshot_json and
          (json.loads(ex.snapshot_json).get("source_target") or {}))
    if not _validate_framework_runtime(ex, st, node_kind):
        return
    ctx = SimpleNamespace(
        ex=ex, runner=runner, runtime=runtime, rc=rc, st=st,
        adapter=adapter, slot=slot, timeout_s=timeout_s,
        node_kind=node_kind, unit=_unit, helper_sha=_helper_sha)
    _dispatch_framework_build(ctx)

def _set_no_runner_wait(ex: Execution) -> None:
    scoped = [r for r in Runner.query.filter_by(
        enabled=True, draining=False).all()
        if not json.loads(r.allowed_projects or "[]")
        or ex.project_id in json.loads(
            r.allowed_projects or "[]")]
    unreachable = [r for r in scoped
                   if r.target_type == "buildbot-worker"
                   and r.health == "unreachable"]
    if unreachable and len(unreachable) == len(scoped):
        ex.wait_reason = (
            "all eligible runners unreachable — workers "
            "offline; run waits for reconnect")
    else:
        ex.wait_reason = (
            "no eligible runner with free capacity (enabled, "
            "non-draining, project scope) — retried each tick")
    db.session.commit()


def _release_buildbot_assignment(ex: Execution, suffix: str) -> None:
    ex.state = ExecutionState.QUEUED
    ex.runner_id = None
    ex.runtime_id = None
    ex.lease_expires_at = None
    ex.bb_slot = None
    ex.error_text = (ex.error_text + suffix)[:2000]
    _release_reservations(ex, "requeued")
    db.session.commit()


def _handle_buildbot_submit_exception(ex: Execution, exc: Exception) -> None:
    """Handle a submission failure."""
    import requests as _req
    if isinstance(exc, SubmissionUncertain):
        # CRASH-WINDOW UNCERTAINTY — a previous attempt's remote
        # outcome is unknowable and reconcile found nothing. NOT
        # proof of non-delivery: hold QUEUED with an explicit
        # diagnostic; every redrive re-reconciles and adopts the
        # original buildrequest if it ever surfaces. Never
        # blind-resubmitted, never terminally failed.
        _release_buildbot_assignment(
            ex, " | DISPATCH UNCERTAIN: prior attempt"
            " crashed with remote outcome unknowable; reconcile"
            " finds nothing — held against blind resubmission,"
            " re-reconciled on every redrive")
        return
    if isinstance(exc, SubmissionDeferred) or isinstance(
            exc, (_req.ConnectionError, _req.Timeout)):
        # Deferral / connect-level failure — no submission was
        # completed by this claimant (the grant path provably
        # never submitted at all; the connect path's reconcile
        # adopts whatever did land): release the slot, stay
        # QUEUED, retry on the redrive.
        _release_buildbot_assignment(
            ex, " | buildbot master unreachable; held QUEUED for redrive")
        return
    _fail(ex, "infrastructure",
          f"Buildbot submission failed — reconcile before retry: "
          f"{str(exc)[:300]}")
    # Terminal before submit — the staged archive/credential has no
    # consumer left; _submit_buildbot staged before failing.
    buildbot_cfg.clear_staging(ex.id)


def _post_submit_cleanup(ex: Execution) -> None:
    db.session.refresh(ex)
    if ex.state == ExecutionState.FAILED:
        # _submit_buildbot's own _fail paths (version-gated options,
        # browser validation, ssh/worker credential gates) run AFTER
        # stage_source — a terminal run has no consumer for the tar.
        buildbot_cfg.clear_staging(ex.id)
    if ex.state != ExecutionState.CANCEL_REQUESTED:
        return
    # Cancel landed between assignment and submit — issue the
    # buildrequest cancel now (brid exists, request_cancel saw none).
    try:
        BuildbotAdapter.from_settings().cancel(_bb_brid(ex))
    except Exception:
        pass


def _buildbot_assign_and_submit(ex: Execution) -> None:
    """Buildbot dispatch (docs/orchestration-replacement.md): same
    ordering contract — assignment commits BEFORE the
    buildrequest exists so a claimed build's first poll sees a durable
    DISPATCHED row; explicit picks are honored or visibly rejected; a
    lost capacity CAS or unreachable master leaves the row QUEUED for
    the redrive (which reconciles by property before resubmitting)."""
    # Dispatch boundary: only still-pending work may enter — an
    # execution cancelled while its outbox event waited is skipped and
    # audited, never launched (same contract as run_execution's gate).
    if ex.state not in (ExecutionState.QUEUED,):
        record_audit("system", EXECUTION_DISPATCH_SKIPPED,
                     f"{ex.id}: state={ex.state.value}")
        return
    runner, runtime, sel_err = _select_runner_runtime(ex)
    if sel_err:
        _fail(ex, "infrastructure", sel_err)
        return
    if runner is None:
        _set_no_runner_wait(ex)
        return
    if runner.max_procs and requested_procs(ex) >= UNBOUNDED_PROCS:
        # A framework-default playwright run auto-scales to ~cpu/2 —
        # unbounded on a budgeted target. QUEUED-forever would be a
        # silent stall; reject with an actionable config error.
        _fail(ex, "config",
              f"runner {runner.name!r} enforces a process budget "
              f"(max_procs={runner.max_procs}) and this run's "
              "framework-default concurrency is unbounded — set "
              "parallel_mode to sequential or an explicit parallel "
              "count")
        return
    if not _assign_runner(ex, runner, runtime):
        return
    try:
        _submit_buildbot(ex, runner, runtime)
    except Exception as exc:
        _handle_buildbot_submit_exception(ex, exc)
        return
    _post_submit_cleanup(ex)


def _handle_event(event: OutboxEvent) -> None:
    payload = event.payload()
    if event.kind == "report-publish":
        from .gitsync import publish_report
        publish_report(payload["execution_id"])
        return
    if event.kind == "report-delete":
        from .gitsync import delete_report
        delete_report(payload["execution_id"])
        return
    if event.kind in ("local-dispatch",
                      "orchestrator-dispatch"):
        # Buildbot is the sole orchestrator; legacy in-flight event
        # kinds route to the same assign->submit path.
        ex = db.session.get(Execution, payload["execution_id"])
        if ex is not None:
            _buildbot_assign_and_submit(ex)
    elif event.kind == "git-sync":
        from . import gitsync
        gitsync.sync_binding(payload["binding_id"])
    elif event.kind == "rp-publish":
        pass  # removed integration — absorb stale queued events harmlessly
    elif event.kind == "runner-heartbeat":
        runner = db.session.get(Runner, payload["runner_id"])
        if runner:
            runner.heartbeat_at = utcnow()
            runner.health = "ok"
            db.session.commit()
    elif event.kind == "webhook":
        _deliver_webhook(payload["endpoint_id"], payload["execution_id"])
    elif event.kind == "alarm-webhook":
        _deliver_alarm_webhook(payload["endpoint_id"], payload["alarm_id"])
    else:
        raise DispatchError(f"unknown outbox kind {event.kind!r}")


class WebhookDeliveryTimeout(DispatchError):
    """Total-attempt deadline expired. UNCERTAIN delivery outcome —
    the recipient may have processed the POST before the cap hit;
    never treated as proof of non-delivery. The outbox retry owns
    what happens next under the documented at-least-once contract."""


# Documented safety margin: the delivery deadline never exceeds half
# the 600s outbox claim lease, so even a maximally slow capped
# attempt leaves the handler time to settle inside its ownership.
WEBHOOK_DEADLINE_MAX_S = 300.0
WEBHOOK_DEADLINE_DEFAULT_S = 60.0


def _webhook_deadline(raw) -> float:
    """Validated deadline: finite, positive, and capped below the
    claim lease with a documented margin. Invalid or excessive values
    fall back to the default — a misconfigured setting must never
    silently disable or inflate the protection."""
    import math
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return WEBHOOK_DEADLINE_DEFAULT_S
    if not math.isfinite(value) or value <= 0 \
            or value > WEBHOOK_DEADLINE_MAX_S:
        return WEBHOOK_DEADLINE_DEFAULT_S
    return value


class _DeadlinePost:
    def __init__(self, url, body, headers, deadline_s, max_redirects):
        import time as time_module
        self.url = url
        self.body = body
        self.headers = headers
        self.deadline_s = deadline_s
        self.max_redirects = max_redirects
        self.conn = None
        self.cancelled = False
        self.error = None
        self.status = None
        self.time = time_module
        self.end_at = time_module.monotonic() + deadline_s

    def expired(self):
        return self.cancelled or self.time.monotonic() >= self.end_at

    def close_connection(self):
        if self.conn is None:
            return
        try:
            self.conn.close()
        except Exception:
            pass

    def stop_if_expired(self):
        if not self.expired():
            return False
        self.close_connection()
        return True

    def make_connection(self, parts):
        import http.client
        import ssl
        tls_context = None
        if parts.scheme == "https":
            tls_context = ssl.create_default_context()
            tls_context.check_hostname = True
            tls_context.verify_mode = ssl.CERT_REQUIRED
            conn = http.client.HTTPSConnection(
                parts.netloc, timeout=min(self.deadline_s, 30),
                context=tls_context)
        else:
            conn = http.client.HTTPConnection(
                parts.netloc, timeout=min(self.deadline_s, 30))
        self.conn = conn
        return conn, tls_context

    def remaining(self):
        return self.end_at - self.time.monotonic()

    def connect_socket(self, parts, conn, tls_context):
        import socket
        host = parts.hostname
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if self.remaining() <= 0 or self.stop_if_expired():
            return False
        infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        if self.stop_if_expired():
            return False
        family, socktype, proto, _canon, address = infos[0]
        sock = socket.socket(family, socktype, proto)
        conn.sock = sock      # conn.close() now reaches it
        if self.remaining() <= 0 or self.stop_if_expired():
            return False
        sock.settimeout(min(self.remaining(), 30))
        sock.connect(address)
        if self.stop_if_expired():
            return False
        if parts.scheme != "https":
            return True
        if self.remaining() <= 0 or self.stop_if_expired():
            return False
        sock.settimeout(min(self.remaining(), 30))
        conn.sock = tls_context.wrap_socket(sock, server_hostname=host)
        return not self.stop_if_expired()

    def validated_redirect(self, current, target, visited, status):
        from urllib.parse import urlparse
        if status == 303:
            raise DispatchError(
                "webhook redirect 303 would drop the POST body — refused "
                "(uncertain outcome)")
        old_parts = urlparse(current)
        new_parts = urlparse(target)
        if (old_parts.scheme, old_parts.netloc) != \
                (new_parts.scheme, new_parts.netloc):
            raise DispatchError(
                "webhook cross-origin redirect refused — signed delivery "
                "must not leak to a different host (uncertain outcome)")
        if old_parts.scheme == "https" and new_parts.scheme == "http":
            raise DispatchError(
                "webhook HTTPS-to-HTTP redirect refused (uncertain outcome)")
        if target in visited or target == current:
            raise DispatchError("webhook redirect loop refused")
        visited.add(current)
        return target

    def redirect_location(self, response, status):
        if status not in (301, 302, 303, 307, 308):
            return None
        location = response.getheader("Location")
        response.read()
        self.close_connection()
        self.conn = None
        if not location:
            raise DispatchError("webhook redirect without Location")
        return location

    def perform_hop(self, current, visited):
        from urllib.parse import urljoin, urlparse
        if self.expired():
            return None, True
        parts = urlparse(current)
        conn, tls_context = self.make_connection(parts)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        if not self.connect_socket(parts, conn, tls_context):
            return None, True
        conn.putrequest("POST", path)
        for key, value in self.headers.items():
            conn.putheader(key, value)
        conn.putheader("Content-Length", str(len(self.body)))
        conn.endheaders(self.body)
        response = conn.getresponse()
        status = response.status
        location = self.redirect_location(response, status)
        if location is not None:
            target = urljoin(current, location)
            return self.validated_redirect(current, target, visited,
                                           status), False
        response.read()
        self.close_connection()
        self.conn = None
        self.status = status
        return None, True

    def perform(self):
        from urllib.parse import urljoin, urlparse  # noqa: F401 — scope parity
        current = self.url
        visited = set()
        try:
            for _hop in range(self.max_redirects + 1):
                next_url, done = self.perform_hop(current, visited)
                if done:
                    return
                current = next_url
            self.error = DispatchError(
                "webhook redirect chain exceeds limit")
        except Exception as exc:  # surfaced to caller below
            self.error = exc

    def terminate(self):
        self.cancelled = True
        conn = self.conn
        if conn is None:
            return
        try:
            import socket
            if conn.sock is not None:
                try:
                    conn.sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
            conn.close()
        except Exception:
            pass


def _post_with_deadline(url: str, body: bytes, headers: dict,
                        deadline_s: float, max_redirects: int = 5):
    """POST with one total wall-clock deadline across connect, redirects,
    send, and response handling."""
    import threading
    post = _DeadlinePost(url, body, headers, deadline_s, max_redirects)
    thread = threading.Thread(target=post.perform, daemon=True)
    thread.start()
    thread.join(deadline_s)
    if thread.is_alive():
        post.terminate()
        thread.join(5)
        raise WebhookDeliveryTimeout(
            f"webhook delivery exceeded the {deadline_s}s total-attempt"
            " deadline — outcome UNCERTAIN (recipient may have"
            " processed it); connection forcibly closed")
    if post.error is not None:
        raise post.error
    return post.status


def _deliver_webhook(endpoint_id: str, execution_id: str) -> None:
    """POST one execution's terminal notification to one subscriber.
    Any failure raises — the outbox retry/backoff owns the record;
    a non-2xx is an error, never a silent drop. The HMAC signature
    lets the subscriber verify authenticity without a shared
    channel: X-TO-Signature = sha256=<hmac(body, key)>."""
    import hmac as _hmac
    import urllib.request as _req
    from .execution import WebhookEndpoint
    ep = db.session.get(WebhookEndpoint, endpoint_id)
    ex = db.session.get(Execution, execution_id)
    if ep is None or not ep.enabled or ex is None:
        return  # endpoint deleted/disabled or exec gone — nothing owed
    body = json.dumps({
        "event": f"execution.{ex.state.value.lower()}",
        "execution_id": ex.id,
        "state": ex.state.value,
        "outcome": ex.outcome.value if ex.outcome else None,
        "project_id": ex.project_id,
        "suite_id": ex.suite_id,
        "framework": ex.framework,
        "runner_id": ex.runner_id,
        "created_at": ex.created_at.isoformat() if ex.created_at else None,
        "finished_at": ex.finished_at.isoformat() if ex.finished_at else None,
        "error_kind": ex.error_kind,
        "error_text": ex.error_text[:500],
        "client_ref": ex.client_ref,
    }).encode("utf-8")
    headers = {
        "Content-Type": APPLICATION_JSON,
        "X-TO-Event": f"execution.{ex.state.value.lower()}",
        "X-TO-Execution": ex.id,
    }
    if ep.secret_ref:
        from . import secrets_store
        from flask import current_app
        try:
            key = secrets_store.read_secret(current_app, ep.secret_ref)
        except Exception:
            key = ""
        if key:
            headers["X-TO-Signature"] = "sha256=" + _hmac.new(
                key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    try:
        from . import settings as _settings
        deadline = _webhook_deadline(_settings.get(
            "webhook_delivery_deadline_s", WEBHOOK_DEADLINE_DEFAULT_S))
    except Exception:
        deadline = WEBHOOK_DEADLINE_DEFAULT_S
    status = _post_with_deadline(ep.url, body, headers, deadline)
    if status >= 400:
        raise DispatchError(
            f"webhook {ep.name!r} returned HTTP {status}")
    record_audit("system", "webhook.delivered",
                 f"{ep.name}: {ex.id} {ex.state.value}")


def _webhook_signature_headers(endpoint, body: bytes) -> dict:
    if not endpoint.secret_ref:
        return {}
    import hmac as _hmac
    from flask import current_app
    from . import secrets_store
    try:
        key = secrets_store.read_secret(current_app, endpoint.secret_ref)
    except Exception:
        key = ""
    if not key:
        return {}
    return {"X-TO-Signature": "sha256=" + _hmac.new(
        key.encode("utf-8"), body, hashlib.sha256).hexdigest()}


def _webhook_delivery_deadline() -> float:
    try:
        from . import settings as _settings
        return _webhook_deadline(_settings.get(
            "webhook_delivery_deadline_s", WEBHOOK_DEADLINE_DEFAULT_S))
    except Exception:
        return WEBHOOK_DEADLINE_DEFAULT_S


def _deliver_alarm_webhook(endpoint_id: str, alarm_id: str) -> None:
    """POST one system alarm to an explicitly subscribed endpoint."""
    from .alarms import alarm_json
    from .execution import WebhookEndpoint
    from .models import SystemAlarm
    endpoint = db.session.get(WebhookEndpoint, endpoint_id)
    alarm = db.session.get(SystemAlarm, alarm_id)
    if endpoint is None or not endpoint.enabled or alarm is None:
        return
    body = json.dumps({
        "event": "system.alarm",
        "alarm": alarm_json(alarm),
    }, sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": APPLICATION_JSON,
        "X-TO-Event": "system.alarm",
        "X-TO-Alarm": alarm.id,
    }
    headers.update(_webhook_signature_headers(endpoint, body))
    status = _post_with_deadline(endpoint.url, body, headers,
                                 _webhook_delivery_deadline())
    if status >= 400:
        raise DispatchError(
            f"alarm webhook {endpoint.name!r} returned HTTP {status}")
    record_audit("system", "webhook.delivered",
                 f"{endpoint.name}: system alarm {alarm.condition}")


def _enqueue_terminal_notifications() -> int:
    """Fan-out sweep: terminal or UNKNOWN executions whose webhook
    enqueue marker is unset get one outbox event per matching enabled
    endpoint, then notified_at — durable, so a crash between the state
    transition and this sweep retries instead of dropping the
    notification. Runs in the worker loop; covers transitions made by
    any process (reconciler, UI resolve, deadline sweep)."""
    due = Execution.query.filter(
        Execution.state.in_(_TERMINAL_STATES + [ExecutionState.UNKNOWN]),
        Execution.notified_at.is_(None),
    ).limit(50).all()
    if not due:
        return 0
    from .execution import WebhookEndpoint
    endpoints = WebhookEndpoint.query.filter_by(enabled=True).all()
    n = 0
    for ex in due:
        state_name = ex.state.value.lower()
        for ep in endpoints:
            if state_name not in ep.event_set():
                continue
            if not ep.project_allowed(ex.project_id):
                continue
            db.session.add(OutboxEvent(
                kind="webhook",
                payload_json=json.dumps({
                    "endpoint_id": ep.id,
                    "execution_id": ex.id})))
            n += 1
        ex.notified_at = utcnow()
    db.session.commit()
    return n


_TERMINAL_STATES = [
    ExecutionState.COMPLETED, ExecutionState.FAILED,
    ExecutionState.CANCELED,
]


def _release_reservations(ex: Execution, release_state: str) -> int:
    """Mark this execution's open reservations released — durable
    ownership ledger. Called on confirmed terminal transitions and on
    the connect-failure requeue (where the slot is honestly freed)."""
    rows = ResourceReservation.query.filter_by(
        execution_id=ex.id, released_at=None).all()
    for r in rows:
        r.released_at = utcnow()
        r.release_state = release_state
    return len(rows)


TERMINAL_RESERVATION_SWEEP_BATCH = 100
QUEUE_DEADLINE_SWEEP_BATCH = 100
STALE_EXECUTION_SWEEP_BATCH = 100


def _release_terminal_reservations(
        limit: int = TERMINAL_RESERVATION_SWEEP_BATCH) -> int:
    """Sweep: any reservation still open on a confirmed-terminal
    execution is released — capacity may only be freed by a terminal
    state, and this pass also repairs rows whose terminal transition
    predates the ledger. UNKNOWN is deliberately NOT terminal."""
    rows = (ResourceReservation.query
            .join(Execution,
                  ResourceReservation.execution_id == Execution.id)
            .filter(ResourceReservation.released_at.is_(None),
                    Execution.state.in_(_TERMINAL_STATES))
            .order_by(ResourceReservation.execution_id).limit(limit).all())
    for r in rows:
        r.released_at = utcnow()
        r.release_state = "terminal"
    if rows:
        db.session.commit()
    return len(rows)


def _expire_queue_deadlines(limit: int = QUEUE_DEADLINE_SWEEP_BATCH) -> int:
    """Queue deadline: a QUEUED execution past queue_deadline_at fails
    with an explicit reason — capacity starvation is surfaced, never
    an indefinite silent wait."""
    now = utcnow()
    due = Execution.query.filter(
        Execution.state == ExecutionState.QUEUED,
        Execution.queue_deadline_at.isnot(None),
        Execution.queue_deadline_at < now).order_by(
        Execution.queue_deadline_at).limit(limit).all()
    for ex in due:
        _fail(ex, "queue",
              f"queue deadline exceeded — still waiting "
              f"({ex.wait_reason or 'no eligible runner'}); "
              "increase runner capacity or queue_timeout_seconds",
              commit=False)
        record_audit("system", "execution.queue_deadline_expired",
                     ex.id)
    return len(due)


def reconcile_stale() -> int:
    """Restart reconciliation (A05/A06): executions whose lease/heartbeat
    expired while non-terminal become UNKNOWN — never re-dispatched."""
    now = utcnow()
    stale = Execution.query.filter(
        Execution.state.in_([
            ExecutionState.DISPATCHED, ExecutionState.PREPARING,
            ExecutionState.RUNNING, ExecutionState.COLLECTING,
            ExecutionState.NORMALIZING, ExecutionState.CANCEL_REQUESTED,
        ]),
        Execution.lease_expires_at.isnot(None),
        Execution.lease_expires_at < datetime_bound(now),
    ).order_by(Execution.lease_expires_at).limit(
        STALE_EXECUTION_SWEEP_BATCH).all()
    for ex in stale:
        # Abandoned collection-claim recovery: a collector that dies
        # after winning the CAS must not strand the execution forever.
        # Collection is idempotent now (conflict-tolerant insertion over
        # the uniqueness constraints), so a buildbot-transport execution
        # interrupted in COLLECTING/NORMALIZING/FINALIZING can safely be
        # re-driven — another worker re-claims it through the same CAS
        # and the replay inserts nothing twice. The restart count is
        # capped: repeated crashes mean corrupt input or a systematic
        # failure, and the honest terminal state is UNKNOWN, not an
        # infinite loop. Cancel requests survive the reset because the
        # claim predicate accepts CANCEL_REQUESTED.
        snap = ex.snapshot()
        restarts = int(snap.get("collect_restarts") or 0)
        collectish = ex.state in (ExecutionState.COLLECTING,
                                  ExecutionState.NORMALIZING,
                                  ExecutionState.FINALIZING)
        if collectish and restarts < 3 and                 snap.get("dispatch_transport") == "buildbot":
            snap["collect_restarts"] = restarts + 1
            ex.snapshot_json = json.dumps(snap)
            ex.state = (ExecutionState.CANCEL_REQUESTED
                        if ex.cancel_reason else ExecutionState.DISPATCHED)
            ex.lease_expires_at = utcnow() + timedelta(
                seconds=LEASE_SECONDS)
            record_audit(
                "system", "execution.collect_redriven",
                f"{ex.id}: collection interrupted after claim — "
                f"re-driving (restart {restarts + 1}/3); idempotent "
                "ingestion makes re-collection safe")
            db.session.commit()
            continue
        ex.state = ExecutionState.UNKNOWN
        ex.error_kind = "infrastructure"
        ex.error_text = (
            ex.error_text + " | lease expired; state uncertain "
            "(reconciled, not re-run)").strip(" |")[:2000]
        # Durable audit trail for ambiguous resolution (§18): every
        # UNKNOWN is attributable, never silent or auto-rerun. The whole
        # reconciliation mutation is still pending, so the compatibility
        # write's commit is the same transaction as the business change.
        record_audit("system", "execution.reconciled_unknown", ex.id)
    return len(stale)


# ---------- schedules & plan policies (§10) ----------

def _claim_schedule_fire(sched, now):
    """Atomically claim one schedule occurrence and expose its exact diff.

    The compare-and-set UPDATE bypasses the ORM unit-of-work snapshotter, so
    callers must pass the returned structured diff to their audit event rather
    than letting the compatibility writer infer a related execution row.
    """
    if sched.kind == "once":
        updates = {"enabled": False, "next_run_at": None}
    else:
        updates = {"next_run_at": now + timedelta(
            minutes=sched.interval_minutes or 60)}
    changes = {field: {"old": getattr(sched, field), "new": value}
               for field, value in updates.items()
               if getattr(sched, field) != value}
    try:
        claimed = db.session.query(Schedule).filter(
            Schedule.id == sched.id,
            Schedule.enabled.is_(True),
            Schedule.next_run_at == sched.next_run_at,
        ).update(updates, synchronize_session=False)
        return claimed, changes
    except OperationalError as exc:
        if not is_lock_contention_error(exc):
            raise
        db.session.rollback()
        return 0, {}


def _schedule_audit_context(sched, changes=None):
    return {"object_type": "schedule", "object_id": sched.id,
            "project_id": sched.project_id,
            "changes": changes or {}}


def _schedule_overdue_seconds(sched, now):
    if not sched.next_run_at:
        return 0.0
    next_run = sched.next_run_at
    if next_run.tzinfo is None:
        return max(0.0, (now.replace(tzinfo=None) - next_run)
                   .total_seconds())
    return max(0.0, (now - next_run).total_seconds())


def _misfire_skipped(sched, overdue_s, audit_context=None):
    if not (sched.kind == "interval"
            and sched.misfire_policy == "skip"
            and sched.interval_minutes
            and overdue_s > sched.interval_minutes * 60):
        return False
    record_audit(
        "system", "schedule.misfire_skipped",
        f"{sched.id}: overdue {int(overdue_s)}s > "
        f"interval {sched.interval_minutes}m — occurrence dropped "
        "(misfire_policy=skip)", **(audit_context or {}))
    db.session.commit()
    return True


def _overlap_skipped(sched, audit_context=None):
    if not (sched.kind == "interval"
            and sched.overlap_policy == "skip"):
        return False
    active = db.session.query(Execution).filter(
        Execution.schedule_id == sched.id,
        Execution.state.in_(_ACTIVE_STATES)).count()
    if not active:
        return False
    record_audit("system", "schedule.overlap_skipped",
                 f"{sched.id}: {active} active", **(audit_context or {}))
    db.session.commit()
    return True


def _fire_discovered_targets(sched, targets, default_binding, default_sha,
                             config, audit_context=None):
    fired = False
    for target in targets:
        item = db.session.get(DiscoveredItem,
                              target.get("source_item_id"))
        if item is None or item.project_id != sched.project_id:
            from .audit_foundation import write_audit_record
            write_audit_record("worker", "schedule.target_unavailable",
                               sched.id, **(audit_context or {}))
            continue
        binding = (db.session.get(GitBinding, target.get("binding_id"))
                   or default_binding)
        sha = binding.last_synced_sha if binding else default_sha
        create_execution(sched.created_by, None, binding=binding,
                         source_sha=sha, run_config=config,
                         schedule_id=sched.id,
                         trigger_origin="schedule", source_item=item,
                         commit=False)
        fired = True
    return fired


def _fire_schedule_target(sched, config, audit_context=None):
    binding = GitBinding.query.filter_by(project_id=sched.project_id).first()
    sha = binding.last_synced_sha if binding else ""
    targets = sched.targets()
    if targets:
        _fire_discovered_targets(sched, targets, binding, sha, config,
                                 audit_context)
        return
    if sched.target_type == "plan" and sched.plan_id:
        plan = db.session.get(Plan, sched.plan_id)
        if plan is None:
            raise DispatchError("scheduled plan no longer exists")
        queue_plan_executions(sched.created_by, plan, binding=binding,
                              source_sha=sha, schedule_id=sched.id,
                              trigger_origin="schedule", run_config=config,
                              commit=False)
        return
    if sched.target_type == "suite" and sched.suite_id:
        suite = db.session.get(Suite, sched.suite_id)
        if suite is None:
            raise DispatchError("scheduled suite no longer exists")
        create_execution(sched.created_by, suite, binding=binding,
                         source_sha=sha, run_config=config,
                         schedule_id=sched.id, trigger_origin="schedule",
                         commit=False)
        return
    raise DispatchError(f"invalid schedule target {sched.target_type!r}")


def _fire_claimed_schedule(sched, overdue_s, claim_changes, fired_at):
    audit_context = _schedule_audit_context(sched, claim_changes)
    db.session.refresh(sched)
    config = sched.run_config()
    if (_misfire_skipped(sched, overdue_s, audit_context)
            or _overlap_skipped(sched, audit_context)):
        return False
    _fire_schedule_target(sched, config, audit_context)
    fired_changes = dict(claim_changes)
    fired_changes["last_run_at"] = {"old": sched.last_run_at,
                                    "new": fired_at}
    sched.last_run_at = fired_at
    record_audit(sched.created_by, "schedule.fired", sched.id,
                 **_schedule_audit_context(sched, fired_changes))
    return True


SCHEDULE_FIRE_BATCH = 100


def fire_due_schedules(now=None) -> int:
    """Fire enabled schedules whose next_run_at has passed."""
    now = now or utcnow()
    due = Schedule.query.filter(
        Schedule.enabled.is_(True),
        Schedule.next_run_at.isnot(None),
        Schedule.next_run_at <= datetime_bound(now)).order_by(
        Schedule.next_run_at).limit(SCHEDULE_FIRE_BATCH).all()
    fired = 0
    for sched in due:
        overdue_s = _schedule_overdue_seconds(sched, now)
        claimed, claim_changes = _claim_schedule_fire(sched, now)
        if not claimed:
            db.session.rollback()
            continue
        try:
            if _fire_claimed_schedule(sched, overdue_s, claim_changes, now):
                fired += 1
        except Exception as exc:
            db.session.rollback()
            record_audit("system", "schedule.fire_failed",
                         f"{sched.id}: {type(exc).__name__}: {exc}",
                         **_schedule_audit_context(sched))
            db.session.commit()
        else:
            db.session.commit()
    return fired


def _plan_run_groups(pending_executions):
    """Group complete execution history only for currently actionable runs.

    Stop-on-failure acts exclusively on queued/dispatched siblings.  When no
    active sibling belongs to a plan run, historical executions are not even
    opened; previously every worker tick materialized the entire execution
    table merely to discover that there was nothing to enforce.
    """
    active_run_ids = []
    for execution in pending_executions:
        run_id = execution.snapshot().get("plan_run_id")
        if run_id and run_id not in active_run_ids:
            active_run_ids.append(run_id)
    if not active_run_ids:
        return {}
    filters = []
    for run_id in active_run_ids:
        escaped = run_id.replace("/", "//").replace("%", "/%").replace("_", "/_")
        filters.append(Execution.snapshot_json.like(
            f"%{escaped}%", escape="/"))
    runs = {}
    query = Execution.query.filter(db.or_(*filters))
    for execution in query.yield_per(200):
        run_id = execution.snapshot().get("plan_run_id")
        if run_id in active_run_ids:
            runs.setdefault(run_id, []).append(execution)
        else:
            db.session.expunge(execution)
    return runs


def _latest_plan_executions(executions):
    latest = {}
    for execution in executions:
        suite_id = execution.snapshot().get("suite_id")
        if suite_id not in latest or (
                execution.created_at and latest[suite_id].created_at
                and execution.created_at > latest[suite_id].created_at):
            latest[suite_id] = execution
    return latest


def _stop_order_threshold(latest, entries):
    stop_orders = []
    for suite_id, execution in latest.items():
        entry = entries.get(suite_id)
        if entry is None:
            continue
        config = json.loads(entry.config_json or "{}")
        if config.get("on_failure") == "stop" and \
                entry_state(execution) not in ("passed", "not-started"):
            stop_orders.append(entry.order)
    return min(stop_orders) if stop_orders else None


def _cancel_plan_sibling(sibling, threshold):
    before = {
        "state": sibling.state,
        "cancel_reason": sibling.cancel_reason,
        "outcome": sibling.outcome,
        "finished_at": sibling.finished_at,
    }
    finished_at = utcnow()
    cancel_reason = (f"plan stop-on-failure: entry order {threshold} "
                     "ended non-passed")
    updated = db.session.query(Execution).filter(
        Execution.id == sibling.id,
        Execution.state.in_([ExecutionState.QUEUED,
                             ExecutionState.DISPATCHED]),
    ).update({
        "state": ExecutionState.CANCELED,
        "cancel_reason": cancel_reason,
        "outcome": Outcome.INCOMPLETE,
        "finished_at": finished_at,
    }, synchronize_session=False)
    if not updated:
        return False
    if sibling.dispatch_id:
        try:
            BuildbotAdapter.from_settings().cancel(_bb_brid(sibling))
        except Exception:
            pass
    record_audit("system", "plan.stop_on_failure_cancel", sibling.id,
                 object_type="execution", object_id=sibling.id,
                 project_id=sibling.project_id,
                 changes={
                     "state": {"old": before["state"],
                               "new": ExecutionState.CANCELED},
                     "cancel_reason": {"old": before["cancel_reason"],
                                       "new": cancel_reason},
                     "outcome": {"old": before["outcome"],
                                 "new": Outcome.INCOMPLETE},
                     "finished_at": {"old": before["finished_at"],
                                     "new": finished_at},
                 })
    return True


def _enforce_plan_run(run_id, executions, pending):
    plan = db.session.get(Plan, executions[0].snapshot().get("plan_id") or "")
    if plan is None:
        return 0
    entries = {entry.suite_id: entry for entry in plan.entries}
    threshold = _stop_order_threshold(
        _latest_plan_executions(executions), entries)
    if threshold is None:
        return 0
    cancelled = 0
    for sibling in pending.values():
        snapshot = sibling.snapshot()
        if snapshot.get("plan_run_id") != run_id:
            continue
        entry = entries.get(snapshot.get("suite_id"))
        if entry is None or entry.order <= threshold:
            continue
        cancelled += _cancel_plan_sibling(sibling, threshold)
    return cancelled


def enforce_plan_policies() -> int:
    """Apply per-entry stop-on-failure policy to queued plan siblings."""
    pending_rows = Execution.query.filter(
        Execution.state.in_([ExecutionState.QUEUED,
                             ExecutionState.DISPATCHED]),
        Execution.snapshot_json.like('%"plan_run_id"%')).all()
    pending = {execution.id: execution for execution in pending_rows}
    runs = _plan_run_groups(pending_rows)
    if not runs:
        return 0
    cancelled = sum(_enforce_plan_run(run_id, executions, pending)
                    for run_id, executions in runs.items())
    if cancelled:
        db.session.commit()
    return cancelled


def _heartbeat_local_runners() -> int:
    """The flask worker IS the execution driver for every
    connection_mode=local runner on this instance — its own liveness
    is their availability signal (§6). Stamped while the loop lives;
    when it stops, the existing freshness window marks them ineligible.
    Heartbeat certifies driver liveness only — never KRE/credential
    availability, which separate checks own."""
    runners = Runner.query.filter_by(enabled=True,
                                     connection_mode="local").all()
    for r in runners:
        r.heartbeat_at = utcnow()
        r.health = "ok"
    if runners:
        db.session.commit()
    return len(runners)


def _resolve_unlaunched_cancels() -> int:
    """A cancel that lands while an execution is still QUEUED has no
    remote process to confirm — nothing ever launched, so the
    cancellation is already fact. Without this the row parks in
    CANCEL_REQUESTED forever: the dispatch boundary only
    audits-and-skips it, the buildbot reconciler only follows
    executions holding a brid, and a parent can never roll up while a
    child stays non-terminal.
    Boundary: an empty dispatch_id alone does NOT prove "never
    launched" — a cancel racing _assign_runner->_submit_buildbot
    leaves runner_id/bb_slot set while the buildrequest is still
    in flight. Only a row that provably never entered assignment
    (no runner, no slot, no brid, never started) may be resolved
    here; anything else is ambiguous and ages out to UNKNOWN via
    lease expiry — uncertainty is surfaced, never silently released."""
    n = 0
    for ex in Execution.query.filter(
            Execution.state == ExecutionState.CANCEL_REQUESTED,
            Execution.role != "parent",
            Execution.runner_id.is_(None),
            Execution.bb_slot.is_(None),
            db.or_(Execution.dispatch_id.is_(None),
                   Execution.dispatch_id == ""),
            Execution.started_at.is_(None)).all():
        ex.state = ExecutionState.CANCELED
        ex.outcome = Outcome.INCOMPLETE
        ex.finished_at = utcnow()
        record_audit("system", "execution.cancel_confirmed_unlaunched",
                     ex.id)
        db.session.commit()
        n += 1
    return n


def _redrive_cancels() -> int:
    """Re-issue buildrequest cancels for CANCEL_REQUESTED executions
    whose run is still live — request_cancel's call is best-effort and
    a transient orchestrator error must not strand the remote run for
    the full timeout_s. Idempotent: cancelling an already-complete or
    already-cancelled buildrequest is a no-op."""
    n = 0
    adapter = None
    for ex in Execution.query.filter(
            Execution.state == ExecutionState.CANCEL_REQUESTED,
            Execution.role != "parent",
            Execution.dispatch_id.like("bb:%")).all():
        if adapter is None:
            try:
                adapter = BuildbotAdapter.from_settings()
            except Exception:
                break
        try:
            br = adapter.buildrequest(_bb_brid(ex))
            if not br or br.get("complete"):
                continue
            adapter.cancel(_bb_brid(ex))
            n += 1
        except Exception:
            continue  # orchestrator unreachable — retry next cycle
    return n


def _redrive_queued_remote(limit: int = 10) -> int:
    """Capacity-blocked executions: their dispatch outbox event is
    consumed once — a lost capacity CAS or a no-runner tick must not
    strand them QUEUED forever. Each tick revisits QUEUED executions
    with no dispatch_id: assign->submit runs again only while
    dispatch_id is empty — assignment precedes submit, so QUEUED + no
    dispatch_id proves no run was ever started; _submit_buildbot
    additionally reconciles by execution-id property before forcing a
    new buildrequest.
    Fair ordering: oldest-first (created_at). A job that cannot fit
    now does not starve younger ones — the scan continues past it
    (bounded), and its wait_reason records exactly which gate blocks
    it."""
    n = 0
    for ex in Execution.query.filter(
            Execution.state == ExecutionState.QUEUED,
            Execution.role != "parent").order_by(
            Execution.created_at.asc()).limit(100):
        if n >= limit:
            break
        snap = ex.snapshot()
        if snap.get("seq_hold"):
            continue   # sequential collection member not yet released —
        # the parent collector tick clears the hold in entry order;
        # redriving it here would break the agreed sequential semantics.
        transport = snap.get("dispatch_transport")
        if transport == "buildbot" and not ex.dispatch_id:
            _buildbot_assign_and_submit(ex)
            if ex.state != ExecutionState.QUEUED:
                n += 1
    return n


def _process_due_time_monitor_safely() -> None:
    try:
        from .time_monitor import process_due_time_monitor
        process_due_time_monitor()
    except Exception:
        db.session.rollback()
        # Clock-source outages are recorded inside the monitor when possible;
        # a maintenance failure must never starve execution dispatch.


_last_operational_log_retention_monotonic = 0.0


def _process_operational_log_maintenance_safely() -> int:
    """Flush structured-output retries and run periodic log retention."""
    global _last_operational_log_retention_monotonic
    processed = 0
    try:
        from . import log_output
        processed += int(log_output.flush_buffer().get("forwarded", 0) or 0)
    except Exception:
        db.session.rollback()
        # Output delivery is durably buffered; a transient failure must not
        # starve dispatch and is retried on the next worker tick.
    now = time.monotonic()
    if now - _last_operational_log_retention_monotonic >= 300:
        _last_operational_log_retention_monotonic = now
        try:
            from .op_log_retention import run_retention_once
            summary = run_retention_once(trigger="scheduled")
            processed += int(summary.get("removed_rows", 0) or 0)
        except Exception:
            db.session.rollback()
            # Retention failure is alarmed by the retention engine and retried;
            # execution dispatch remains the worker's primary duty.
    return processed


def _process_due_audit_integrity_safely() -> None:
    try:
        from .audit_integrity import process_due_audit_integrity
        process_due_audit_integrity()
    except Exception:
        db.session.rollback()
        # Audit-chain maintenance is durable and retried on the next tick;
        # it must never starve execution dispatch.


def _process_due_alarms_safely() -> None:
    try:
        from .alarms import process_due_alarms
        process_due_alarms()
    except Exception:
        db.session.rollback()
        # Alarm evaluation is durable/periodic and must never starve dispatch.


def worker_once() -> int:
    # Maintenance gate: a settings restore in progress must not have
    # scheduled work, dispatches, or reconciliation run against the
    # partially-restored configuration.
    from flask import current_app
    from .backup import maintenance_active
    if maintenance_active(current_app._get_current_object()):
        return 0
    # Orchestrator reconciliation (§7) runs BEFORE the lease sweep: an
    # aborted run with a pending cancel request must resolve to
    # CANCELED from the coordinator's authoritative status — not to
    # UNKNOWN merely because the lease elapsed first in the same tick.
    # A finished run with no portal result is ambiguous -> UNKNOWN,
    # never a blind re-dispatch.
    n = 0
    if _buildbot_configured():
        try:
            n += reconcile_buildbot_runs()
        except Exception:
            pass  # orchestrator unreachable — retry next cycle
    # Probe completion processing must not depend on someone rendering
    # the infrastructure page: unattended/headless installs would never
    # leave "checking" and the dispatch gate would stay closed forever.
    # Cheap no-op when nothing is pending.
    try:
        from . import runner_readiness
        n += runner_readiness.poll_all_pending()
    except Exception:
        pass  # retry next cycle
    n += (reconcile_stale() + fire_due_schedules() + process_outbox()
          + enforce_plan_policies() + _resolve_unlaunched_cancels()
          + _redrive_cancels() + aggregate_parent_runs()
          + _release_terminal_reservations() + _expire_queue_deadlines()
          + _enqueue_terminal_notifications()
          + _heartbeat_local_runners() + _redrive_queued_remote())
    try:
        from .tm.copy_jobs import process_copy_jobs
        n += process_copy_jobs()
    except Exception:
        db.session.rollback()
        # Test Management copy jobs must not starve execution dispatch
    try:
        from .tm.document_jobs import process_document_jobs
        n += process_document_jobs()
    except Exception:
        db.session.rollback()
        # Test Management document jobs must not starve execution dispatch
    try:
        from .tm.storage_jobs import process_storage_migrations
        n += process_storage_migrations()
    except Exception:
        db.session.rollback()
        # Test Management storage migrations must not starve execution dispatch
    try:
        from .tm.xml_sessions import prune_xml_import_session_payloads_periodically
        prune_xml_import_session_payloads_periodically()
    except Exception:
        db.session.rollback()
    try:
        from .tm.intake_svc import process_automatic_result_intake
        n += process_automatic_result_intake()
    except Exception:
        db.session.rollback()
        # TM result intake must not starve execution dispatch; the next
        # worker tick retries from the durable intake/project-link state.
    try:
        from .tm.watch_svc import prune_expired_watch_entries_periodically
        prune_expired_watch_entries_periodically()
    except Exception:
        db.session.rollback()
        # MON retention is best-effort each tick and must not starve dispatch.
    try:
        from .tm.issue_svc import process_issue_sync
        n += process_issue_sync()
    except Exception:
        db.session.rollback()
    try:
        from .tm.ers_svc import process_requirement_source_sync
        n += process_requirement_source_sync()
    except Exception:
        db.session.rollback()
        # Requirement-source sync must not starve execution dispatch.
    try:
        from .reporting.scheduled import fire_due_report_schedules
        n += fire_due_report_schedules()
    except Exception:
        pass  # report generation must not starve execution dispatch
    try:
        from .reporting.rollup import refresh_report_rollups
        refresh_report_rollups()
    except Exception:
        db.session.rollback()
        # derived-data refresh must never starve execution dispatch;
        # the watermark only advances on success, so a failed batch is
        # retried next tick rather than silently skipped
    _process_due_audit_integrity_safely()
    n += _process_operational_log_maintenance_safely()
    _process_due_time_monitor_safely()
    _process_due_alarms_safely()
    return n


def worker_loop(interval: float = 2.0) -> None:
    while True:
        try:
            worker_once()
        except Exception:
            # A forever-loop service must not die from a transient
            # failure — demonstrably fatal before this guard: a
            # PostgreSQL restart escaped worker_once and killed the
            # process permanently in unmanaged (dev-mode) installs, and
            # even under systemd it meant restart churn plus lost tick
            # work. The cycle is abandoned; the next tick retries from
            # durable state. Session release still happens in finally.
            import logging
            logging.getLogger("testorchestrator.worker").exception(
                "worker cycle failed — continuing next tick")
        finally:
            # Release the session/transaction every cycle — a left-open
            # transaction holds the SQLite write lock and starves the
            # web app's request-time provisioning writes.
            db.session.remove()
        time.sleep(interval)


# ---------- Buildbot orchestration (docs/orchestration-replacement.md) -

def _bb_collection_dirs(ex: Execution):
    attempt_dir = (Path(current_app.instance_path)
                   / "remote-runs" / ex.id)
    return attempt_dir, attempt_dir / "Reports", attempt_dir / "logs"


def _bb_initial_cancel_requested(ex: Execution) -> bool:
    # Capture the cancel intent BEFORE the collection pipeline
    # transitions the row through COLLECTING/NORMALIZING/FINALIZING —
    # checking ex.state at the end would never see CANCEL_REQUESTED.
    # Refresh first: the reconcile query may have loaded this row
    # heartbeats before a concurrent request_cancel committed — the
    # identity-map object would otherwise classify a requested cancel
    # as an unrequested abort (live cell 45566a02).
    try:
        db.session.refresh(ex)
    except Exception:
        pass    # row gone — the capture below degrades honestly
    return (ex.state == ExecutionState.CANCEL_REQUESTED
            or bool(ex.cancel_reason))


def _bb_redactor(runtime):
    try:
        creds = _redact_values(runtime) if runtime else []
    except DispatchError:
        creds = []

    def _scrub(data: bytes) -> bytes:
        for value in creds:
            data = data.replace(value.encode("utf-8", "replace"),
                                b"***REDACTED***")
        return data

    return _scrub


def _materialize_buildbot_artifacts(ex: Execution, report_dir: Path,
                                    log_dir: Path, scrub,
                                    results_code: int) -> bool:
    # Attempt-stamped uploads: a buildrequest retried after worker
    # loss uploads per-build — the newest attempt dir is the terminal
    # one; earlier attempts stay preserved beside it.
    src_dir = buildbot_cfg.artifact_dir(ex.id)
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        if src_dir.is_dir():
            # DirectoryUpload extraction is filtered in current Buildbot,
            # but artifact roots can also come from older installs or local
            # operator intervention. Materialization is a trust boundary:
            # never follow a symlink whose resolved target leaves the
            # per-execution artifact root.
            src_root = src_dir.resolve()
            for item in src_dir.rglob("*"):
                if item.is_file():
                    resolved = item.resolve()
                    try:
                        resolved.relative_to(src_root)
                    except ValueError as exc:
                        raise ValueError(
                            f"artifact entry {item.relative_to(src_dir)} "
                            "escapes the artifact root") from exc
                    rel = item.relative_to(src_dir)
                    dest = report_dir.parent / rel if str(
                        rel).startswith("Reports") else report_dir / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(scrub(item.read_bytes()))
    except Exception as exc:
        _fail(ex, "infrastructure",
              f"buildbot run {ex.dispatch_id} ended "
              f"(results={results_code}) but artifact collection "
              f"failed: {exc}")
        return False
    return True


def _write_buildbot_invocation_record(ex: Execution,
                                      log_dir: Path) -> None:
    try:
        spec_path = buildbot_cfg.run_specs_dir() / f"{ex.id}.spec.json"
        if spec_path.is_file():
            spec = json.loads(spec_path.read_text())
            if spec.get("executable"):
                argv = [spec["executable"], *spec.get("args", [])]
                if spec.get("credential_wrapper") \
                        and spec.get("credential_file"):
                    argv = [*spec.get("credential_launch", []),
                            spec["credential_wrapper"],
                            spec["credential_file"], *argv]
                import shlex as _shlex
                (log_dir / "kre-invocation.log").write_text(
                    " ".join(_shlex.quote(str(a)) for a in argv) + "\n",
                    encoding="utf-8")
    except Exception:
        pass  # invocation record is best-effort evidence


def _write_buildbot_run_log(adapter: BuildbotAdapter, ex: Execution,
                            log_dir: Path, scrub) -> None:
    try:
        builds = adapter.builds_for_request(_bb_brid(ex))
        if builds:
            # The terminal attempt's log — retries (worker loss)
            # produce multiple builds under one buildrequest.
            (log_dir / KRE_REMOTE_RUN_LOG).write_bytes(scrub(
                adapter.run_log(builds[-1]["buildid"])
                .encode("utf-8", "replace")))
    except Exception:
        pass  # run log is best-effort evidence


def _claim_buildbot_collection(ex: Execution) -> bool:
    # Atomic collection claim: the scan in reconcile_buildbot_runs reads
    # DISPATCHED/CANCEL_REQUESTED rows, and two concurrent workers (or a
    # duplicated worker service) can scan the same row in the same tick
    # window. Only the worker whose compare-and-swap update actually
    # flips the state owns the collection — a blind transition lets both
    # proceed and every artifact/result is ingested twice (live evidence:
    # duplicate rows 30ms apart in identical order, scratch instance
    # 2026-12-02). The unique constraints on artifacts/test_results are
    # the second line of defense for crash-replay, not a substitute.
    claimed = Execution.query.filter(
        Execution.id == ex.id,
        Execution.state.in_([ExecutionState.DISPATCHED,
                             ExecutionState.CANCEL_REQUESTED])).update(
        {"state": ExecutionState.COLLECTING,
         "heartbeat_at": utcnow(),
         "lease_expires_at": utcnow() + timedelta(
             seconds=LEASE_SECONDS)},
        synchronize_session=False)
    db.session.commit()
    if not claimed:
        db.session.expire_all()
        return False  # another collector owns this execution
    ex.state = ExecutionState.COLLECTING
    return True


def _refresh_buildbot_cancel_request(ex: Execution,
                                     cancel_requested: bool) -> bool:
    # Cancel intent captured at pipeline start misses a cancel that lands
    # MID-collection: the pipeline's own transitions consume the
    # CANCEL_REQUESTED state. cancel_reason is durable, though — re-read
    # it fresh so a user cancel during collection still governs the
    # terminal state instead of being silently lost.
    try:
        db.session.expire(ex)
        ex_fresh = db.session.get(Execution, ex.id)
        if ex_fresh is not None and ex_fresh.cancel_reason:
            return True
    except Exception:
        pass    # fresh read is best-effort; the start-capture still holds
    return cancel_requested


def _mark_buildbot_cancelled(ex: Execution, results_code: int,
                             cancel_requested: bool) -> None:
    # CANCELLED — or ANY result after a cancel request: the user
    # intent was recorded and must govern the terminal state. This
    # holds even when passing junit arrives anyway (results_code
    # == 0): those results are post-cancel artifacts — typically a
    # buildbot auto-retry the cancel did not reach (live cell
    # 8fa43035, ISS-023) — and reporting them as PASSED would
    # silently discard the cancel. They stay collected as evidence;
    # the execution is never COMPLETED/PASSED.
    if cancel_requested:
        if "UNCONFIRMED" in (ex.cancel_reason or ""):
            ex.state = ExecutionState.FAILED
            ex.error_kind = "infrastructure"
            ex.error_text = (
                f"cancellation requested but remote process-tree "
                f"death was not confirmed (buildbot run "
                f"{ex.dispatch_id} ended results={results_code}) — "
                "manual verification required")
        else:
            ex.state = ExecutionState.CANCELED
            # A prior racing classification pass may already have
            # written the unrequested-abort text before the cancel
            # commit landed — never let a contradicting message
            # survive next to the user-intent terminal state.
            ex.error_kind = ""
            ex.error_text = ""
        ex.outcome = Outcome.INCOMPLETE
        return
    # Unrequested abort — worker loss/external stop are
    # indistinguishable to the portal; honest uncertainty,
    # never a mislabeled user cancellation.
    ex.state = ExecutionState.FAILED
    ex.error_kind = "infrastructure"
    ex.error_text = (
        f"buildbot run {ex.dispatch_id} ended CANCELLED "
        "without a recorded cancellation request — cause "
        "undetermined; any late evidence was collected")
    ex.outcome = Outcome.INCOMPLETE
    record_audit("system",
                 "execution.buildbot_aborted_unrequested", ex.id)


def _mark_buildbot_retry_blocked(ex: Execution, blocked: str) -> None:
    # The retry prep step REFUSED to launch: the prior attempt's
    # liveness could not be proven stopped, or the configured
    # retry policy rejected the attempt. The original run may
    # still be executing — UNKNOWN is the honest state: open
    # reservations stay held until an operator reconciles, never
    # a silent terminal label and never a freed slot.
    # Checked BEFORE the results branch: when the latest attempt
    # was blocked, any junit it carries is stale residue from the
    # interrupted original attempt — never a verdict of the
    # blocked retry.
    ex.state = ExecutionState.UNKNOWN
    ex.error_kind = "infrastructure"
    ex.error_text = (blocked + " — automatic relaunch blocked; "
                     "resource claims retained pending operator "
                     "reconciliation")
    ex.outcome = Outcome.INCOMPLETE
    record_audit("system", "execution.retry_blocked",
                 f"{ex.id}: {blocked}")


def _exception_failure_text(adapter: BuildbotAdapter,
                            ex: Execution) -> str:
    tail = ""
    try:
        builds = adapter.builds_for_request(_bb_brid(ex))
        if builds:
            tail = adapter.run_log(builds[0]["buildid"]).strip()[-300:]
    except Exception:
        pass
    return (f"buildbot run {ex.dispatch_id} ended EXCEPTION — the "
            f"test executable did not run"
            + (f": {tail}" if tail else ""))


def _kre_failure_detail(results_code: int, report_dir: Path,
                        log_dir: Path):
    # KRE failure kinds come from the run log (license,
    # config, infrastructure) — a bare results=FAILURE
    # alone is not an actionable classification. SSH runs
    # capture the remote output as a run.out artifact
    # instead of a worker step log; both sources are
    # combined because each truncation window can lose a
    # marker the other still holds.
    parts = []
    for cand in (log_dir / KRE_REMOTE_RUN_LOG,
                 report_dir / "run.out"):
        try:
            parts.append(cand.read_text(errors="replace")[-4000:])
        except OSError:
            continue
    tail = "\n".join(parts)

    class _R:  # classify_error reads .canceled/.timed_out/.exit_status
        canceled = False
        timed_out = False
        exit_status = results_code

    kind = kre_adapter.classify_error(_R(), tail)
    if not kind:
        return None, ""
    detail = f" — KRE reported a {kind} error"
    if "kre_cred_exec:" in (tail or ""):
        # The credential resolver's own message is the
        # precise cause — surface it, not the generic
        # kind alone.
        for line in (tail or "").splitlines():
            if "kre_cred_exec:" in line:
                detail = " — " + line.strip()[:200]
                break
    return kind, detail


def _framework_failure_log(rt0, report_dir: Path, log_dir: Path):
    _fw = (robotfw if (rt0.runtime_kind or "")
           == robotfw.KIND else pytestfw)
    for cand in (report_dir / "run.out",
                 log_dir / KRE_REMOTE_RUN_LOG,
                 report_dir / "Reports" / "output.xml"):
        try:
            label = _fw.classify_log(cand.read_text(errors="replace"))
        except OSError:
            continue
        if label:
            return _fw, label
    return _fw, ""


def _framework_exit_failure(_fw, report_dir: Path):
    # SSH runs drop an exit_code artifact — the recorded
    # rc sharpens the classification (e.g. 251
    # informational, 253 user stop, 252 invalid data).
    for cand in (report_dir / "exit_code",
                 report_dir / "Reports" / "exit_code"):
        try:
            rc = int(cand.read_text().strip())
        except (OSError, ValueError):
            continue
        sev, label = _fw.classify_exit(rc)
        error_kind = None
        if sev in ("config", "interrupted", "internal"):
            error_kind = ("execution" if sev == "interrupted"
                          else "infrastructure")
        return error_kind, f"exit {rc}: {label}"
    return None, ""


def _robot_pytest_failure_detail(rt0, report_dir: Path,
                                 log_dir: Path):
    # Robot/pytest write xunit only on a valid execution —
    # classify the console log so invalid data / missing
    # libraries / interruptions are named, not lumped
    # into "no result data".
    _fw, label = _framework_failure_log(rt0, report_dir, log_dir)
    if label:
        return None, f" ({label})"
    error_kind, label = _framework_exit_failure(_fw, report_dir)
    return error_kind, f" ({label})" if label else ""


def _failure_error_detail(adapter: BuildbotAdapter, ex: Execution,
                          rt0, results_code: int, report_dir: Path,
                          log_dir: Path):
    if results_code == 4:
        return "infrastructure", _exception_failure_text(adapter, ex)
    error_kind = "execution"
    detail = ""
    if rt0 is not None and (rt0.runtime_kind or "kre") == "kre":
        kind, detail = _kre_failure_detail(results_code, report_dir, log_dir)
        if kind:
            error_kind = kind
    elif rt0 is not None and (rt0.runtime_kind or "") in (
            robotfw.KIND, pytestfw.KIND):
        kind, detail = _robot_pytest_failure_detail(
            rt0, report_dir, log_dir)
        if kind:
            error_kind = kind
    return error_kind, (f"buildbot run {ex.dispatch_id} ended "
                        f"results={results_code} with no result "
                        f"data{detail}")


def _confirm_ssh_remote_death(ex: Execution) -> None:
    # Agentless-SSH runs detach via setsid: a timed-out or failed
    # dispatcher leaves the remote process group running (license
    # still held) unless the portal kills it directly. Terminal
    # failure must confirm remote death — returns None for non-SSH
    # executions (no spec file), True when nothing survived.
    ssh_kill = _ssh_remote_cancel(ex)
    if ssh_kill is True:
        ex.error_text = ((ex.error_text or "")
                         + " [ssh remote group terminated]")
    elif ssh_kill is False:
        ex.error_text = ((ex.error_text or "")
                         + " [ssh remote kill UNCONFIRMED]")


def _mark_buildbot_failure(adapter: BuildbotAdapter, ex: Execution,
                           rt0, results_code: int, report_dir: Path,
                           log_dir: Path) -> None:
    ex.state = ExecutionState.FAILED
    # EXCEPTION (4) = the step never ran the test binary — an
    # infrastructure/config failure (missing executable, worker
    # error), not a test verdict. The step log carries the cause.
    ex.error_kind, ex.error_text = _failure_error_detail(
        adapter, ex, rt0, results_code, report_dir, log_dir)
    _confirm_ssh_remote_death(ex)


def _finalize_buildbot_execution(adapter: BuildbotAdapter,
                                 ex: Execution, rt0,
                                 results_code: int,
                                 cancel_requested: bool,
                                 has_results: bool,
                                 report_dir: Path,
                                 log_dir: Path) -> None:
    if results_code == 6 or cancel_requested:
        _mark_buildbot_cancelled(ex, results_code, cancel_requested)
    elif (blocked := _retry_blocked_line(adapter, ex)) is not None:
        _mark_buildbot_retry_blocked(ex, blocked)
    elif results_code == 0 or has_results:
        # A failed build with real junit is failed TESTS — the
        # normalized outcome carries the verdict, not the step status.
        ex.state = ExecutionState.COMPLETED
    else:
        _mark_buildbot_failure(adapter, ex, rt0, results_code,
                               report_dir, log_dir)


def _collect_buildbot(adapter: BuildbotAdapter, ex: Execution,
                      results_code: int) -> None:
    """Terminal buildrequest -> materialize master-side uploaded
    artifacts into the portal collection dir and run the SAME
    collect/normalize/finalize pipeline — parallel to _collect_remote.
    Artifacts land at <buildbot_home>/artifacts/<exec_id> via the
    builder's DirectoryUpload step; the step log comes over the
    localhost API."""
    attempt_dir, report_dir, log_dir = _bb_collection_dirs(ex)
    cancel_requested = _bb_initial_cancel_requested(ex)
    rt0 = db.session.get(RuntimeConnection, ex.runtime_id)
    scrub = _bb_redactor(rt0)
    if not _materialize_buildbot_artifacts(
            ex, report_dir, log_dir, scrub, results_code):
        return
    _write_buildbot_invocation_record(ex, log_dir)
    _write_buildbot_run_log(adapter, ex, log_dir, scrub)
    ex.workspace_path = str(attempt_dir)
    ex.report_dir = str(report_dir)
    ex.exit_status = 0 if results_code == 0 else 1
    ex.finished_at = utcnow()
    if not _claim_buildbot_collection(ex):
        return
    _collect(ex, report_dir, log_dir, results_code)
    _touch_collection_lease(ex)
    _transition(ex, ExecutionState.NORMALIZING)
    _normalize(ex)
    _touch_collection_lease(ex)
    _transition(ex, ExecutionState.FINALIZING)
    _sync_git(ex)
    buildbot_cfg.clear_staging(ex.id)
    has_results = bool(TestResult.query.filter_by(
        execution_id=ex.id).first())
    cancel_requested = _refresh_buildbot_cancel_request(
        ex, cancel_requested)
    _finalize_buildbot_execution(
        adapter, ex, rt0, results_code, cancel_requested,
        has_results, report_dir, log_dir)
    db.session.commit()

def _retry_blocked_line(adapter: BuildbotAdapter,
                        ex: Execution) -> "str | None":
    """TO_RETRY_BLOCKED marker from the LATEST attempt's prep step, or
    None when absent/unfetchable. A resubmitted buildrequest whose
    prep refuses (unresolvable prior attempt, retry policy exceeded)
    fails the build before the exec step — the marker is the only
    signal distinguishing a deliberate safety block from an ordinary
    run failure."""
    try:
        builds = adapter.builds_for_request(_bb_brid(ex))
    except Exception:
        return None
    if not builds:
        return None
    try:
        log = adapter.run_log(builds[-1]["buildid"],
                              step_names=("prep", "prep_1"))
    except Exception:
        return None
    for line in (log or "").splitlines():
        # Buildbot stdio prefixes each line with a channel char
        # ('o'/'e' output, 'h' header). Header lines echo the prep
        # SCRIPT itself — which embeds "TO_RETRY_BLOCKED" in its echo
        # statements — so a bare substring check false-positives on
        # every failure. The marker is only real when it starts an
        # emitted output line.
        body = line[1:] if line[:1] in "oehi" else line
        if body.startswith("TO_RETRY_BLOCKED:"):
            return body.strip()[:400]
    return None


def _record_buildbot_attempts(adapter: BuildbotAdapter,
                              ex: Execution) -> None:
    """Track every Buildbot build spawned under this execution's
    buildrequest in the snapshot. Buildbot resubmits a buildrequest
    automatically after worker loss (RETRY): each new build is a
    DISTINCT attempt with its own pidfile/workspace/artifact dir —
    recorded here so provenance survives and a retry can never be
    mistaken for the original run."""
    builds = adapter.builds_for_request(_bb_brid(ex))
    if not builds:
        return
    snap = ex.snapshot()
    attempts = snap.setdefault("bb_attempts", [])
    retry_attempts = []
    for b in sorted(builds, key=lambda x: x.get("number", 0)):
        entry = next(
            (a for a in attempts
             if a.get("buildid") == b.get("buildid")), None)
        if entry is None:
            entry = {"buildid": b.get("buildid"),
                     "number": b.get("number"),
                     "started_at": b.get("started_at"),
                     "builderid": b.get("builderid"),
                     "workerid": b.get("workerid")}
            attempts.append(entry)
            if b.get("number") and len(attempts) > 1:
                retry_attempts.append((b.get("number"), b.get("buildid")))
        entry["complete"] = bool(b.get("complete"))
        if b.get("complete"):
            entry["results"] = b.get("results")
            entry["complete_at"] = b.get("complete_at")
    ex.snapshot_json = json.dumps(snap)
    audit_rows = [
        record_audit(
            "system", "execution.buildbot_retry_attempt",
            f"{ex.id}: attempt build #{number} "
            f"(buildid {buildid}) started under "
            "the same buildrequest — prior attempt "
            "interrupted (worker loss)", commit=False)
        for number, buildid in retry_attempts]
    if audit_rows:
        commit_audit_records(audit_rows)


def _reconcile_buildbot_execution(adapter, ex) -> bool:
    try:
        br = adapter.buildrequest(_bb_brid(ex))
    except Exception:
        return False    # transient — lease expiry bounds the ambiguity
    if not br:
        return False
    try:
        _record_buildbot_attempts(adapter, ex)
    except Exception:
        pass    # attempt audit is best-effort, never blocks reconcile
    if not br.get("complete"):
        ex.lease_expires_at = utcnow() + timedelta(
            seconds=LEASE_SECONDS)
        db.session.commit()
        return False
    _collect_buildbot(adapter, ex, int(br.get("results") or 0))
    return True


def _refresh_buildbot_worker_liveness(adapter) -> None:
    # Runner liveness from the worker registry: a registered-but-
    # unconnected worker is distinguishable from an unreachable SSH
    # host (different mechanism, different UI state).
    if adapter is None:
        return
    try:
        online = {w.get("name") for w in adapter.workers()
                  if w.get("connected_to")}
        for r in Runner.query.filter(
                Runner.target_type == "buildbot-worker",
                Runner.enabled.is_(True)).all():
            live = r.bb_worker_name in online
            r.health = "ok" if live else "unreachable"
            if live:
                r.heartbeat_at = utcnow()
        db.session.commit()
    except Exception:
        pass


def reconcile_buildbot_runs() -> int:
    """Poll DISPATCHED buildbot executions (parallel to
    the orchestrator reconcile): finished-without-result -> UNKNOWN is NOT
    reachable here — a completed buildrequest always maps to a real
    terminal transition; unrequested CANCELLED stays honest. Live
    buildrequests renew the lease."""
    adapter = None
    fixed = 0
    for ex in Execution.query.filter(
            Execution.state.in_([ExecutionState.DISPATCHED,
                                 ExecutionState.CANCEL_REQUESTED])).all():
        if ex.snapshot().get("dispatch_transport") != "buildbot" \
                or not ex.dispatch_id:
            continue
        adapter = adapter or BuildbotAdapter.from_settings()
        fixed += int(_reconcile_buildbot_execution(adapter, ex))
    _refresh_buildbot_worker_liveness(adapter)
    _sweep_stale_staging()
    try:
        from .authoring import cleanup_abandoned
        cleanup_abandoned()   # only user-abandoned drafts; audit already recorded
    except Exception:
        pass    # janitorial — never blocks reconciliation
    return fixed


def _staging_execution_ids(names):
    eids = set()
    for n in names:
        for suf in (".tar.tmp", ".tar", ".cred"):
            if n.name.endswith(suf):
                eids.add(n.name[:-len(suf)])
                break
    return eids


def _remove_stale_tmp_uploads(names):
    removed = 0
    for n in names:
        if not n.name.endswith(".tar.tmp"):
            continue
        try:
            if n.stat().st_mtime < time.time() - 3600:
                n.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def _sweep_stale_staging() -> int:
    """Staging-dir GC: staged tars/credentials whose execution is
    already terminal (pre-dispatch _fail paths, crashed confirms) have
    no consumer left. Live runs are never touched — the SSH dispatcher
    still reads its tar while DISPATCHED, and QUEUED retries re-stage.
    A .tar.tmp only counts as orphan once it outlives a write window."""
    sd = buildbot_cfg.staging_dir()
    try:
        names = list(sd.iterdir())
    except OSError:
        return 0
    if not names:
        return 0
    eids = _staging_execution_ids(names)
    terminal = {row[0] for row in db.session.query(Execution.id).filter(
        Execution.id.in_(eids),
        Execution.state.in_(_TERMINAL_STATES))}
    removed = 0
    for eid in terminal:
        buildbot_cfg.clear_staging(eid)
        removed += 1
    return removed + _remove_stale_tmp_uploads(names)
