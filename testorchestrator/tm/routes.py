"""Test Management workspace routes — the module's shell.

Phase 1 delivers the workspace frame: home, projects list placeholder
and the workspace identity (WS-05). Functional areas land incrementally
on top of this shell; every route here is owned by the TM module in the
registry, so switching the module off blocks them all centrally
(OFF-02) without per-route checks.
"""

from flask import render_template
from flask_login import login_required

from ..modules import effective_tm_access
from . import tm_bp


def _tm_forbidden(user) -> bool:
    """Users without Test Management access never see TM pages, even
    when the module is on (ACC-03)."""
    return not effective_tm_access(user)


@tm_bp.before_request
def _require_tm_access():
    from flask import abort
    from flask_login import current_user
    if not current_user.is_authenticated:
        from flask import current_app
        return current_app.login_manager.unauthorized()
    if _tm_forbidden(current_user):
        abort(403)
    return None


@tm_bp.route("/")
@tm_bp.route("/home")
@login_required
def home():
    return render_template("tm/home.html")


@tm_bp.route("/projects")
@login_required
def projects():
    return render_template("tm/projects.html", projects=[])
