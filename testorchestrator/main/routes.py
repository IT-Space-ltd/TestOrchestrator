"""Main blueprint: dashboard, About (v1.7), notices, admin System pages."""

import json
from datetime import datetime, timedelta
from pathlib import Path

from flask import (Response, abort, current_app, flash, redirect,
                   render_template, request, send_from_directory, url_for)
from flask_login import current_user, login_required

from .. import settings as settings_mod
from ..audit import record_page_view
from ..branding import PRODUCT_DISPLAY_NAME
from ..config import BASE_DIR
from ..extensions import db
from ..models import AuditEvent, Role, record_audit
from ..network import access_links
from ..security import role_required
from . import main_bp

# Owner-provided, authoritative company text (v1.7). Do not add registration
# numbers, addresses, legal claims, or copyright wording without approval.
COMPANY_NAME = "IT-Space Kft."
COMPANY_HOMEPAGE = "https://it-space.info"
APP_NAME = PRODUCT_DISPLAY_NAME

# assets/branding/README.md tracks approval status. The official
# owner-supplied logo (iT-space-logo-400x400.png, RGBA, transparency
# preserved) replaces the development placeholder (AB07 resolved).
LOGO_APPROVED = True
LOGO_STATIC_PATH = "branding/iT-space-logo.png"


@main_bp.app_context_processor
def inject_about_context():
    """Make About content available in every authenticated template so the
    in-app About dialog renders server-side with no extra request (AB03)."""

    if not current_user.is_authenticated:
        return {}
    return {"about": about_context()}


def about_context():
    return {
        "app_name": APP_NAME,
        "company_name": COMPANY_NAME,
        "company_homepage": COMPANY_HOMEPAGE,
        "logo_path": LOGO_STATIC_PATH,
        "logo_approved": LOGO_APPROVED,
        "release": current_app.config["RELEASE_METADATA"],
        "is_admin": current_user.role == Role.ADMIN,
    }


@main_bp.route("/")
@login_required
def dashboard():
    # Approved navigation links are visible to every role; internal bind
    # details (Waitress host/port) are not exposed here (v1.8 §6).
    from .. import dashboard as dash
    from ..charts import outcome_trend, duration_trend
    period = request.args.get("days", type=int) or 30
    data = dash.snapshot(current_user, period_days=period)
    return render_template(
        "main/dashboard.html",
        links=access_links(settings_mod.all_settings()),
        data=data,
        period=period,
        outcome_fig=outcome_trend(data.get("series", [])),
        duration_fig=duration_trend(data.get("duration_series", [])),
        adv=_main_adv(current_user, request.args),
    )


def _main_adv(user, args):
    """Advanced-analytics payload for the dashboard (docs/
    analytics-counting.md). Rendered server-side for first paint;
    /dashboard/analytics serves the same payload as JSON/CSV."""
    from .. import analytics
    from ..charts import (project_outcome_bars, first_final_trend,
                          queue_wait_trend, activity_heatmap)
    days = max(1, min(int(args.get("days", 30, type=int) or 30),
                      analytics.MAX_PERIOD_DAYS))
    from .. import usertz as _utz
    tz = _utz.user_zone(user)
    data = analytics.main_analytics(user, days, tz=tz)
    cmp_mode = (args.get("cmp_mode") or "count")
    cmp_mode = "percent" if cmp_mode == "percent" else "count"
    queue_mode = (args.get("queue") or "both")
    if queue_mode not in ("wait", "turnaround", "both"):
        queue_mode = "both"
    act_mode = (args.get("activity") or "submitted")
    if act_mode not in ("submitted", "started"):
        act_mode = "submitted"
    w = data["queue_wait"] if queue_mode in ("wait", "both") else []
    t = data["turnaround"] if queue_mode in ("turnaround", "both") else []
    act_rows = (data["activity_submitted"] if act_mode == "submitted"
                else data["activity_started"])
    # Activity drill bounds are LOCAL-day dates (interpreted back in
    # the viewer's zone by the executions route — never server-local).
    from datetime import datetime as _dt, timedelta as _td, \
        timezone as _tz
    _today_l = _dt.now(_tz.utc).astimezone(tz).date()
    to_d = _today_l.isoformat()
    from_d = (_today_l - _td(days=days)).isoformat()
    merged = dict(data)
    merged["activity_rows"] = act_rows
    return {
        "data": merged,
        "cmp_mode": cmp_mode, "queue_mode": queue_mode,
        "act_mode": act_mode,
        "fig_comparison": project_outcome_bars(
            data["project_outcomes"], cmp_mode, from_d, to_d),
        "fig_first_final": first_final_trend(data["first_final"]),
        "fig_queue": queue_wait_trend(w, t),
        "fig_activity": activity_heatmap(act_rows, act_mode,
                                       from_d, to_d,
                                       zone=data["timezone"]),
        "activity_rows": act_rows,
    }


@main_bp.route("/dashboard/analytics")
@login_required
def dashboard_analytics():
    """Advanced-analytics JSON (or ?format=csv&chart=<key>) — fetched
    separately from the 5 s live poll; same project_allowed scope."""
    import csv
    import io
    from flask import jsonify
    adv = _main_adv(current_user, request.args)
    if request.args.get("format") == "csv":
        name = request.args.get("chart", "")
        d = adv["data"]
        rows_map = {
            "project_outcomes": (
                ["project", "project_id", "passed", "failed",
                 "incomplete", "none"],
                d["project_outcomes"]),
            "first_final": (
                ["day", "total", "first_passed", "final_passed",
                 "retried", "excluded"],
                d["first_final"]),
            "queue_wait": (["day", "n", "median", "p95"],
                           d["queue_wait"]),
            "turnaround": (["day", "n", "median", "p95"],
                           d["turnaround"]),
            "activity": (["dow", "hour", "count"],
                         adv["activity_rows"]),
        }
        if name not in rows_map:
            return jsonify({"error": "unknown chart"}), 404
        header, rows = rows_map[name]
        zone = d.get("timezone", "UTC")
        buf = io.StringIO()
        w = csv.DictWriter(
            buf, fieldnames=header + ["tz", "generated_at_utc",
                                      "generated_at_local"],
            extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({
                **r, "tz": zone,
                "generated_at_utc": d.get("generated_at", ""),
                "generated_at_local": d.get("generated_at_local", "")})
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition":
                                 f"attachment; filename={name}.csv"})
    return jsonify({"generated_at": adv["data"]["generated_at"],
                    "generated_at_local":
                        adv["data"]["generated_at_local"],
                    "timezone": adv["data"]["timezone"],
                    "period_days": adv["data"]["period_days"],
                    "tables": adv["data"],
                    "charts": {"comparison": json.loads(
                                   adv["fig_comparison"]),
                               "first_final": json.loads(
                                   adv["fig_first_final"]),
                               "queue": json.loads(adv["fig_queue"]),
                               "activity": json.loads(
                                   adv["fig_activity"])},
                    "cmp_mode": adv["cmp_mode"],
                    "queue_mode": adv["queue_mode"],
                    "act_mode": adv["act_mode"]})


@main_bp.route("/dashboard/data")
@login_required
def dashboard_data():
    """JSON snapshot for the dashboard's ~5 s near-real-time poll.

    Same visibility scope as the page — project_allowed() applies."""
    from flask import jsonify
    from .. import dashboard as dash
    period = request.args.get("days", type=int) or 30
    return jsonify(dash.snapshot(current_user, period_days=period))


@main_bp.route("/about")
@login_required
def about():
    """Dedicated About page — same content as the in-app About dialog.

    Reachable by every authenticated role (AB01). Rendering it performs no
    network access of its own (AB03).
    """

    return render_template("main/about.html")


@main_bp.route("/about/notices")
@login_required
def notices():
    """Locally bundled third-party notices/licences (AB05)."""

    licenses_dir = Path(BASE_DIR) / "3rdparty" / "licenses"
    license_files = sorted(p.name for p in licenses_dir.glob("*") if p.is_file())
    return render_template(
        "main/notices.html", license_files=license_files
    )


@main_bp.route("/3rdparty/<path:filename>")
@login_required
def thirdparty_file(filename):
    """Serve a single bundled third-party notice/licence file locally."""

    return send_from_directory(
        Path(BASE_DIR) / "3rdparty" / "licenses", filename
    )


@main_bp.route("/system/changelog")
@role_required(Role.ADMIN)
def changelog():
    """Admin-only: System -> Changelog (v1.7: may be linked from About for
    Admin, must not be exposed to other roles)."""

    record_page_view(current_user.username, "changelog")
    changelog_path = Path(BASE_DIR) / "CHANGELOG.md"
    try:
        changelog_text = changelog_path.read_text(encoding="utf-8")
    except OSError:
        changelog_text = ""
    return render_template("system/changelog.html",
                           changelog_html=_md_to_html(changelog_text))


class _ChangelogMarkdownRenderer:
    def __init__(self):
        import re
        self.re = re
        self.out = []
        self.in_list = False
        self.para = []
        self.li = None

    def inline(self, line):
        line = self.re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
        line = self.re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", line)
        line = self.re.sub(r"\*([^*]+)\*", r"<em>\1</em>", line)
        return self.re.sub(
            r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
            r'<a href="\2" rel="noopener noreferrer">\1</a>', line)

    def flush_li(self):
        if self.li is None:
            return
        subs = "".join(
            f"<li>{self.inline(' '.join(s))}</li>"
            for s in self.li["subs"])
        nested = f"<ul>{subs}</ul>" if subs else ""
        self.out.append(f"<li>{self.inline(self.li['text'])}{nested}</li>")
        self.li = None

    def flush_para(self):
        if self.para:
            self.out.append(f"<p>{self.inline(' '.join(self.para))}</p>")
            self.para = []

    def flush_list(self):
        if self.in_list:
            self.out.append("</ul>")
            self.in_list = False

    def flush_blocks(self):
        self.flush_li()
        self.flush_para()
        self.flush_list()

    def heading(self, line):
        match = self.re.match(r"^(#{1,3})\s+(.*)", line)
        if not match:
            return False
        self.flush_blocks()
        level = len(match.group(1)) + 1
        self.out.append(f"<h{level}>{self.inline(match.group(2))}</h{level}>")
        return True

    def horizontal_rule(self, line):
        if not self.re.match(r"^---+\s*$", line):
            return False
        self.flush_blocks()
        self.out.append("<hr>")
        return True

    def nested_bullet(self, match):
        self.flush_para()
        self.li["subs"].append([match.group(2).strip()])

    def bullet(self, line):
        match = self.re.match(r"^(\s*)[-*]\s+(.*)", line)
        if not match:
            return False
        indent = len(match.group(1).expandtabs(4))
        if indent >= 2 and self.li is not None:
            self.nested_bullet(match)
            return True
        self.flush_li()
        self.flush_para()
        if not self.in_list:
            self.out.append("<ul>")
            self.in_list = True
        self.li = {"text": match.group(2).strip(), "subs": []}
        return True

    def continuation(self, raw, line):
        if self.li is None:
            self.para.append(str(line).strip())
            return
        lead = len(raw) - len(raw.lstrip(" \t"))
        if self.li["subs"] and lead >= 4:
            self.li["subs"][-1].append(str(line).strip())
        else:
            self.li["text"] += " " + str(line).strip()

    def process_line(self, raw, escape):
        line = escape(raw)
        if not line.strip():
            self.flush_blocks()
            return
        if self.heading(line) or self.horizontal_rule(line) or \
                self.bullet(line):
            return
        self.continuation(raw, line)

    def render(self, text, escape):
        for raw in text.splitlines():
            self.process_line(raw, escape)
        self.flush_blocks()
        return "".join(self.out)


def _md_to_html(text: str) -> str:
    """Minimal escape-then-convert renderer for the bundled CHANGELOG:
    headings, bullets, code spans, bold, links, horizontal rules.
    Content is escaped FIRST so raw HTML in the file can't inject."""
    from markupsafe import escape
    if not text:
        return ""
    return _ChangelogMarkdownRenderer().render(text, escape)


AUDIT_PAGE_SIZE = 50


@main_bp.route("/system/audit")
@role_required(Role.ADMIN)
def audit():
    """Admin-only audit page — server-side search/filter/pagination over
    the stored safe fields (username, event, detail, occurred_at).
    Free-text search never touches stored secrets (none are stored in
    audit rows by design)."""

    record_page_view(current_user.username, "audit")
    filters = _audit_filters()
    # Same query object contract as the export — the page count and the
    # export count can never disagree.
    from .. import logexport
    q = logexport.audit_query(filters)
    page = max(1, request.args.get("page", 1, type=int) or 1)
    total = q.count()
    # Indexed, allow-listed sortable dimensions (GX-REV-10). Free-text q is
    # intentionally a narrowing convenience; exact governed searches use the
    # indexed structured fields rather than scanning unbounded text.
    sort_columns = {
        "actor": AuditEvent.actor_key,
        "event": AuditEvent.event_code,
        "object": AuditEvent.object_type,
        "project": AuditEvent.project_id,
        "outcome": AuditEvent.outcome,
        "source": AuditEvent.source,
        "request_id": AuditEvent.request_id,
        "date": AuditEvent.occurred_at,
    }
    sort = filters.get("sort") if filters.get("sort") in sort_columns else "date"
    direction = "asc" if filters.get("direction") == "asc" else "desc"
    column = sort_columns[sort]
    primary = column.asc() if direction == "asc" else column.desc()
    events = (q.order_by(primary, AuditEvent.id.asc()
                         if direction == "asc" else AuditEvent.id.desc())
               .offset((page - 1) * AUDIT_PAGE_SIZE)
               .limit(AUDIT_PAGE_SIZE).all())
    pages = max(1, -(-total // AUDIT_PAGE_SIZE))
    from urllib.parse import urlencode
    query_args = {key: value for key, value in filters.items() if value}
    query_string = urlencode(query_args)
    sort_base_query_string = urlencode({
        key: value for key, value in query_args.items()
        if key not in {"sort", "direction"}})
    export_query_string = urlencode({
        key: value for key, value in query_args.items()
        if key not in {"sort", "direction"}})
    return render_template(
        "system/audit.html", events=events, filters=filters,
        page=page, pages=pages, total=total, sort=sort,
        direction=direction, query_string=query_string,
        sort_base_query_string=sort_base_query_string,
        export_query_string=export_query_string)


def _audit_filters() -> dict:
    """Current Audit Trail filters — shared by the page and export.

    Date-only bounds are the viewer's local calendar days; they're
    converted to naive-UTC instant strings here so the shared query
    + the stored job filters bound the same instants."""
    from .. import usertz as _utz
    tz = _utz.request_tz()
    out = {
        "q": request.args.get("q", "").strip(),
        "event": request.args.get("event", "").strip(),
        "actor": request.args.get("actor", "").strip(),
        "related": request.args.get("related", "").strip(),
        "event_code": request.args.get("event_code", "").strip(),
        "object_type": request.args.get("object_type", "").strip(),
        "object_id": request.args.get("object_id", "").strip(),
        "project_id": request.args.get("project_id", "").strip(),
        "outcome": request.args.get("outcome", "").strip(),
        "source": request.args.get("source", "").strip(),
        "request_id": request.args.get("request_id", "").strip(),
        "sort": request.args.get("sort", "").strip(),
        "direction": request.args.get("direction", "").strip(),
        "from": request.args.get("from", "").strip(),
        "to": request.args.get("to", "").strip(),
    }
    for bound in ("from", "to"):
        raw = out[bound]
        if len(raw) == 10:
            try:
                lo, hi = _utz.local_day_bounds(raw, raw, tz)
            except ValueError:
                continue
            inst = lo if bound == "from" else hi
            out[bound] = inst.replace(tzinfo=None).isoformat()
    return out


@main_bp.route("/system/audit/export")
@login_required
def audit_export():
    """Export ALL audit rows matching the current filters — inline CSV
    when bounded, background job above the inline cap. Audited with
    filters + count (never content); never silently truncated. Audit-export
    rights are broader than system-audit viewing rights in the fixed matrix.
    """
    from .. import logexport
    from ..tm.permissions import audit_governance_capable
    if not audit_governance_capable(current_user, "audit.export"):
        abort(403)
    filters = _audit_filters()
    export_format = (request.args.get("format") or "csv").lower()
    if export_format not in {"csv", "json", "pdf"}:
        abort(400)
    try:
        from .. import usertz as _utz
        mode, job, count, cutoff, max_id = logexport.request_export(
            "audit", filters, current_user.username,
            tz_name=_utz.request_tz_name(), commit=False,
            export_format=export_format)
    except logexport.TooManyRowsError as exc:
        record_audit(current_user.username, "logs.export.denied",
                     f"audit export refused: {exc}")
        flash(f"Export refused: {exc}. Narrow the filters.", "error")
        endpoint = "main.audit" if current_user.role == Role.ADMIN else "tm.audit_reviews"
        return redirect(url_for(endpoint))
    except logexport.BusyError:
        flash("Another large export is still running — retry shortly.",
              "error")
        endpoint = "main.audit" if current_user.role == Role.ADMIN else "tm.audit_reviews"
        return redirect(url_for(endpoint))
    record_audit(
        current_user.username, "logs.export",
        f"audit {export_format} export: {count} rows, cutoff "
        f"{cutoff.isoformat()}, filters {json.dumps(filters)}"
        + (f", job {job.id}" if job else ""))
    if mode == "job":
        logexport.start_export_job(job.id)
        return redirect(url_for("system.log_export_status",
                                job_id=job.id))
    fname = logexport.export_filename("audit", "inline", cutoff, export_format)
    app = current_app._get_current_object()
    from .. import usertz as _utz
    if export_format == "json":
        return Response(logexport.stream_json(
            app, "audit", filters, cutoff, max_id,
            tz_name=_utz.request_tz_name(), username=current_user.username),
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition":
                     f"attachment; filename={fname}"})
    if export_format == "pdf":
        content, _rows, _file_hash = logexport.audit_pdf_export(
            app, filters, cutoff, max_id, username=current_user.username)
        from ..models import record_audit as _record_pdf_audit
        _record_pdf_audit(
            current_user.username, "logs.export.completed",
            "audit pdf export completed: canonical file sha256 "
            f"{_file_hash}, integrity "
            f"{logexport._audit_integrity_status_for_export()}",
            object_type="audit_export", object_id="inline",
            content_hash=_file_hash)
        db.session.commit()
        return Response(content, mimetype="application/pdf",
                        headers={"Content-Disposition":
                                 f"attachment; filename={fname}"})
    return Response(logexport.stream_csv(
        app, "audit", filters, cutoff, max_id,
        tz_name=_utz.request_tz_name(), username=current_user.username),
                    mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             f"attachment; filename={fname}"})
@main_bp.app_errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code=403,
                           message="You do not have access to this page."), 403


@main_bp.app_errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404,
                           message="Page not found."), 404
