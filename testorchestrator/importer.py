"""Repository-result import — detection, parsing, dedup, commit.

Pipeline (framework-independent; katalon is the first registered
parser):
    staging checkout -> detect_run_dirs -> parse_run_dir
    -> fingerprint -> classify (new|duplicate|supplement|ambiguous)
    -> preview (ImportSession/ImportCandidate bookkeeping only)
    -> confirm (transactional recheck + insert/supplement/link)

Dedup contract: execution.uuid exact match OR identical content_hash
= confirmed duplicate; same suite+timestamp but differing case set =
ambiguous (review); a different timestamp is a different run, even
with identical outcomes. Filenames, commits, case names, and totals
alone are never identity.
"""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.exc import IntegrityError

from . import git_backend, results as results_mod
from .execution import (Artifact, Execution, ExecutionState,
                        GitBinding, ImportCandidate, ImportSession,
                        Outcome, Project, Suite, TestResult, utcnow)
from .extensions import db
from .repo_paths import canonical_repo_path, repo_rel_posix
from .results import ParsedRun, parse_junit

EXECUTION_UUID = 'execution.uuid'

PARSER_VERSION = "kre-junit/1"

# Input limits — unsafe/hostile trees are bounded, never trusted.
MAX_DIRS_SCANNED = 20_000
MAX_FILES_PER_RUN = 2_000
MAX_RUN_BYTES = 512 << 20          # per run dir
MAX_XML_BYTES = 64 << 20           # per junit candidate file
MAX_CANDIDATES = 500
STAGING_MAX_AGE_S = 7 * 24 * 3600  # orphaned staging dirs cleaned lazily


def _within_directory(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class ImportFailure(RuntimeError):
    """User-facing import failure — actionable message."""


# ---------- detection + parsing ----------

@dataclass
class ParsedImport:
    run_dir: Path                      # first/primary dir
    rel_dir: str                       # relative to the selected root
    junit_files: list = field(default_factory=list)
    # every evidence file: (absolute src, rel path under the scan root)
    files: list = field(default_factory=list)
    run_dirs: list = field(default_factory=list)
    cases: list = field(default_factory=list)
    suite_keys: list = field(default_factory=list)   # (id|name, timestamp)
    timestamps: list = field(default_factory=list)
    run_uuid: str = ""
    framework: str = "unknown"          # producer hint; serialization is junit
    properties: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    malformed: bool = False
    unsupported: bool = False

    @property
    def case_count(self) -> int:
        return len(self.cases)


def _looks_junit(path: Path) -> ParsedRun | None:
    if path.stat().st_size > MAX_XML_BYTES:
        return None
    try:
        return parse_junit(path)
    except Exception:
        return None


def _iter_tree(root: Path):
    """Yield (dir, files) without following symlinks or hidden dirs."""
    import os
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        scanned += 1
        if scanned > MAX_DIRS_SCANNED:
            raise ImportFailure(
                f"scan limit exceeded ({MAX_DIRS_SCANNED} dirs) — "
                "select a narrower result directory")
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".")
                       and not (Path(dirpath) / d).is_symlink()]
        yield Path(dirpath), filenames


def detect_run_dirs(root: Path) -> tuple[list[Path], list[str]]:
    """A run dir = a directory containing ≥1 parseable JUnit XML.
    Katalon names it JUnit_Report.xml; generic junit accepted."""
    run_dirs, notes = [], []
    for dirpath, filenames in _iter_tree(root):
        xmls = [f for f in filenames if f.lower().endswith(".xml")]
        if not xmls:
            continue
        hit = False
        preferred = [f for f in xmls if f == "JUnit_Report.xml"]
        for name in preferred + [f for f in xmls
                                 if f not in preferred][:20]:
            if _looks_junit(dirpath / name):
                hit = True
                break
        if hit:
            run_dirs.append(dirpath)
            if len(run_dirs) > MAX_CANDIDATES:
                raise ImportFailure(
                    f"too many run dirs (>{MAX_CANDIDATES}) — "
                    "select a narrower result directory")
    return sorted(run_dirs), notes


def _read_properties(run_dir: Path, warnings: list) -> dict:
    props = {}
    for name in ("execution.properties",):
        p = run_dir / name
        if not p.is_file():
            continue
        try:
            for line in p.read_text(
                    encoding="utf-8", errors="replace").splitlines():
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if key and not key.startswith("#"):
                    props[key] = value.strip()
        except OSError:
            warnings.append(f"{name}: unreadable")
    return props


def _add_junit_evidence(pi, f, parsed):
    pi.junit_files.append((f, parsed))
    for s in parsed.suites:
        pi.suite_keys.append(
            (s["id"] or s["name"], s["timestamp"]))
        if s["timestamp"]:
            pi.timestamps.append(s["timestamp"])
    pi.cases.extend(parsed.cases)
    if parsed.discrepant:
        pi.warnings.append(
            f"{f.name}: producer totals disagree with "
            "case count (recorded honestly)")


def _scan_run_dir_files(pi, run_dir, scan_root):
    total = 0
    nfiles = 0
    for f in sorted(run_dir.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        nfiles += 1
        total += f.stat().st_size
        if nfiles > MAX_FILES_PER_RUN or total > MAX_RUN_BYTES:
            pi.warnings.append("run dir exceeds limits — evidence "
                               "truncated")
            break
        try:
            pi.files.append((f, repo_rel_posix(f, scan_root)))
        except ValueError:
            continue
        if f.suffix.lower() == ".xml" and f.parent == run_dir:
            parsed = _looks_junit(f)
            if parsed is not None:
                _add_junit_evidence(pi, f, parsed)


def _apply_producer_markers(pi, run_dir):
    # producer-framework markers: KRE writes execution.uuid,
    # execution.properties and names its report JUnit_Report.xml.
    # A bare junit file proves the FORMAT, not the framework.
    kre_markers = (run_dir / EXECUTION_UUID).is_file() \
        or (run_dir / "execution.properties").is_file() \
        or (run_dir / "tsc_id.txt").is_file() \
        or (run_dir / "testCaseBinding").is_file() \
        or any(f.name == "JUnit_Report.xml" for f, _p in pi.junit_files)
    pi.framework = "katalon" if kre_markers else "unknown"
    uuid_file = run_dir / EXECUTION_UUID
    if uuid_file.is_file():
        try:
            pi.run_uuid = uuid_file.read_text().strip()[:64]
        except OSError:
            pi.warnings.append("execution.uuid unreadable")
    if not pi.run_uuid:
        pi.warnings.append("no execution.uuid — dedup relies on "
                           "content fingerprint")


def parse_run_dir(run_dir: Path, rel_dir: str,
                  scan_root: Path = None) -> ParsedImport:
    """Parse one detected run dir into the common import model."""
    scan_root = scan_root or run_dir
    pi = ParsedImport(run_dir=run_dir, rel_dir=rel_dir)
    pi.run_dirs = [run_dir]
    _scan_run_dir_files(pi, run_dir, scan_root)
    _apply_producer_markers(pi, run_dir)
    pi.properties = _read_properties(run_dir, pi.warnings)
    if not pi.junit_files:
        pi.unsupported = True
        pi.warnings.append("no parseable JUnit XML — HTML/CSV alone "
                           "cannot reconstruct an execution")
    return pi


# ---------- fingerprints ----------

def content_fingerprint(suite_keys, timestamps, cases, totals) -> str:
    """Canonical run fingerprint — identical report content hashes
    identically wherever it was produced (live collect or import)."""
    canon = {
        "suites": sorted(set(suite_keys)),
        "ts": sorted(set(timestamps)),
        "cases": [[c.classname, c.name, c.status,
                   round(c.duration_s or 0, 3)] for c in cases],
        "totals": totals,
    }
    return hashlib.sha256(
        json.dumps(canon, sort_keys=True).encode()).hexdigest()


def fingerprint(pi: ParsedImport) -> tuple[str, str]:
    totals = sum(p.producer_tests for _f, p in pi.junit_files)
    return pi.run_uuid, content_fingerprint(
        pi.suite_keys, pi.timestamps, pi.cases, totals)


def _live_run_uuid(report_dir: Path) -> str:
    uuid_f = report_dir / EXECUTION_UUID
    if not uuid_f.is_file():
        return ""
    try:
        return uuid_f.read_text().strip()[:64]
    except OSError:
        return ""


def _live_junit_evidence(ex: Execution, report_dir: Path):
    suite_keys, timestamps, cases, totals = [], [], [], 0
    for art in Artifact.query.filter_by(execution_id=ex.id,
                                        kind="junit"):
        f = report_dir / art.rel_path
        if not f.is_file():
            continue
        parsed = _looks_junit(f)
        if parsed is None:
            continue
        for s in parsed.suites:
            suite_keys.append((s["id"] or s["name"], s["timestamp"]))
            if s["timestamp"]:
                timestamps.append(s["timestamp"])
        cases.extend(parsed.cases)
        totals += parsed.producer_tests
    return suite_keys, timestamps, cases, totals


def _stamp_live_run_uuid(ex: Execution, run_uuid: str) -> None:
    if not run_uuid or ex.run_uuid:
        return
    # unique-index guard — another row may already claim the uuid
    clash = Execution.query.filter(
        Execution.project_id == ex.project_id,
        Execution.run_uuid == run_uuid,
        Execution.id != ex.id).first()
    if clash is None:
        ex.run_uuid = run_uuid


def fingerprint_live(ex: Execution) -> tuple[str, str]:
    """Fingerprint an existing execution from its stored report dir —
    lazily computed for rows that predate fingerprint stamping.

    The computed values are PERSISTED on the row (content_hash,
    suite_keys_json, and run_uuid when it doesn't collide with the
    project-unique index) so the lazy cost is paid once, not on every
    import. A row with no readable evidence is stamped
    suite_keys_json='[]' so it is not re-scanned on later imports.
    Persisting run_uuid is skipped when another execution in the
    project already claims that uuid — the unique index makes that an
    IntegrityError waiting to happen; content_hash is evidence, not
    identity, so stamping it is always safe."""
    if ex.suite_keys_json is not None and (
            ex.run_uuid or ex.content_hash):
        return ex.run_uuid, ex.content_hash
    if ex.suite_keys_json is not None:
        # fingerprinted before but nothing was readable — don't rescan
        return ex.run_uuid or "", ex.content_hash or ""
    report_dir = Path(ex.report_dir or "")
    if not report_dir.is_dir():
        ex.suite_keys_json = "[]"
        return "", ""
    run_uuid = _live_run_uuid(report_dir)
    suite_keys, timestamps, cases, totals = _live_junit_evidence(
        ex, report_dir)
    ex.suite_keys_json = json.dumps(sorted({tuple(k) for k in
                                          suite_keys}))
    if not cases:
        return run_uuid, ""
    chash = content_fingerprint(suite_keys, timestamps, cases, totals)
    ex.content_hash = ex.content_hash or chash
    _stamp_live_run_uuid(ex, run_uuid)
    return ex.run_uuid or run_uuid, ex.content_hash


def _parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        ts = value.replace("Z", "+00:00")
        return datetime.fromisoformat(ts)
    except ValueError:
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=timezone.utc)
        except ValueError:
            return None


# ---------- classification (dedup) ----------

DECISION_NEW = "new"
DECISION_DUPLICATE = "duplicate"
DECISION_SUPPLEMENT = "supplement"
DECISION_AMBIGUOUS = "ambiguous"
DECISION_UNSUPPORTED = "unsupported"
DECISION_MALFORMED = "malformed"


def _import_multiset(pi: ParsedImport) -> set:
    return {(c.classname, c.name, c.status,
             round(c.duration_s or 0, 3)) for c in pi.cases}


def _stored_multiset(ex: Execution) -> set:
    return {(r.classname or "", r.case_name or r.case_ref,
             r.status.value, round(r.duration_s or 0, 3))
            for r in ex.results}


def _keyed(tuples) -> dict:
    """(classname,name) -> sorted [(status,duration), ...] — one entry
    per attempt, so retried cases keep their per-attempt values."""
    out = {}
    for cls, name, status, dur in tuples:
        out.setdefault((cls, name), []).append((status, dur))
    return {k: sorted(v) for k, v in out.items()}


def _content_relation(pi: ParsedImport, ex: Execution) -> str:
    """'equal' | 'subset' | 'additive' | 'conflict'.

    A same-uuid import and a stored execution are partial views of one
    producer run. CONFLICT requires an actual contradiction — the same
    case+attempt position with a different outcome — not merely a
    different subset (a later-arriving suite adds NEW case keys)."""
    have = _keyed(_stored_multiset(ex))
    want = _keyed(_import_multiset(pi))
    for key in set(have) & set(want):
        if have[key] != want[key]:
            return "conflict"
    extra = set(want) - set(have)
    missing = set(have) - set(want)
    if extra:
        return "additive"           # import brings unseen cases
    if missing:
        return "subset"             # import is a partial copy
    return "equal"


def _same_uuid_decision(pi: ParsedImport, ex: Execution,
                        warnings: list) -> tuple[str, str, list]:
    """Decision for an import whose run_uuid equals the stored
    execution's — same producer run, so only the content relation
    decides how it is reconciled."""
    rel = _content_relation(pi, ex)
    if rel == "conflict":
        return (DECISION_AMBIGUOUS, ex.id, warnings + [
            "same execution.uuid but conflicting results — "
            "review required; the producer run id cannot "
            "identify two different executions"])
    if rel == "additive":
        return (DECISION_SUPPLEMENT, ex.id, warnings + [
            "same execution.uuid with additional content "
            "(e.g. a suite that arrived later) — supplements "
            "missing cases and evidence only"])
    # equal/subset → duplicate or fill missing fields/evidence
    missing = []
    if ex.finished_at is None and _parse_ts(
            max(pi.timestamps) if pi.timestamps else ""):
        missing.append("finished_at")
    exact_dir = Path(ex.report_dir or "")
    if exact_dir.is_dir():
        stored_sha = {a.sha256 for a in Artifact.query.filter_by(
            execution_id=ex.id)}
        unseen = len({results_mod.sha256_file(p)
                      for p, _rel in pi.files} - stored_sha)
        if unseen:
            missing.append(f"{unseen} artifact(s)")
    if missing:
        return (DECISION_SUPPLEMENT, ex.id, warnings + [
            f"same run already recorded — can fill: "
            f"{', '.join(missing)}"])
    return (DECISION_DUPLICATE, ex.id, warnings + [
        "identical run already in history"])


def _content_match_decision(pi: ParsedImport, ex: Execution,
                            warnings: list) -> tuple[str, str, list]:
    """Decision for an identical content fingerprint where uuid is
    unknown on at least one side."""
    if pi.timestamps:
        # identical report incl. timestamps → the same run's data,
        # wherever it was produced or copied to
        return (DECISION_DUPLICATE, ex.id, warnings + [
            "identical content fingerprint already in history"])
    return (DECISION_AMBIGUOUS, ex.id, warnings + [
        "identical result content but no execution.uuid and "
        "no timestamps — cannot prove same run; review "
        "required"])


def _residual_execution_match(ex, pi, chash, suite_ts, warnings):
    eu, eh = fingerprint_live(ex)
    if pi.run_uuid and eu:
        if pi.run_uuid == eu:
            return _same_uuid_decision(pi, ex, warnings), True
        return None, True                  # producer: different runs
    if chash and eh and chash == eh:
        return _content_match_decision(pi, ex, warnings), True
    ex_keys = ex.suite_keys()
    countable = bool(eu or eh or ex_keys)
    if ex_keys and suite_ts \
            and (suite_ts <= set(ex_keys)
                 or set(ex_keys) <= suite_ts):
        return (DECISION_AMBIGUOUS, ex.id, warnings + [
            "same suite and start time but differing case set — "
            "review required (possible partial copy or distinct "
            "run)"]), countable
    return None, countable


def _residual_classify_scan(project_id: str, pi: ParsedImport,
                            chash: str, suite_ts: set,
                            warnings: list):
    unmatchable = 0
    for ex in Execution.query.filter_by(project_id=project_id):
        decision, countable = _residual_execution_match(
            ex, pi, chash, suite_ts, warnings)
        if decision is not None:
            return decision, unmatchable
        unmatchable += int(not countable)
    return None, unmatchable


def classify(project_id: str, pi: ParsedImport) -> tuple[str, str, list]:
    """(decision, match_execution_id, warnings). Project-scoped only —
    matching never crosses project boundaries.

    Identity rules (deliberately asymmetric — fingerprints are
    evidence, not identity):
    - Same producer execution.uuid: same run. Identical content →
      duplicate/supplement; strictly-additional content (e.g. a
      suite that arrived in a later import of one collection) →
      supplement; conflicting content → ambiguous review (the uuid
      unique index still forbids a second execution claiming that id).
    - Different uuids → different runs, even with identical results:
      a rerun may produce byte-identical outcomes.
    - No uuid either side → identical fingerprint counts as a duplicate
      ONLY when the fingerprint carries a suite timestamp (copied /
      renamed reports collapse); identical content with NO temporal or
      producer identity → ambiguous, never auto-merged.
    - Suite+timestamp subset overlap without full equality → ambiguous.

    Indexed lookups first (run_uuid is unique-indexed,
    content_hash is a lookup index); the residual scan only pays
    lazy-fingerprint cost for never-fingerprinted rows — stamped rows
    compare persisted suite_keys in memory. Match precedence is
    deliberately strongest-evidence-first: uuid > content fingerprint
    > suite+timestamp overlap.
    """
    warnings = list(pi.warnings)
    if pi.unsupported:
        return DECISION_UNSUPPORTED, "", warnings
    if not pi.cases:
        return DECISION_MALFORMED, "", warnings + [
            "JUnit parsed but contains no test cases"]
    _ru, chash = fingerprint(pi)
    suite_ts = {(k[0], k[1]) for k in pi.suite_keys if k[0]}

    # fast path 1 — producer-assigned identity via the unique index
    if pi.run_uuid:
        ex = Execution.query.filter_by(
            project_id=project_id, run_uuid=pi.run_uuid).first()
        if ex is not None:
            return _same_uuid_decision(pi, ex, warnings)

    # fast path 2 — identical content via the lookup index (only where
    # uuid can't name a different run on either side)
    if chash:
        for ex in Execution.query.filter_by(
                project_id=project_id, content_hash=chash):
            if ex.run_uuid and pi.run_uuid \
                    and ex.run_uuid != pi.run_uuid:
                continue                    # producer: different runs
            return _content_match_decision(pi, ex, warnings)

    # residual scan — rows that could still match: never-fingerprinted
    # rows (lazy compute, persisted so the cost is one-time) and the
    # suite+timestamp overlap check, now in-memory for stamped rows.
    residual, unmatchable = _residual_classify_scan(
        project_id, pi, chash, suite_ts, warnings)
    if residual is not None:
        return residual
    if unmatchable:
        warnings.append(
            f"{unmatchable} existing execution(s) could not be "
            "fingerprinted (missing/unreadable evidence) — "
            "deduplication is incomplete for those rows")
    return DECISION_NEW, "", warnings


# ---------- staging + preview ----------

def staging_root() -> Path:
    from flask import current_app
    return Path(current_app.instance_path) / "import-staging"


def evidence_root() -> Path:
    from flask import current_app
    return Path(current_app.instance_path) / "imported-evidence"


def cleanup_stale_staging() -> None:
    root = staging_root()
    if not root.is_dir():
        return
    live = {s.staging_path for s in ImportSession.query.filter(
        ImportSession.status == "previewed")}
    cutoff = utcnow().timestamp() - STAGING_MAX_AGE_S
    for d in root.iterdir():
        if d.is_dir() and str(d) not in live \
                and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


def _materialize_import_checkout(binding, revision, staging):
    try:
        sha = git_backend.run("resolve", binding.worktree_path,
                              revision or "HEAD")
    except Exception as exc:
        raise ImportFailure(f"cannot resolve revision "
                           f"{revision!r}: {exc}")
    try:
        git_backend.run("checkout", binding.worktree_path, sha, staging)
    except Exception as exc:
        raise ImportFailure(f"cannot materialise {sha[:12]}: {exc}")
    return sha


def _preview_scan_root(staging, binding, result_dir):
    base = staging
    if binding.subdirectory:
        base = staging / canonical_repo_path(binding.subdirectory)
    root = (base / result_dir).resolve() if result_dir else base
    if not _within_directory(root, base.resolve()) or not root.is_dir():
        raise ImportFailure(f"result directory {result_dir!r} not found "
                           "inside the checkout")
    return base, root


def _merge_collection_run(group, pi):
    group.run_dirs.append(pi.run_dir)
    group.files.extend(pi.files)
    group.junit_files.extend(pi.junit_files)
    group.cases.extend(pi.cases)
    group.suite_keys.extend(pi.suite_keys)
    group.timestamps.extend(pi.timestamps)
    group.warnings.extend(pi.warnings)
    group.unsupported = group.unsupported and pi.unsupported
    group.malformed = group.malformed or pi.malformed
    if pi.framework != "unknown":
        group.framework = pi.framework


def _group_collection_runs(parsed):
    # A Katalon COLLECTION run produces one report dir per suite, all
    # sharing the same execution.uuid — one actual run, one candidate.
    groups = {}
    ordered = []
    for pi in parsed:
        key = pi.run_uuid or f"dir:{pi.rel_dir}"
        if key not in groups:
            groups[key] = pi
            ordered.append(key)
        else:
            _merge_collection_run(groups[key], pi)
    return groups, ordered


def _collection_run_dir(pi, base):
    if len(pi.run_dirs) <= 1:
        return
    pi.warnings.append(
        f"{len(pi.run_dirs)} report dirs share "
        f"execution.uuid — imported as one collection run")
    rels = [repo_rel_posix(d, base) for d in pi.run_dirs]
    pi.rel_dir = posixpath.commonpath(rels) or "."


def _add_import_candidate(session, project_id, seq, pi, base):
    _collection_run_dir(pi, base)
    decision, match_id, warnings = classify(project_id, pi)
    ru, ch = fingerprint(pi) if not pi.unsupported else ("", "")
    db.session.add(ImportCandidate(
        session_id=session.id, seq=seq, run_dir=pi.rel_dir,
        run_dirs_json=json.dumps(
            [repo_rel_posix(d, base) for d in pi.run_dirs]),
        decision=decision, match_execution_id=match_id,
        run_uuid=ru, content_hash=ch,
        suite_name=(pi.suite_keys[0][0] if pi.suite_keys
                    else pi.run_dir.name),
        started_at=_parse_ts(
            min(pi.timestamps) if pi.timestamps else ""),
        case_count=pi.case_count,
        warnings_json=json.dumps(warnings)))


def create_preview(project: Project, binding: GitBinding,
                   revision: str, result_dir: str,
                   user: str, *, commit: bool = True) -> ImportSession:
    """Resolve revision -> isolated checkout -> detect + parse +
    classify. Creates bookkeeping rows only — no executions."""
    cleanup_stale_staging()
    if binding.project_id != project.id:
        raise ImportFailure("binding does not belong to this project")
    worktree = Path(binding.worktree_path or "")
    if not worktree.is_dir():
        raise ImportFailure("binding has no synced checkout — sync "
                           "the binding first")
    session = ImportSession(
        project_id=project.id, binding_id=binding.id,
        revision_input=revision, resolved_sha="",
        result_dir=canonical_repo_path(result_dir).strip("/"),
        created_by=user)
    db.session.add(session)
    db.session.flush()                    # id for staging path
    staging = staging_root() / session.id
    session.resolved_sha = _materialize_import_checkout(
        binding, revision, staging)
    session.staging_path = str(staging)
    base, root = _preview_scan_root(staging, binding, result_dir)
    run_dirs, _notes = detect_run_dirs(root)
    if not run_dirs:
        session.status = "failed"
        session.error = "no result directories (no parseable JUnit XML)"
        db.session.commit()
        raise ImportFailure(session.error)
    parsed = [parse_run_dir(rd, repo_rel_posix(rd, base), base)
              for rd in run_dirs]
    groups, ordered = _group_collection_runs(parsed)
    for i, key in enumerate(ordered):
        _add_import_candidate(session, project.id, i, groups[key], base)
    if commit:
        db.session.commit()
    return session


# ---------- confirm (transactional import) ----------

def _evidence_dir_for(exec_id: str) -> Path:
    return evidence_root() / exec_id


def _copy_evidence(pi: ParsedImport, exec_id: str) -> Path:
    """Copy evidence files into durable instance storage, preserving
    the layout relative to the scan root — evidence must outlive the
    transient checkout. Paths already validated at scan time."""
    dest = _evidence_dir_for(exec_id)
    dest.mkdir(parents=True, exist_ok=True)
    for src, rel in pi.files:
        tgt = dest / rel
        if ".." in Path(rel).parts:
            continue
        tgt.parent.mkdir(parents=True, exist_ok=True)
        if not tgt.exists() or tgt.stat().st_size != src.stat().st_size:
            shutil.copy2(src, tgt)
    return dest


def _best_suite_link(project_id: str, pi: ParsedImport) -> str | None:
    names = {k[0].rsplit("/", 1)[-1] for k in pi.suite_keys}
    for s in Suite.query.filter_by(project_id=project_id):
        if s.name in names:
            return s.id
    return None


def _create_execution(project, session, cand, pi, user) -> Execution:
    ex = Execution(
        project_id=project.id,
        binding_id=session.binding_id,
        suite_id=_best_suite_link(project.id, pi),
        origin="imported",
        framework=pi.framework,
        result_format="junit",
        state=ExecutionState.COMPLETED,
        outcome=Outcome(results_mod.aggregate_outcome(
            pi.cases, completed=True)),
        created_by=user,
        imported_at=utcnow(),
        imported_by=user,
        run_uuid=pi.run_uuid or "",
        content_hash=cand.content_hash,
        suite_keys_json=json.dumps(
            sorted({tuple(k) for k in pi.suite_keys})),
        source_repo=(db.session.get(GitBinding, session.binding_id).url
                     if session.binding_id else ""),
        source_commit=session.resolved_sha,
        source_path=posixpath.join(
            canonical_repo_path(session.result_dir or ""),
            canonical_repo_path(cand.run_dir)).lstrip("/"),
        started_at=_parse_ts(min(pi.timestamps) if pi.timestamps
                             else "") or cand.started_at,
        finished_at=_parse_ts(max(pi.timestamps) if pi.timestamps
                              else "") or cand.started_at,
        exit_status=0,
        report_status="pending",
        snapshot_json=json.dumps({
            "import": {
                "parser": PARSER_VERSION,
                "binding_id": session.binding_id,
                "revision": session.revision_input,
                "resolved_sha": session.resolved_sha,
                "run_dir": cand.run_dir,
                "properties": pi.properties,
                "suite_names": sorted({k[0] for k in pi.suite_keys}),
                "warnings": pi.warnings,
            },
            "suite_name": cand.suite_name,
        }))
    db.session.add(ex)
    db.session.flush()                    # id before evidence copy
    # Backfill guard — see ingest.py: junit timestamps are build-time, so
    # an imported run can finish before the rollup watermark.
    from .reporting.rollup import rewind_watermark_for
    rewind_watermark_for(ex.finished_at)
    report_dir = _copy_evidence(pi, ex.id)
    ex.report_dir = str(report_dir)
    ex.workspace_path = str(report_dir.parent)
    # map junit source paths to their copied destinations
    rel_of = dict(pi.files)
    junit_dests = {report_dir / rel_of[f] for f, _p in pi.junit_files
                   if f in rel_of}
    manifest = results_mod.build_evidence_manifest(
        report_dir, junit_dests)
    for item in manifest:
        db.session.add(Artifact(
            execution_id=ex.id, kind=item["kind"],
            rel_path=item["rel_path"], sha256=item["sha256"],
            size=item["size"], mime=item["mime"],
            mapped=item["kind"] == "junit"))
    db.session.flush()
    seen = {}
    for case in pi.cases:
        key = (case.classname, case.name)
        seen[key] = seen.get(key, 0) + 1
        db.session.add(TestResult(
            execution_id=ex.id, case_ref=case.classname or case.name,
            case_name=case.name, classname=case.classname,
            iteration=case.iteration, attempt=seen[key],
            status=case.status, duration_s=case.duration_s,
            message=(case.message or "")[:4000],
            unresolved=any(p.discrepant
                           for _f, p in pi.junit_files)))
    db.session.flush()
    try:
        from . import reporting
        reporting.refresh_report_status(ex, commit=False)
    except Exception:
        pass
    return ex


def _supplement_identity_fields(ex, pi, filled):
    if not ex.run_uuid and pi.run_uuid:
        ex.run_uuid = pi.run_uuid
        filled.append("run_uuid")
    if not ex.content_hash:
        _uuid, content_hash = fingerprint(pi)
        if _content_relation(pi, ex) == "equal":
            ex.content_hash = content_hash
            filled.append("content_hash")
    if not ex.framework or ex.framework == "unknown":
        if pi.framework != "unknown":
            ex.framework = pi.framework
            filled.append("framework")


def _supplement_suite_keys(ex, pi, filled):
    stored_keys = (set(map(tuple, ex.suite_keys()))
                   if ex.suite_keys() is not None else None)
    if stored_keys is None:
        ex.suite_keys_json = json.dumps(
            sorted({tuple(k) for k in pi.suite_keys}))
        filled.append("suite_keys")
        return
    merged = stored_keys | {tuple(k) for k in pi.suite_keys}
    if merged != stored_keys:
        ex.suite_keys_json = json.dumps(sorted(merged))
        filled.append("suite_keys")


def _supplement_cases(ex, pi, filled):
    stored_cases = _stored_multiset(ex)
    new_cases = [c for c in pi.cases
                 if (c.classname, c.name, c.status,
                     round(c.duration_s or 0, 3)) not in stored_cases]
    if not new_cases:
        return
    seen = {}
    for result in ex.results:
        key = (result.classname or "", result.case_name or result.case_ref)
        seen[key] = max(seen.get(key, 0), result.attempt)
    for case in new_cases:
        key = (case.classname, case.name)
        seen[key] = seen.get(key, 0) + 1
        db.session.add(TestResult(
            execution_id=ex.id,
            case_ref=case.classname or case.name, case_name=case.name,
            classname=case.classname, iteration=case.iteration,
            attempt=seen[key], status=case.status,
            duration_s=case.duration_s,
            message=(case.message or "")[:4000], unresolved=False))
    filled.append(f"{len(new_cases)} test result(s)")


def _supplement_timestamps(ex, pi, filled):
    if ex.finished_at is None:
        timestamp = _parse_ts(max(pi.timestamps) if pi.timestamps else "")
        if timestamp:
            ex.finished_at = timestamp
            filled.append("finished_at")
    if ex.started_at is None:
        timestamp = _parse_ts(min(pi.timestamps) if pi.timestamps else "")
        if timestamp:
            ex.started_at = timestamp
            filled.append("started_at")


def _copy_supplement_artifact(ex, src, rel, report_dir):
    target = report_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, target)
    db.session.add(Artifact(
        execution_id=ex.id,
        kind=results_mod.classify_artifact(target),
        rel_path=rel,
        sha256=results_mod.sha256_file(target),
        size=target.stat().st_size,
        mime="", mapped=False))


def _supplement_artifacts(ex, pi, filled):
    report_dir = Path(ex.report_dir) if ex.report_dir else None
    stored_sha = {a.sha256 for a in Artifact.query.filter_by(
        execution_id=ex.id)}
    added = 0
    if report_dir is not None and report_dir.is_dir():
        for src, rel in pi.files:
            if results_mod.sha256_file(src) in stored_sha:
                continue
            if ".." in Path(rel).parts:
                continue
            _copy_supplement_artifact(ex, src, rel, report_dir)
            added += 1
    if added:
        filled.append(f"{added} artifact(s)")


def _supplement(ex: Execution, pi: ParsedImport,
                session: ImportSession) -> list:
    """Fill only demonstrably-missing data; existing values and their
    provenance are preserved. Returns what was filled."""
    filled = []
    _supplement_identity_fields(ex, pi, filled)
    _supplement_suite_keys(ex, pi, filled)
    _supplement_cases(ex, pi, filled)
    _supplement_timestamps(ex, pi, filled)
    _supplement_artifacts(ex, pi, filled)
    snap = ex.snapshot()
    snap.setdefault("imports", []).append({
        "parser": PARSER_VERSION, "resolved_sha": session.resolved_sha,
        "run_dir": pi.rel_dir, "at": utcnow().isoformat(),
        "filled": filled})
    ex.snapshot_json = json.dumps(snap)
    return filled


def _reparse_candidate(base: Path, cand: ImportCandidate
                       ) -> ParsedImport:
    """Rebuild the ParsedImport for a candidate at confirm time —
    collection runs span several dirs (cand.run_dir is their parent)."""
    dirs = ([base / canonical_repo_path(d) for d in cand.run_dirs()]
            or [base / canonical_repo_path(cand.run_dir)])
    parsed = [parse_run_dir(d, repo_rel_posix(d, base), base)
              for d in dirs if d.is_dir()]
    if not parsed:
        raise ImportFailure("run dir missing from staging")
    pi = parsed[0]
    for extra in parsed[1:]:
        pi.run_dirs.append(extra.run_dir)
        pi.files.extend(extra.files)
        pi.junit_files.extend(extra.junit_files)
        pi.cases.extend(extra.cases)
        pi.suite_keys.extend(extra.suite_keys)
        pi.timestamps.extend(extra.timestamps)
        pi.warnings.extend(extra.warnings)
    return pi


CONFIRM_CLAIM_STALE_S = 15 * 60


def _claim_project_import(project_id: str, session_id: str,
                        user: str) -> None:
    """Single-writer claim on a project's confirm path.

    Concurrent confirmations of the same candidate (same or different
    sessions) must not both insert executions — for uuid-less content
    no unique index can arbitrate a duplicate insert. Serialized via
    the import_locks row; a claim older than CONFIRM_CLAIM_STALE_S is
    treated as crashed and reclaimed."""
    from .execution import ImportLock
    from sqlalchemy import update
    from datetime import timedelta
    stale_before = utcnow() - timedelta(seconds=CONFIRM_CLAIM_STALE_S)
    # reclaim a crashed claim atomically — rowcount>0 means the claim
    # is now ours; otherwise try to insert a fresh row.
    res = db.session.execute(
        update(ImportLock)
        .where(ImportLock.project_id == project_id)
        .where(ImportLock.claimed_at < stale_before)
        .values(session_id=session_id, claimed_by=user,
                claimed_at=utcnow()))
    if res.rowcount == 0:
        try:
            db.session.add(ImportLock(project_id=project_id,
                                      session_id=session_id,
                                      claimed_by=user))
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            raise ImportFailure(
                "another import confirmation is already running for "
                "this project — wait for it to finish and retry")
    db.session.commit()                     # claim is visible


def _release_project_import(project_id: str, session_id: str) -> None:
    from .execution import ImportLock
    from sqlalchemy import delete
    db.session.execute(
        delete(ImportLock)
        .where(ImportLock.project_id == project_id)
        .where(ImportLock.session_id == session_id))
    db.session.commit()


def confirm_import(session: ImportSession, selected_ids: list,
                   force_new_ids: list, user: str) -> dict:
    """Recheck + persist selected candidates, per-candidate transaction.

    NOT an atomic batch — each candidate commits independently, so an
    interruption leaves imported candidates committed and pending/
    failed ones retryable; staging persists until the batch finishes.
    Idempotent: imported/skipped candidates are not re-processed."""
    _claim_project_import(session.project_id, session.id, user)
    session.status = "confirming"
    db.session.commit()
    try:
        return _confirm_import_inner(session, selected_ids,
                                     force_new_ids, user)
    finally:
        try:
            _release_project_import(session.project_id, session.id)
        except Exception:
            db.session.rollback()


def _apply_confirm_decision(session, cand, pi, decision, match_id,
                            out, user):
    if decision == DECISION_DUPLICATE:
        cand.status = "skipped"
        cand.imported_execution_id = match_id
        out["skipped"].append((cand.id, match_id))
        return
    if decision == DECISION_SUPPLEMENT:
        ex = db.session.get(Execution, match_id)
        filled = _supplement(ex, pi, session)
        cand.status = "imported"
        cand.imported_execution_id = ex.id
        out["supplemented"].append((cand.id, ex.id, filled))
        return
    if decision == DECISION_NEW:
        ex = _create_execution(
            db.session.get(Project, session.project_id),
            session, cand, pi, user)
        cand.status = "imported"
        cand.imported_execution_id = ex.id
        out["imported"].append((cand.id, ex.id))
        return
    if decision == DECISION_AMBIGUOUS:
        cand.status = "failed"
        cand.error = ("ambiguous match — requires review "
                      "(select 'import as new' explicitly)")
        out["ambiguous"].append(cand.id)
        return
    cand.status = "failed"
    cand.error = decision
    out["failed"].append((cand.id, decision))


def _confirm_candidate(session, cand, base, force_new_ids, out, user):
    pi = _reparse_candidate(base, cand)
    decision, match_id, _warnings = classify(
        session.project_id, pi)
    if decision == DECISION_AMBIGUOUS \
            and cand.id in force_new_ids:
        decision = DECISION_NEW
    _apply_confirm_decision(
        session, cand, pi, decision, match_id, out, user)
    db.session.commit()


def _handle_integrity_conflict(session, cand, base, out):
    db.session.rollback()
    # Race: another import committed the same run between our
    # recheck and insert — resolve to the existing row.
    try:
        pi = _reparse_candidate(base, cand)
        _d, match_id, _w = classify(session.project_id, pi)
        cand.status = "skipped"
        cand.imported_execution_id = match_id
        out["skipped"].append((cand.id, match_id))
        db.session.commit()
    except Exception as exc2:
        db.session.rollback()
        cand.status = "failed"
        cand.error = f"integrity conflict: {exc2}"[:1000]
        out["failed"].append((cand.id, "conflict"))
        db.session.commit()


def _handle_candidate_failure(cand, exc, out):
    db.session.rollback()
    cand.status = "failed"
    cand.error = f"{type(exc).__name__}: {exc}"[:1000]
    out["failed"].append((cand.id, str(exc)[:200]))
    db.session.commit()


def _confirm_import_base(session, staging):
    base = staging
    binding = db.session.get(GitBinding, session.binding_id)
    if binding and binding.subdirectory:
        base = staging / canonical_repo_path(binding.subdirectory)
    return base


def _confirm_import_inner(session: ImportSession, selected_ids: list,
                          force_new_ids: list, user: str) -> dict:
    staging = Path(session.staging_path)
    if not staging.is_dir() and any(
            c.status in ("pending", "failed")
            for c in session.candidates):
        raise ImportFailure(
            "staging checkout expired — rerun preview to re-materialise "
            "the revision")
    base = _confirm_import_base(session, staging)
    out = {"imported": [], "skipped": [], "supplemented": [],
           "failed": [], "ambiguous": []}
    for cand in session.candidates:
        if cand.id not in selected_ids or cand.status in (
                "imported", "skipped"):
            continue
        try:
            _confirm_candidate(
                session, cand, base, force_new_ids, out, user)
        except IntegrityError:
            _handle_integrity_conflict(session, cand, base, out)
        except Exception as exc:
            _handle_candidate_failure(cand, exc, out)
    session.status = "committed"
    session.summary_json = json.dumps(
        {k: len(v) for k, v in out.items()})
    db.session.commit()
    # keep staging while retryable candidates remain — a failed
    # candidate must be re-confirmable; cleanup_stale_staging() reaps
    # abandoned checkouts after STAGING_MAX_AGE_S.
    if not any(c.status in ("pending", "failed")
               for c in session.candidates):
        shutil.rmtree(staging, ignore_errors=True)
    return out
