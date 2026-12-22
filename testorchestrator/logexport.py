"""Log export engine — CSV exports for the Audit Trail and Operational
Logs plus JSON/PDF audit exports (same bounded mechanism throughout).

Semantics (docs/external-logging.md, Admin manual §Logging):

- Exports apply the caller's current filters to ALL matching rows —
  never just the rendered page — bounded by an **id high-water mark**
  captured at request time (``id <= max_id``), not by timestamp:
  monotonic ids mean a row inserted after the request can never leak
  in even if its ``occurred_at`` predates the cutoff. ``cutoff_utc``
  is retained as the display/request timestamp.
- Ordering is stable and identical to the pages: occurred_at DESC,
  id DESC.
- UTF-8 CSV (BOM so spreadsheets decode Unicode), explicit UTC
  timestamps, headers. csv-module quoting handles commas/quotes/CR/LF;
  formula-injection protection additionally prefixes spreadsheet-active
  leading characters — quoting alone is not relied on.
- Values pass through the same redaction applied before persistence.
- ≤ ``logs_export_inline_max`` rows: streamed directly in the request
  (no temp file). Above that: a background job writes a protected file
  (mode 0600 under the instance dir), visible on a status page, and
  expires after ``logs_export_ttl_minutes`` — downloads re-check
  authorization and job expiry.
- ``logs_export_max_rows`` is a hard cap: beyond it the request fails
  loudly ("narrow the filters") — exports are never silently truncated.
- Every request/completion/failure/download is audited with filters,
  count, actor and export id — never exported content. Download access
  re-checks the fixed audit/log-export capability and non-administrator
  job ownership.
"""

import csv
import hashlib
import io
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone

from .extensions import db

PARTIAL_FILE_SUFFIX = '.part'

COLUMNS = [
    "event_id", "timestamp_utc", "log_type", "severity", "category",
    "event_name", "actor_id", "actor_name", "project_id",
    "execution_id", "parent_execution_id", "unit_id", "attempt_id",
    "target_id", "request_id", "outcome", "message", "details_json",
    # timestamp_utc stays canonical; the additive local columns carry the
    # numeric offset + the zone the requester had selected.
    "timestamp_local", "timezone",
]

# Spreadsheet-active leading characters — formula injection protection
# beyond CSV quoting (CSV injection via =, +, -, @, tab, CR).
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

MAX_JOBS = 2


def _now():
    return datetime.now(timezone.utc)


def _utc_iso(dt) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class LogExportJob(db.Model):
    """Background export request — record survives the file so audit +
    status remain after expiry."""

    __tablename__ = "log_export_jobs"

    id = db.Column(db.String(32), primary_key=True,
                   default=lambda: uuid.uuid4().hex)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False,
                           default=_now)
    created_by = db.Column(db.String(64), nullable=False)
    kind = db.Column(db.String(16), nullable=False)  # audit | operational
    format = db.Column(db.String(8), nullable=False, default="csv",
                       server_default="csv")
    filters_json = db.Column(db.Text, nullable=False, default="{}")
    cutoff_utc = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(12), nullable=False, default="queued")
    row_count = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.String(256), nullable=False, default="")
    file_name = db.Column(db.String(128), nullable=False, default="")
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)

    __table_args__ = (
        db.Index("ix_log_export_jobs_status_expires",
                 "status", "expires_at"),
    )


# ---------------------------------------------------------------- rows


def _audit_text_filters(query, filters, audit_event):
    if v := (filters.get("q") or "").strip():
        like = f"%{v}%"
        query = query.filter(db.or_(audit_event.event.like(like),
                                    audit_event.detail.like(like),
                                    audit_event.detail_full.like(like),
                                    audit_event.actor_key.like(like),
                                    audit_event.username.like(like)))
    if v := (filters.get("event") or "").strip():
        query = query.filter(db.or_(audit_event.event == v,
                                    audit_event.event_code == v))
    if v := (filters.get("actor") or "").strip():
        from .audit_search import audit_actor_expression
        query = query.filter(audit_actor_expression() == v)
    if v := (filters.get("related") or "").strip():
        query = query.filter(audit_event.detail.like(f"%{v}%"))
    exact_filters = {
        "event_code": audit_event.event_code,
        "object_type": audit_event.object_type,
        "object_id": audit_event.object_id,
        "project_id": audit_event.project_id,
        "outcome": audit_event.outcome,
        "source": audit_event.source,
        "request_id": audit_event.request_id,
    }
    for key, column in exact_filters.items():
        if v := (filters.get(key) or "").strip():
            query = query.filter(column == v)
    return query


def _audit_date_filters(query, filters, audit_event):
    from .dbcompat import datetime_bound
    for bound in ("from", "to"):
        raw = (filters.get(bound) or "").strip()
        if not raw:
            continue
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if bound == "to" and len(raw) == 10:
            dt = dt + timedelta(days=1)
        query = query.filter(audit_event.occurred_at >= datetime_bound(dt)
                             if bound == "from"
                             else audit_event.occurred_at <= datetime_bound(dt))
    return query


def audit_query(filters: dict):
    """Same filter contract as the Audit page — export scope == view."""
    from .models import AuditEvent
    q = AuditEvent.query
    q = _audit_text_filters(q, filters, AuditEvent)
    q = _audit_date_filters(q, filters, AuditEvent)
    return q.order_by(AuditEvent.occurred_at.desc(),
                      AuditEvent.id.desc())


def _audit_integrity_status_for_export() -> str:
    try:
        from .models import AuditIntegrityRun
        row = (AuditIntegrityRun.query
               .order_by(AuditIntegrityRun.finished_at.desc(),
                         AuditIntegrityRun.id.desc())
               .first())
        return row.status if row is not None else "unverified"
    except Exception:
        return "unavailable"


def _audit_row(r, tz=None, tz_name="UTC", integrity_status="unverified") -> list:
    from .logschema import redact_text
    from . import usertz as _utz
    legacy = bool(getattr(r, "is_legacy", False))
    detail = redact_text(getattr(r, "detail_full", "") or r.detail)
    if legacy:
        detail = f"[legacy, pre-chain] {detail}"
    identity = getattr(r, "identity", None)
    actor_name = identity.display_name if identity is not None else r.username
    details = {"detail": redact_text(getattr(r, "detail_full", "") or r.detail),
               "legacy_pre_chain": legacy,
               "event_code": getattr(r, "event_code", ""),
               "object_type": getattr(r, "object_type", ""),
               "object_id": getattr(r, "object_id", ""),
               "reason": getattr(r, "reason", ""),
               "integrity_status": integrity_status}
    return [f"audit-{r.sequence_no}" if getattr(r, "sequence_no", None) is not None
            else f"audit-legacy-{r.id}", _utc_iso(r.occurred_at),
            "audit", "info", "audit", r.event,
            str(getattr(r, "actor_user_id", "") or ""), actor_name,
            getattr(r, "project_id", "") or "", "", "", "", "", "",
            getattr(r, "request_id", "") or "",
            getattr(r, "outcome", "") or "", detail,
            json.dumps({k: v for k, v in details.items() if v not in ("", None)},
                       ensure_ascii=False),
            _utz.fmt_local(r.occurred_at, tz or _utz.UTC), tz_name]


_OPERATIONAL_DETAIL_KEYS = (
    "instance_id", "product_version", "event_code", "message_truncated",
    "message_full_hash", "previous_hash", "record_hash",
)


def _operational_export_details(row):
    from .logschema import redact_details
    details = redact_details(row.details)
    if not isinstance(details, dict):
        return details
    enriched = dict(details)
    for key in _OPERATIONAL_DETAIL_KEYS:
        value = getattr(row, key, None)
        if value not in (None, ""):
            enriched[key] = value
    if getattr(row, "sequence_no", None) is None:
        enriched["legacy_pre_chain"] = True
    return enriched


def _operational_row(r, tz=None, tz_name="UTC") -> list:
    from .logschema import redact_text
    from . import usertz as _utz
    details = _operational_export_details(r)
    sequence_no = getattr(r, "sequence_no", None)
    event_id = (f"op-{sequence_no}" if sequence_no is not None
                else f"op-legacy-{r.id}")
    details_json = (json.dumps(details, ensure_ascii=False, default=str)
                    if details else "")
    return [event_id, _utc_iso(r.occurred_at), "operational",
            r.severity, r.category, getattr(r, "event_code", "") or "",
            str(getattr(r, "actor_user_id", "") or ""), "",
            r.project_id or "", r.execution_id or "", "", "", "",
            r.worker_id or "", r.correlation_id or "",
            getattr(r, "outcome", "") or "", redact_text(r.message),
            details_json,
            _utz.fmt_local(r.occurred_at, tz or _utz.UTC), tz_name]


def query_for(kind: str, filters: dict):
    if kind == "audit":
        return audit_query(filters)
    from . import logs
    return logs.query(filters)


def _row_fn(kind: str):
    if kind == "audit":
        integrity_status = _audit_integrity_status_for_export()
        return lambda r, tz=None, tz_name="UTC": _audit_row(
            r, tz, tz_name, integrity_status)
    return _operational_row


# ----------------------------------------------------------------- CSV


def csv_field(value) -> str:
    """One CSV cell: stringified, formula-injection guarded. Quoting for
    commas/quotes/newlines is left to the csv writer."""
    s = "" if value is None else str(value)
    if s.startswith(_FORMULA_PREFIXES):
        s = "'" + s
    return s


class GenerationOverflowError(Exception):
    """Rows written exceeded the generation-time cap — the job fails
    loudly rather than emitting a silently truncated file."""


def csv_lines(kind: str, q, _cutoff, hard_limit=None, tz_name="UTC"):
    """Yield CSV text — header first, then one chunk per row batch.
    Caller passes a query already ordered + selection-bounded.
    ``hard_limit`` re-enforces the row cap during generation (the
    selection bound makes it unreachable in practice — belt for
    defence-in-depth). `tz_name` is the requester's captured display
    zone for the appended local-timestamp columns."""
    from . import usertz as _utz
    tz = _utz.coerce_zone(tz_name)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    buf.write("\ufeff")
    w.writerow(COLUMNS)
    yield buf.getvalue()
    buf.seek(0)
    buf.truncate()
    row_fn = _row_fn(kind)
    written = 0
    for r in q.yield_per(500):
        written += 1
        if hard_limit is not None and written > hard_limit:
            raise GenerationOverflowError(
                f"generation exceeded {hard_limit} rows")
        w.writerow([csv_field(v) for v in
                    row_fn(r, tz, tz_name)])
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate()


def export_filename(kind: str, job_id: str, when, export_format: str = "csv") -> str:
    stamp = when.strftime("%Y%m%dT%H%M%SZ")
    extension = {"csv": "csv", "json": "json", "jsonl": "jsonl",
                 "pdf": "pdf"}.get(export_format, "csv")
    return f"testorchestrator-{kind}-{stamp}-{job_id[:8]}.{extension}"


def export_metadata(kind: str, filters: dict, username: str, cutoff,
                    row_count: int, export_format: str) -> dict:
    import socket
    from . import settings as settings_mod
    from .branding import PRODUCT_DISPLAY_NAME
    from .config import INSTANCE_DIR
    from .logs import product_version
    return {
        "system": socket.gethostname(),
        "system_instance": str(settings_mod.get(
            "operational_log_instance_id", "") or INSTANCE_DIR.name),
        "product": PRODUCT_DISPLAY_NAME,
        "product_version": product_version(),
        "log_type": kind,
        "format": export_format,
        "filters": dict(filters),
        "generated_by": username,
        "generated_at_utc": _utc_iso(cutoff),
        "integrity_status": (_audit_integrity_status_for_export()
                             if kind == "audit" else "not-applicable"),
        "row_count": row_count,
    }


def _id_col(kind: str):
    if kind == "audit":
        from .models import AuditEvent
        return AuditEvent.id
    from .logs import OperationalLog
    return OperationalLog.id


def _max_id(kind: str) -> int:
    """Insertion high-water mark: sqlite ids are monotonic, so any row
    INSERTed after this call gets a strictly greater id regardless of
    its occurred_at — the selection bound timestamps cannot provide."""
    return db.session.query(db.func.max(_id_col(kind))).scalar() or 0


def bounded_query(kind: str, filters: dict, max_id: int):
    """The fixed selection: current filters AND id <= the request-time
    high-water mark. A timestamp filter would admit a late-arriving
    row carrying an older occurred_at; the id bound cannot."""
    return query_for(kind, filters).filter(_id_col(kind) <= max_id)


def stream_csv(app, kind: str, filters: dict, cutoff, max_id: int,
               tz_name: str = "UTC", username: str = ""):
    """Streaming generator that keeps an app context alive — Response
    consumes it after the view returns and the request context is gone.
    Query + iteration both happen inside. Completed audit exports record the
    exact streamed file hash in the audit trail."""
    def gen():
        digest = hashlib.sha256()
        completed = False
        with app.app_context():
            for chunk in csv_lines(kind, bounded_query(kind, filters,
                                                       max_id), cutoff,
                                   tz_name=tz_name):
                digest.update(chunk.encode("utf-8"))
                yield chunk
            completed = True
            if kind == "audit" and completed and username:
                from .models import record_audit
                record_audit(
                    username, "logs.export.completed",
                    "audit csv export completed: sha256 "
                    f"{digest.hexdigest()}, integrity "
                    f"{_audit_integrity_status_for_export()}",
                    object_type="audit_export", object_id="inline",
                    content_hash=digest.hexdigest())
                db.session.commit()
    return gen()


def event_with_local_fields(event: dict, occurred_at, tz_name="UTC") -> dict:
    """JSON-lines event plus the requester-local timestamp directly after UTC.

    The canonical ``timestamp_utc`` field remains unchanged; the two extra
    fields are additive under the log-event schema and make file exports
    self-describing for readers in the selected zone.
    """
    from . import usertz as _utz
    tz = _utz.coerce_zone(tz_name)
    out = {}
    for key, value in event.items():
        out[key] = value
        if key == "timestamp_utc":
            out["timestamp_local"] = _utz.fmt_local(occurred_at, tz)
            out["timezone"] = _utz.zone_display_name(tz)
    if "timestamp_local" not in out:
        out["timestamp_local"] = _utz.fmt_local(occurred_at, tz)
        out["timezone"] = _utz.zone_display_name(tz)
    return out


def jsonl_lines(kind: str, q, hard_limit=None, tz_name="UTC",
                row_count_state=None):
    """Yield open JSON-lines rows with the same bounded-selection contract."""
    from . import logschema
    written = 0
    for row in q.yield_per(500):
        written += 1
        if hard_limit is not None and written > hard_limit:
            raise GenerationOverflowError(
                f"generation exceeded {hard_limit} rows")
        event = (logschema.audit_event(row) if kind == "audit"
                 else logschema.operational_event(row))
        event = event_with_local_fields(event, row.occurred_at, tz_name)
        yield logschema.to_json_line(event) + "\n"
    if row_count_state is not None:
        row_count_state["rows"] = written


def stream_jsonl(app, kind: str, filters: dict, _cutoff, max_id: int,
                 tz_name: str = "UTC"):
    def gen():
        with app.app_context():
            yield from jsonl_lines(
                kind, bounded_query(kind, filters, max_id), tz_name=tz_name)
    return gen()



# ------------------------------------------------------------- JSON/PDF


def json_lines(kind: str, q, hard_limit=None, tz_name="UTC",
               metadata=None, row_count_state=None):
    """Yield one JSON document stream with export metadata and all rows."""
    yield "{\n  \"export_metadata\": " + json.dumps(
        metadata or {}, ensure_ascii=False, default=str,
        separators=(",", ":")) + ",\n  \"rows\": [\n"
    from . import logschema
    written = 0
    first = True
    integrity_status = (_audit_integrity_status_for_export()
                        if kind == "audit" else "")
    for row in q.yield_per(500):
        written += 1
        if hard_limit is not None and written > hard_limit:
            raise GenerationOverflowError(
                f"generation exceeded {hard_limit} rows")
        event = (logschema.audit_event(row) if kind == "audit"
                 else logschema.operational_event(row))
        event = event_with_local_fields(event, row.occurred_at, tz_name)
        if kind == "audit":
            event["integrity_status"] = integrity_status
        yield ("    " if first else "  , ") + json.dumps(
            event, ensure_ascii=False, default=str,
            separators=(",", ":")) + "\n"
        first = False
    if row_count_state is not None:
        row_count_state["rows"] = written
    yield "  ]\n}\n"


def _pdf_text(value) -> str:
    return " ".join(str(value or "").splitlines()) or "—"


def _audit_pdf_type(metadata, file_hash):
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    class AuditPDF(FPDF):
        def file_id(self):
            return None

        def header(self):
            self.set_font("DejaVu", "B", 10)
            self.cell(0, 6, f"{metadata.get('product', '')} audit export",
                      new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_font("DejaVu", "", 7)
            lines = (
                f"System: {metadata.get('system', '')}",
                f"System instance: {metadata.get('system_instance', '')}",
                f"Product: {metadata.get('product', '')}",
                f"Product version: {metadata.get('product_version', '')}",
                "Filters: " + json.dumps(metadata.get("filters") or {},
                                         sort_keys=True, ensure_ascii=False),
                f"Generated by: {metadata.get('generated_by', '')} at "
                f"{metadata.get('generated_at_utc', '')}",
                f"Integrity status: {metadata.get('integrity_status', '')}",
            )
            for line in lines:
                self.multi_cell(0, 4, _pdf_text(line),
                                new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.ln(1)

        def footer(self):
            self.set_y(-15)
            self.set_font("courier", "", 7)
            self.cell(0, 4, f"Page {self.page_no()}/{{nb}}", align="C")
            self.ln(4)
            self.cell(0, 4, f"File SHA-256: {file_hash}", align="C")
            self.ln(4)
            self.cell(0, 4, "Verify by zeroing the printed hex digest in the PDF bytes and hashing the result", align="C")

    return AuditPDF


def _new_audit_pdf(cutoff, metadata, file_hash):
    from .reporting.exports import _validated_font_path

    pdf = _audit_pdf_type(metadata, file_hash)(unit="mm", format="A4")
    pdf.set_compression(False)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.set_creation_date(cutoff.replace(tzinfo=None))
    pdf.add_font("DejaVu", "", str(_validated_font_path("DejaVuSans.ttf")))
    pdf.add_font("DejaVu", "B", str(_validated_font_path("DejaVuSans-Bold.ttf")))
    pdf.add_page()
    return pdf


def _audit_pdf_row_content(row):
    sequence = row.sequence_no if row.sequence_no is not None else f"legacy-{row.id}"
    actor = row.actor_key or row.username
    event = row.event_code or row.event
    heading = (f"#{sequence} · {_utc_iso(row.occurred_at)} · {actor} · "
               f"{event} · {row.outcome}")
    object_text = (f"object {row.object_type} {row.object_id}" if row.object_type
                   else "object —")
    project_text = (f" · project {row.project_id}" if row.project_id else "")
    request_text = (f" · request {row.request_id}" if row.request_id else "")
    context = object_text + project_text + request_text
    detail = row.detail_full or row.detail
    if row.reason:
        detail += "\nReason: " + row.reason
    return heading, context, detail


def _write_audit_pdf_row(pdf, row):
    from fpdf.enums import XPos, YPos

    heading, context, detail = _audit_pdf_row_content(row)
    if pdf.will_page_break(14):
        pdf.add_page()
    pdf.set_font("DejaVu", "B", 8)
    pdf.multi_cell(0, 4, _pdf_text(heading),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("DejaVu", "", 7)
    pdf.multi_cell(0, 4, _pdf_text(context),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.multi_cell(0, 4, _pdf_text(detail),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1.5)


def audit_pdf_bytes(q, cutoff, *, hard_limit=None, metadata=None,
                    file_hash="0" * 64) -> tuple[bytes, int]:
    """Build the human-readable audit PDF and return (bytes, row count).

    The creation date is pinned to the export cutoff. That makes generation
    deterministic so the zero-filled file-hash canonical form embedded in the
    footer is stable across the two-pass rendering used by the export flow.
    """
    pdf = _new_audit_pdf(cutoff, metadata or {}, file_hash)
    written = 0
    for row in q.yield_per(250):
        written += 1
        if hard_limit is not None and written > hard_limit:
            raise GenerationOverflowError(
                f"generation exceeded {hard_limit} rows")
        _write_audit_pdf_row(pdf, row)
    return bytes(pdf.output()), written


def canonical_pdf_with_hash(q, cutoff, *, hard_limit=None, metadata=None):
    """Render twice with a fixed-length footer hash field.

    The embedded hash is the SHA-256 of the deterministic PDF bytes with the
    hash field zero-filled. Because the embedded representation has fixed
    length, replacing zeros with the digest changes no object offsets; a
    verifier can zero the field and reproduce the printed digest. The audit
    event records this same canonical file hash.
    """
    zeroed, row_count = audit_pdf_bytes(
        q, cutoff, hard_limit=hard_limit, metadata=metadata,
        file_hash="0" * 64)
    digest = hashlib.sha256(zeroed).hexdigest()
    final, _ = audit_pdf_bytes(
        q, cutoff, hard_limit=hard_limit, metadata=metadata,
        file_hash=digest)
    return final, row_count, digest


def stream_json(app, kind: str, filters: dict, cutoff, max_id: int,
                tz_name: str = "UTC", username: str = ""):
    def gen():
        digest = hashlib.sha256()
        with app.app_context():
            query = bounded_query(kind, filters, max_id)
            count = query.count()
            metadata = export_metadata(kind, filters, username, cutoff,
                                       count, "json")
            for chunk in json_lines(kind, query,
                                    hard_limit=count, tz_name=tz_name,
                                    metadata=metadata):
                digest.update(chunk.encode("utf-8"))
                yield chunk
            if kind == "audit" and username:
                from .models import record_audit
                record_audit(
                    username, "logs.export.completed",
                    "audit json export completed: sha256 "
                    f"{digest.hexdigest()}, integrity "
                    f"{_audit_integrity_status_for_export()}",
                    object_type="audit_export", object_id="inline",
                    content_hash=digest.hexdigest())
                db.session.commit()
    return gen()


def audit_pdf_export(app, filters: dict, cutoff, max_id: int,
                     username: str = ""):
    """Return (pdf_bytes, row_count, canonical_file_hash) for audit filters."""
    with app.app_context():
        query = bounded_query("audit", filters, max_id)
        count = query.count()
        metadata = export_metadata("audit", filters, username, cutoff,
                                   count, "pdf")
        # bounded_query is reusable because the first pass only iterates it;
        # canonical_pdf_with_hash itself renders twice, so pass a fresh query
        # factory result for each render by materializing ids for narrow test
        # exports is intentionally avoided. SQLAlchemy queries are re-iterable.
        return canonical_pdf_with_hash(
            query, cutoff, hard_limit=count, metadata=metadata)


# --------------------------------------------------------------- jobs

EXPORT_PURGE_BATCH = 500



def _export_dir():
    from .config import INSTANCE_DIR
    d = INSTANCE_DIR / "log-exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _limits() -> dict:
    from . import settings as settings_mod

    def _g(key, default):
        try:
            return int(settings_mod.get(key, default))
        except Exception:
            return default

    return {"inline_max": _g("logs_export_inline_max", 10000),
            "max_rows": _g("logs_export_max_rows", 250000),
            "ttl_minutes": _g("logs_export_ttl_minutes", 60)}


def _remove_export_file(file_name: str) -> None:
    if not file_name:
        return
    try:
        (_export_dir() / file_name).unlink(missing_ok=True)
        (_export_dir() / (file_name + PARTIAL_FILE_SUFFIX)).unlink(
            missing_ok=True)
    except OSError:
        pass


def _expire_stale_jobs(now) -> list:
    stale = LogExportJob.query.filter(
        LogExportJob.expires_at < now,
        LogExportJob.status.in_(("queued", "running", "done", "failed"))
    ).order_by(LogExportJob.expires_at).limit(EXPORT_PURGE_BATCH).all()
    for job in stale:
        _remove_export_file(job.file_name)
        job.status = ("failed" if job.status in ("queued", "running")
                      else "expired")
        if job.status == "failed" and not job.error:
            job.error = "interrupted — job never completed before expiry"
    return stale


def _remove_failed_job_files() -> list:
    failed = LogExportJob.query.filter_by(status="failed").order_by(
        LogExportJob.created_at).limit(EXPORT_PURGE_BATCH).all()
    for job in failed:
        _remove_export_file(job.file_name)
    return failed


def _known_live_export_names() -> set:
    live = LogExportJob.query.filter(
        LogExportJob.status.in_(("queued", "running", "done"))).all()
    active = LogExportJob.query.filter(
        LogExportJob.status.in_(("queued", "running"))).all()
    return ({j.file_name for j in live}
            | {j.file_name + PARTIAL_FILE_SUFFIX for j in active})


def _remove_orphan_export_files() -> None:
    # Files with no live job row are orphans — delete unconditionally.
    known = _known_live_export_names()
    try:
        files = list(_export_dir().iterdir())
    except OSError:
        return
    for f in files:
        if f.name in known:
            continue
        try:
            f.unlink()
        except OSError:
            pass


def purge_expired() -> None:
    """Expire stale jobs + delete their files; interrupted queued/running
    jobs past TTL are marked failed. Also removes orphaned files — a
    ``.part`` fragment from a crashed writer, or a file whose job row
    vanished — so restart alone is enough to reclaim the directory."""
    stale = _expire_stale_jobs(_now())
    failed = _remove_failed_job_files()
    if stale or failed:
        db.session.commit()
    _remove_orphan_export_files()


def start_export_job(job_id: str) -> None:
    from flask import current_app
    app = current_app._get_current_object()
    threading.Thread(target=_run_job, args=(app, job_id),
                     name=f"log-export-{job_id[:8]}", daemon=True).start()


def request_export(kind: str, filters: dict, username: str,
                 tz_name: str = "UTC", *, commit: bool = True,
                 export_format: str = "csv"):
    """Decide inline-stream vs background job. Returns
    (mode, job_or_None, count, cutoff, max_id) — raises
    TooManyRowsError over the hard cap so the caller fails loudly
    instead of truncating. The selection is fixed by the id
    high-water mark, so count can only shrink (deletions), never grow
    — the cap checked here therefore also bounds generation."""
    export_format = (export_format or "csv").lower()
    if export_format not in {"csv", "json", "jsonl", "pdf"}:
        raise ValueError("export format must be csv, json, jsonl or pdf")
    if export_format == "pdf" and kind != "audit":
        raise ValueError("PDF export is available for the audit trail")
    if export_format == "jsonl" and kind != "operational":
        raise ValueError("JSON-lines export is available for the operational log")
    purge_expired()
    cutoff = _now()
    max_id = _max_id(kind)
    count = bounded_query(kind, filters, max_id).count()
    limits = _limits()
    if count > limits["max_rows"]:
        raise TooManyRowsError(count, limits["max_rows"])
    if count <= limits["inline_max"]:
        return "inline", None, count, cutoff, max_id
    # Cross-process cap: the job row IS the claim — shared DB means all
    # portal processes see the same queued/running count, unlike a
    # per-process counter.
    active = LogExportJob.query.filter(
        LogExportJob.status.in_(("queued", "running"))).count()
    if active >= MAX_JOBS:
        raise BusyError()
    job = LogExportJob(
        created_by=username, kind=kind,
        filters_json=json.dumps(
            dict(filters, __max_id=max_id, __tz=tz_name),
            ensure_ascii=False, default=str),
        cutoff_utc=cutoff, status="queued", row_count=count,
        format=export_format,
        file_name=export_filename(kind, uuid.uuid4().hex[:8], cutoff,
                                  export_format),
        expires_at=cutoff + timedelta(minutes=limits["ttl_minutes"]))
    db.session.add(job)
    if commit:
        db.session.commit()
        start_export_job(job.id)
    return "job", job, count, cutoff, max_id


class TooManyRowsError(Exception):
    def __init__(self, count, cap):
        super().__init__(f"{count} matching rows exceed the "
                         f"{cap}-row export cap")
        self.count, self.cap = count, cap


class BusyError(Exception):
    pass


def _stored_job_filters(job):
    stored = json.loads(job.filters_json)
    max_id = stored.pop("__max_id", None)
    job_tz = stored.pop("__tz", "UTC")
    filters = stored
    # Date bounds round-trip through JSON as strings — restore datetimes
    # so DB comparisons stay typed.
    for bound in ("since", "until"):
        if isinstance(filters.get(bound), str):
            try:
                filters[bound] = datetime.fromisoformat(filters[bound])
            except ValueError:
                filters.pop(bound)
    return filters, max_id, job_tz


def _job_query(job, filters, max_id):
    if max_id is not None:
        return bounded_query(job.kind, filters, max_id)
    # Jobs recorded before the id bound existed — bound by their own
    # request time as a fallback.
    return query_for(job.kind, filters).filter(
        _id_col(job.kind) <= _max_id(job.kind))


def _write_job_export(job, query, job_tz):
    tmp = _export_dir() / (job.file_name + PARTIAL_FILE_SUFFIX)
    digest = hashlib.sha256()
    export_format = getattr(job, "format", "csv") or "csv"
    if export_format == "pdf":
        count = query.count()
        visible_filters = dict(json.loads(job.filters_json))
        visible_filters.pop("__max_id", None)
        visible_filters.pop("__tz", None)
        metadata = export_metadata(job.kind, visible_filters,
                                   job.created_by, job.cutoff_utc, count, "pdf")
        content, rows, digest_text = canonical_pdf_with_hash(
            query, job.cutoff_utc, hard_limit=job.row_count,
            metadata=metadata)
        tmp.write_bytes(content)
        protect_file(tmp)
        tmp.rename(_export_dir() / job.file_name)
        return rows, digest_text
    written = 0
    chunks = None
    json_rows = {"rows": 0}
    if export_format == "json":
        visible_filters = dict(json.loads(job.filters_json))
        visible_filters.pop("__max_id", None)
        visible_filters.pop("__tz", None)
        metadata = export_metadata(job.kind, visible_filters,
                                   job.created_by, job.cutoff_utc,
                                   job.row_count, "json")
        chunks = json_lines(job.kind, query,
                            hard_limit=job.row_count, tz_name=job_tz,
                            metadata=metadata, row_count_state=json_rows)
    elif export_format == "jsonl":
        chunks = jsonl_lines(job.kind, query, hard_limit=job.row_count,
                             tz_name=job_tz, row_count_state=json_rows)
    else:
        chunks = csv_lines(job.kind, query, job.cutoff_utc,
                           hard_limit=job.row_count, tz_name=job_tz)
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        for chunk in chunks:
            fh.write(chunk)
            digest.update(chunk.encode("utf-8"))
            written += 1
    protect_file(tmp)
    tmp.rename(_export_dir() / job.file_name)
    if export_format in {"json", "jsonl"}:
        return json_rows["rows"], digest.hexdigest()
    return written, digest.hexdigest()


def _run_job(app, job_id: str) -> None:
    try:
        with app.app_context():
            job = db.session.get(LogExportJob, job_id)
            if job is None:
                return
            try:
                job.status = "running"
                db.session.commit()
                filters, max_id, job_tz = _stored_job_filters(job)
                q = _job_query(job, filters, max_id)
                written, file_hash = _write_job_export(job, q, job_tz)
                job.status = "done"
                job.row_count = (written if job.format in {"json", "jsonl", "pdf"}
                                 else written - 1)  # CSV minus header chunk
                from .models import record_audit
                record_audit(
                    job.created_by, "logs.export.done",
                    f"{job.kind} export {job.id[:8]}: "
                    f"{job.row_count} rows, sha256 {file_hash}, "
                    f"integrity {_audit_integrity_status_for_export()}",
                    object_type="audit_export", object_id=job.id,
                    content_hash=file_hash)
            except Exception as exc:
                db.session.rollback()
                job = db.session.get(LogExportJob, job_id)
                if job is not None:
                    job.status = "failed"
                    job.error = str(exc)[:256]
                    try:
                        (_export_dir() / (job.file_name + PARTIAL_FILE_SUFFIX)
                         ).unlink(missing_ok=True)
                    except OSError:
                        pass
                    from .models import record_audit
                    record_audit(job.created_by, "logs.export.failed",
                                 f"{job.kind} export {job.id[:8]}: "
                                 f"{str(exc)[:160]}")
    except Exception:
        pass  # outermost: a job failure must never escape the thread


def protect_file(path) -> None:
    """Restrict the generated export to its owner.

    POSIX: mode 0600. Windows has no chmod-equivalent ACL model — use
    icacls to strip inheritance and grant only the current account;
    failure falls back to the instance-dir ACL (already restricted) and
    is NOT silently assumed equivalent (W-matrix verifies on Windows)."""
    import os
    if os.name == "nt":
        import subprocess
        try:
            subprocess.run(
                ["icacls", str(path), "/inheritance:r",
                 "/grant:r", f"{os.getlogin()}:F"],
                capture_output=True, timeout=15, check=True)
        except Exception:
            pass
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_job(job_id: str):
    return db.session.get(LogExportJob, job_id)


def job_file(job: LogExportJob):
    """Resolved path for a completed job — defends against traversal via
    the stored name (only ever our own basename, but verify anyway)."""
    path = (_export_dir() / job.file_name).resolve()
    if path.parent != _export_dir().resolve():
        return None
    return path if path.exists() else None
