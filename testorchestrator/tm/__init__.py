"""Test Management module (spec §7+) — manual and hybrid test management.

Delivered as part of the existing application: route groups, templates,
services and models inside the existing Python package (INF-02). The
module's routes attach to ``tm_bp``; every endpoint is owned by the TM
module in the module registry, so a switched-off module answers with the
"module disabled" response (OFF-02) and renders no navigation.
"""

from flask import Blueprint

tm_bp = Blueprint("tm", __name__, url_prefix="/tm",
                  template_folder="templates")
