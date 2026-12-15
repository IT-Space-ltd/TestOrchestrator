"""Live Markdown preview endpoint (delta D15).

The browser sends only the text being edited; the response is rendered by the
same server-side sanitizer used by detail pages, print output and documents.
Keeping rendering server-side avoids a second client Markdown implementation
and prevents the preview from becoming a raw-HTML injection path.
"""

from flask import abort, jsonify, request
from flask_login import login_required

from . import tm_bp
from .attachment_models import OBJECT_TYPES
from .rich_text import render_markdown

MAX_PREVIEW_CHARS = 64 * 1024


@tm_bp.route("/rich-text-preview", methods=["POST"])
@login_required
def rich_text_preview():
    text = request.form.get("text") or ""
    if len(text) > MAX_PREVIEW_CHARS:
        abort(413)
    object_type = (request.form.get("object_type") or "").strip()
    object_id = (request.form.get("object_id") or "").strip()
    if object_type not in OBJECT_TYPES:
        object_type = ""
        object_id = ""
    return jsonify({
        "html": str(render_markdown(text, object_type or None,
                                    object_id or None)),
        "format": "tm-markdown-v1",
    })
