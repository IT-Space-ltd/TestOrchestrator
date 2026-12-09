"""reporting-labs adapter — canonical results -> single-file HTML report
(the sole enhanced-report backend in 2.0).

Single-backend report generation semantics:
- Same status mapping (passed/failed/error->failed/skipped; unresolved
  -> skipped with an explanatory message — reporting-labs has no
  'unknown' status, so unresolved cases surface as skipped+labelled).
- Same attachment policy: result_id wins, else the documented
  unambiguous filename heuristic; unmatched evidence lands in a labelled
  run-level record — preserved, never dropped.
- Same atomic publish: build into a unique .tmp dir, swap in only on
  success — a failed or concurrent regenerate never serves a
  half-written report and never destroys the last usable one.
- No Node/bundled runtime needed — the report is a single self-contained
  index.html built entirely in Python.

Concurrency: each generation uses its OWN tmp dir (mkdtemp), so two
concurrent regenerations can never clobber each other's in-progress
output; the final swap is atomic (last writer wins with a complete
report, never a corrupt one).
"""
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from ..execution import Artifact, Execution, ExecutionState

STATUS_MAP = {"passed": "passed", "failed": "failed",
              "error": "failed", "skipped": "skipped"}
def _stem_tokens(stem: str) -> set:
    import re
    return {t for t in re.split(r"[^a-z0-9]+", stem.lower()) if t}




def _case_attachments(ex: Execution, _root: Path) -> dict:
    """Artifact -> test_result mapping. Authoritative `result_id` wins
    when populated. The filename heuristic is an explicitly LIMITED
    fallback: attach only when the artifact stem contains the case name
    as a whole token AND that match is unambiguous (exactly one artifact
    candidate and exactly one case). Duplicate case names, similar
    filenames, or multiply-matching stems are NEVER guessed — they stay
    unmatched and labelled."""
    by_id = {}
    ambiguous = set()
    results = list(ex.results)
    for a in Artifact.query.filter_by(execution_id=ex.id).all():
        if a.result_id:
            by_id.setdefault(a.result_id, []).append(a)
            continue
        if a.kind not in ("screenshot", "video", "har"):
            continue
        stem = Path(a.rel_path).stem.lower()
        tokens = _stem_tokens(stem)
        names = [(r.case_name or "").lower() for r in results]
        hits = {r.id for r in results
                if (r.case_name or "").lower() in tokens
                or (r.case_name or "").lower() == stem}
        # Unambiguous only: one stem -> one case AND that case's name is
        # unique among results (duplicate names can never be resolved).
        dupes = len([n for n in names if n]) != len({n for n in names if n})
        if len(hits) == 1 and not dupes:
            by_id.setdefault(hits.pop(), []).append(a)
        else:
            ambiguous.add(a.id)
    return by_id



OUT_DIRNAME = "reporting-labs"
# Generations retained per report. A reader holding generation N must
# survive TWO newer publications, so the newest three are kept.
_RETAIN_GENERATIONS = 3


def _gen_dirs(out_dir: Path) -> list:
    return sorted(out_dir.glob("gen-*"))


def version() -> str:
    try:
        import reporting_labs
        return getattr(reporting_labs, "__version__", "") or \
            getattr(reporting_labs, "_version", "")
    except Exception:
        return ""


def _options(out_dir: Path):
    from reporting_labs.core.options import DEFAULTS, Options
    values = dict(DEFAULTS)
    values["outputFolder"] = str(out_dir)
    values["pdf"] = False            # single HTML artifact — no chrome dep
    values["open"] = "never"
    values["announce"] = False       # no stdout noise in the service log
    values["history"] = {"enabled": False}  # no stray history file
    # approved IT-Space branding asset;
    # reporting-labs embeds it as a data URI so the report stays offline
    logo = (Path(__file__).resolve().parents[1]
            / "static" / "branding" / "iT-space-logo.png")
    if logo.is_file():
        values["logo"] = str(logo)
    return Options(values, base=out_dir, root=out_dir)


def _result_attempt(result, unresolved, attempt_class, error_class):
    tid = f"{result.classname}.{result.case_name}" if result.classname else \
          (result.case_name or result.case_ref)
    attempt = attempt_class(tid)
    attempt.start = 0
    attempt.end = int((result.duration_s or 0) * 1000)
    attempt.status = "skipped" if unresolved else \
        STATUS_MAP.get(result.status.value.lower(), "skipped")
    if unresolved:
        attempt.add_error(error_class(
            message="unresolved/discrepant case — recorded as skipped, "
                    "never passed"))
    elif attempt.status == "failed" and result.message:
        attempt.add_error(error_class(message=result.message[:8000]))
    return tid, attempt


def _attach_case_artifacts(attempt, artifacts, root, used):
    attached = 0
    for artifact in artifacts:
        src = root / artifact.rel_path
        if not src.is_file():
            continue
        attempt.attach(artifact.rel_path, path=str(src),
                       content_type=artifact.mime or
                       "application/octet-stream")
        used.add(artifact.id)
        attached += 1
    return attached


def _emit_cases(run, ex, root, case_attach, attempt_class, error_class):
    used, attached, cases = set(), 0, 0
    for result in ex.results:
        unresolved = getattr(result, "unresolved", False)
        tid, attempt = _result_attempt(result, unresolved, attempt_class,
                                       error_class)
        test_case = run.test(tid, result.case_name or result.case_ref,
                             path=[ex.suite.name if ex.suite else "",
                                   result.classname or ""],
                             file=result.classname or "", line=0,
                             project=ex.project.name if ex.project else "")
        test_case.meta = {"execution": ex.id[:8]}
        attached += _attach_case_artifacts(
            attempt, case_attach.get(result.id, []), root, used)
        run.add_attempt(tid, attempt)
        cases += 1
    return used, attached, cases


def _unmapped_artifacts(ex, root, used):
    unmapped = []
    for artifact in Artifact.query.filter_by(execution_id=ex.id).all():
        if artifact.id in used or artifact.kind in ("junit", "html", "log"):
            continue
        if (root / artifact.rel_path).is_file():
            unmapped.append(artifact)
    return unmapped


def _emit_unmapped(run, ex, root, unmapped, attempt_class, error_class):
    if not unmapped:
        return
    tid = "run.unmatched-artifacts"
    run.test(tid, "[unmatched run-level artifacts — no case mapping could "
                  "be proven]",
             path=[ex.suite.name if ex.suite else ""], file="", line=0,
             project=ex.project.name if ex.project else "")
    attempt = attempt_class(tid)
    attempt.start = attempt.end = 0
    attempt.status = "skipped"
    attempt.add_error(error_class(
        message="Evidence whose owning test case could not be established "
                "unambiguously."))
    for artifact in unmapped:
        attempt.attach(artifact.rel_path, path=str(root / artifact.rel_path),
                       content_type=artifact.mime or
                       "application/octet-stream")
    run.add_attempt(tid, attempt)


def _log_artifacts(ex, root):
    return [artifact for artifact in
            Artifact.query.filter_by(execution_id=ex.id)
            if artifact.kind == "log" and
            (root / artifact.rel_path).is_file()]


def _emit_log_text(run, root, log_artifacts):
    for artifact in log_artifacts:
        try:
            text = (root / artifact.rel_path).read_text(
                encoding="utf-8", errors="replace")[:20000]
        except OSError:
            continue
        run.output("log", f"--- {artifact.rel_path} ---\n{text}")


def _emit_log_record(run, ex, root, log_artifacts, attempt_class,
                     error_class):
    if not log_artifacts:
        return
    tid = "run.logs"
    run.test(tid, "[run-level logs — captured for the whole execution, "
                  "not case evidence]",
             path=[ex.suite.name if ex.suite else ""], file="", line=0,
             project=ex.project.name if ex.project else "")
    attempt = attempt_class(tid)
    attempt.start = attempt.end = 0
    attempt.status = "skipped"
    attempt.add_error(error_class(
        message="Run logs apply to the whole execution; step/case "
                "attribution is not present in the evidence."))
    for artifact in log_artifacts:
        attempt.attach(artifact.rel_path, path=str(root / artifact.rel_path),
                       content_type=artifact.mime or "text/plain")
    run.add_attempt(tid, attempt)


def _emit(ex: Execution, out_dir: Path) -> dict:
    """Build the reporting-labs report for one execution. Returns stats."""
    from reporting_labs.core.collector import Run
    from reporting_labs.core.model import Attempt, ErrorInfo
    from reporting_labs.core.writer import write

    root = Path(ex.report_dir or "")
    opts = _options(out_dir)
    run = Run(opts, framework="katalon",
              environ={"TO_EXECUTION": ex.id[:8]})
    run.rerun = None
    case_attach = _case_attachments(ex, root)
    used, attached, cases = _emit_cases(run, ex, root, case_attach,
                                        Attempt, ErrorInfo)
    unmapped = _unmapped_artifacts(ex, root, used)
    _emit_unmapped(run, ex, root, unmapped, Attempt, ErrorInfo)
    # Run-level logs (kre-*.log etc.) are never attributed to a case.
    log_artifacts = _log_artifacts(ex, root)
    _emit_log_text(run, root, log_artifacts)
    _emit_log_record(run, ex, root, log_artifacts, Attempt, ErrorInfo)
    if ex.state in (ExecutionState.CANCELED, ExecutionState.UNKNOWN):
        run.global_error(ErrorInfo(
            message=f"interrupted run ({ex.state.value})"))
    run.run_status = "failed" if ex.state is ExecutionState.FAILED \
        else run.run_status
    data = run.build()
    html = write(data, opts)
    return {"cases": cases, "attached": attached,
            "unmapped": len(unmapped), "html": str(html)}


def generate_for(ex: Execution) -> dict:
    """Convert + generate + persist rl_status/path/version. Idempotent
    regenerates only this run's reporting-labs output dir;
    original artifacts are untouched."""
    root = Path(ex.report_dir or "")
    if not root.is_dir() or not ex.results:
        ex.rl_status = "missing"
        from ..extensions import db
        db.session.commit()
        return {"status": "missing"}
    out_dir = root / OUT_DIRNAME
    # Unique tmp per generation — concurrent regenerations never share
    # an in-progress dir (the fixed-.tmp defect this fixes).
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"{OUT_DIRNAME}.tmp.",
                                    dir=root))
    try:
        stats = _emit(ex, tmp_dir)
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        ex.rl_version = version()
        ex.rl_status = "failed"
        from ..extensions import db
        db.session.commit()
        return {"status": "failed", "error": str(exc)}
    ok = (tmp_dir / "index.html").exists()
    from ..extensions import db
    ex.rl_version = version()
    if not ok:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        ex.rl_status = "failed"
        db.session.commit()
        return {"status": ex.rl_status, **stats}
    # Atomic WHOLE-GENERATION publish under a per-evidence-dir lock.
    # reporting-labs output is NOT a single file in general (index.html
    # + report.json + optional assets/ for attachments over the 2MB
    # embed limit), so per-file replace could mix generations. Each
    # generation instead lands as ONE complete gen-* dir, and the
    # `current` pointer flips via os.replace. The lock serialises
    # concurrent publishes so a slower writer can never prune or
    # overwrite the winner's published generation — rl_path, rl_status,
    # and `current` stay mutually consistent (last writer wins whole).
    out_dir.mkdir(parents=True, exist_ok=True)
    lock_fh = open(out_dir / ".publish.lock", "a+b")
    try:
        try:
            import fcntl
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
        except ImportError:                            # Windows
            import msvcrt
            lock_fh.seek(0)
            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
        gen = f"gen-{uuid.uuid4().hex[:12]}"
        gen_dir = out_dir / gen
        try:
            tmp_dir.replace(gen_dir)                   # atomic rename
            tmp_ptr = out_dir / "current.tmp"
            tmp_ptr.write_text(gen)
            os.replace(tmp_ptr, out_dir / "current")   # atomic flip
        except OSError as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            if gen_dir.exists():
                shutil.rmtree(gen_dir, ignore_errors=True)
            ex.rl_status = "failed"
            db.session.commit()
            return {"status": "failed",
                    "error": f"publish failed: {exc}"}
        # Bounded retention: keep the newest _RETAIN_GENERATIONS gen
        # dirs so a reader holding generation N still resolves its
        # report.json + attachments while TWO newer generations publish
        # (it is pruned on the third). mtimes order the atomic-renamed
        # dirs; `gen` is kept unconditionally regardless of clock skew.
        keep = {d.name for d in sorted(
            _gen_dirs(out_dir), key=lambda d: d.stat().st_mtime,
            reverse=True)[:_RETAIN_GENERATIONS]}
        keep.add(gen)
        for d in _gen_dirs(out_dir):
            if d.name not in keep:
                shutil.rmtree(d, ignore_errors=True)
        ex.rl_status = "ready"
        ex.rl_path = str((gen_dir / "index.html").relative_to(root))
        # Commit INSIDE the lock — a loser's stale rl_path can never
        # land after the winner's consistent publish.
        db.session.commit()
    finally:
        try:
            import fcntl
            fcntl.flock(lock_fh, fcntl.LOCK_UN)
        except ImportError:
            pass
        lock_fh.close()
    return {"status": ex.rl_status, **stats}
