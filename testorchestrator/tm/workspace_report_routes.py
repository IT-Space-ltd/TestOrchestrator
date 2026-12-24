"""Project-independent Drumlin reports."""

from flask import abort, render_template, request
from flask_login import current_user, login_required

from .. import usertz
from ..models import record_audit
from . import tm_bp
from .document_exports import (OUTPUT_FORMATS, build_document_output,
                               document_branding, document_filename)
from .document_jobs import safe_document_response, validate_format
from .models import TMProjectStatus
from .workspace_reports import (build_workspace_report_content,
                                collect_workspace_overview)

WORKSPACE_REPORT_OBJECT_ID = "workspace-cross-project"


def _filter_values_for_request():
    # Filtered pages submit exports back to the same query-string URL. Direct
    # POSTs (including API-style clients) may instead carry the same whitelisted
    # fields in the form body; project filters never widen the SQL sight gate.
    if request.method == "POST" and not any(
            key in request.args for key in ("q", "status", "archived")):
        return request.form
    return request.args


def _requested_export_format():
    if request.method == "POST":
        return request.form.get("format")
    return request.args.get("format")


def _deliver_workspace_report_export(overview, export_format):
    # Match plan-report deep-link behaviour: GET may produce lightweight CSV,
    # while document formats are explicit POSTs because generation is work.
    if request.method != "POST" and export_format != "csv":
        abort(405)
    try:
        export_format = validate_format(export_format)
    except ValueError:
        abort(400)
    content = build_workspace_report_content(overview)
    content.setdefault("timezone", usertz.zone_name(current_user))
    data = build_document_output(content, export_format, document_branding())
    row_count = len((content.get("export_table") or {}).get("rows") or [])
    record_audit(
        current_user.username, "tm.workspace_report.exported",
        f"cross-project overview [{export_format}] rows={row_count}",
        event_code="tm.object_exported", object_type="report",
        object_id=WORKSPACE_REPORT_OBJECT_ID, project_id="",
        outcome="success", source="ui")
    return safe_document_response(
        data, document_filename(content, export_format),
        OUTPUT_FORMATS[export_format][1])


@tm_bp.route("/reports", methods=["GET", "POST"])
@login_required
def workspace_reports():
    """Cross-project reporting surface rooted in the Drumlin workspace."""
    overview = collect_workspace_overview(
        current_user, _filter_values_for_request())
    export_format = _requested_export_format()
    if export_format:
        return _deliver_workspace_report_export(overview, export_format)
    if request.method == "POST":
        abort(400)
    return render_template(
        "tm/workspace_reports.html", overview=overview,
        status_choices=[(status.value, status.label)
                        for status in TMProjectStatus],
        export_formats=OUTPUT_FORMATS, branding=document_branding())
