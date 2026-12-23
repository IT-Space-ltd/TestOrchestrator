"""Project → Settings → CI Integrations (2.8.0).

Named, project-bound ingestion connections for the eight supported CI
systems. Management is restricted to Administrators (any project) and
Test Managers explicitly assigned to the project — enforced server-side
on every route, independent of what the UI renders. Testers and POs
cannot manage connections at all.

Each integration owns exactly one ingest-scope API token locked to the
integration's project: the credential physically cannot submit results
into any other project (token scope check + integration binding check +
project-membership check in the ingest endpoint). The token value is
shown once at creation/rotation and never stored — only its SHA-256.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import json
import secrets

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .branding import PRODUCT_DISPLAY_NAME
from .execution import (ApiToken, CiIntegration, Project, utcnow)
from .extensions import db
from .models import Role, record_audit
from .portal.forms import PlainForm
from .portal.routes import _project_or_404, portal_bp

PORTAL_PROJECT_DETAIL_ENDPOINT = "portal.project_detail"

PORTAL_CI_INTEGRATIONS = 'portal.ci_integrations'


def _ingest_token_secret_page(title, integration_name, plaintext, project_id):
    """Render the bearer secret in this POST response only; Flask flash
    storage is a signed client-side cookie and must never carry it."""
    return render_template(
        "system/one_time_secret.html", title=title,
        fields=(("Connection", integration_name),
                ("Bearer token", plaintext)),
        return_url=url_for(PORTAL_PROJECT_DETAIL_ENDPOINT,
                           project_id=project_id, tab='ci'))


SYSTEMS = {
    "jenkins": "Jenkins",
    "azure-devops": "Azure DevOps",
    "github-actions": "GitHub Actions",
    "gitlab-ci": "GitLab CI",
    "circleci": "CircleCI",
    "teamcity": "TeamCity",
    "bitbucket-pipelines": "Bitbucket Pipelines",
    "harness": "Harness",
}

# Copyable pipeline snippets. Placeholders: {base}, {project}, {token_hint}.
# Every snippet demonstrates the fail-build-on-failed-tests contract: the
# push happens even when tests fail (the results are the evidence), and
# the snippet notes the exit-code decision belongs to the pipeline.
SNIPPETS = {
    "jenkins": """// Jenkinsfile — results push in post-always, so failed test runs
// still upload; the test step's own failure status is unchanged.
// 1. Store the bearer token as a Jenkins credential (secret text) TO_TOKEN.
// 2. Download the client once: curl -o to-ingest.pyz <server>/system/integrations/client
post {{
  always {{
    withCredentials([string(credentialsId: 'TO_TOKEN', variable: 'TO_TOKEN')]) {{
      sh 'umask 077; printf %s "$TO_TOKEN" > .to-token
python3 to-ingest.pyz --server {base} --project {project} \
  --token-file .to-token --system jenkins \
  --job "$JOB_NAME" --build "$BUILD_NUMBER" \
  reports/*.xml; rc=$?; rm -f .to-token; exit $rc'
    }}
  }}
}}""",
    "azure-devops": """# azure-pipelines.yml — condition: always() uploads even when tests
# failed; the test task's failure status is untouched.
# TO_TOKEN is a secret pipeline variable. Client: download once from
# {base}/system/integrations/client
- bash: |
    umask 077; printf %s "$TO_TOKEN" > .to-token
    python3 to-ingest.pyz --server {base} --project {project} \
      --token-file .to-token --system azure-devops \
      --job "$(Build.DefinitionName)" --build "$(Build.BuildNumber)" \
      reports/*.xml; rc=$?; rm -f .to-token; exit $rc
  condition: always()
  env:
    TO_TOKEN: $(TO_TOKEN)
""",
    "github-actions": """# .github/workflows/tests.yml — if: always() uploads even when the
# test step failed; the workflow outcome is still failure.
- name: Push results to {product_display_name}
  if: always()
  env:
    TO_TOKEN: ${{{{ secrets.TO_TOKEN }}}}
  run: |
    umask 077; printf %s "$TO_TOKEN" > .to-token
    python3 to-ingest.pyz --server {base} --project {project} \
      --token-file .to-token --system github-actions \
      --job "${{{{ github.workflow }}}}" --build "${{{{ github.run_number }}}}" \
      reports/*.xml
    rc=$?; rm -f .to-token; exit $rc
""",
    "gitlab-ci": """# .gitlab-ci.yml — when:always uploads even when the test job failed.
# TO_TOKEN is a masked CI/CD variable. Client from
# {base}/system/integrations/client
push_results:
  stage: .post
  when: always
  script:
    - umask 077; printf %s "$TO_TOKEN" > .to-token
    - python3 to-ingest.pyz --server {base} --project {project}
        --token-file .to-token --system gitlab-ci
        --job "$CI_JOB_NAME" --build "$CI_PIPELINE_ID"
        reports/*.xml; rc=$?; rm -f .to-token; exit $rc
""",
    "circleci": """# .circleci/config.yml — when: always uploads even on test failure.
# TO_TOKEN is a project environment variable (secret).
- run:
    name: Push results to {product_display_name}
    when: always
    command: |
      umask 077; printf %s "$TO_TOKEN" > .to-token
      python3 to-ingest.pyz --server {base} --project {project} \
        --token-file .to-token --system circleci \
        --job "$CIRCLE_JOB" --build "$CIRCLE_BUILD_NUM" \
        reports/*.xml
      rc=$?; rm -f .to-token; exit $rc
""",
    "teamcity": """# TeamCity command-line step — set "Execute step" to "Even if some of
# the previous steps failed" so failed runs still upload.
# TO_TOKEN is a password-type build parameter.
umask 077; printf %s "%env.TO_TOKEN%" > .to-token
python3 to-ingest.pyz --server {base} --project {project} \
  --token-file .to-token --system teamcity \
  --job "%system.teamcity.buildType.id%" --build "%build.number%" \
  reports/*.xml
rc=$?; rm -f .to-token; exit $rc
""",
    "bitbucket-pipelines": """# bitbucket-pipelines.yml — the upload runs before exiting with the
# TEST step's own exit code: failed test runs upload AND the pipeline
# still fails. TO_TOKEN is a secured repository variable.
script:
  - python3 -m pytest --junitxml=reports/results.xml; TEST_RC=$?
  - umask 077; printf %s "$TO_TOKEN" > .to-token
  - python3 to-ingest.pyz --server {base} --project {project}
      --token-file .to-token --system bitbucket-pipelines
      --job "$BITBUCKET_PIPELINE_UUID" --build "$BITBUCKET_BUILD_NUMBER"
      reports/*.xml; rm -f .to-token
  - exit $TEST_RC
""",
    "harness": """# Harness shell-script step — execution conditional "always" so failed
# runs upload; step failure semantics unchanged.
# to_token is a Harness secret. Client from
# {base}/system/integrations/client
umask 077; printf %s "<+secrets.getValue(\"to_token\")>" > .to-token
python3 to-ingest.pyz --server {base} --project {project} \
  --token-file .to-token --system harness \
  --job "<+pipeline.identifier>" --build "<+pipeline.executionId>" \
  reports/*.xml
rc=$?; rm -f .to-token; exit $rc
""",
}


def _can_manage(project) -> bool:
    """Admin any project; Test Manager only explicitly assigned projects.
    Testers and POs never manage CI connections."""
    if current_user.role == Role.ADMIN:
        return True
    if current_user.role == Role.TEST_MANAGER:
        return project.id in current_user.assigned_project_ids()
    return False


def _require_manage(project):
    if not _can_manage(project):
        record_audit(current_user.username, "ci.integration.denied",
                     f"project {project.id}: role "
                     f"{current_user.role.value} may not manage integrations")
        abort(403)


def _mint_token(integration_name: str, project_id: str):
    """Create an ingest-scope token locked to exactly one project.
    Returns (row, plaintext). Plaintext is shown once, never stored."""
    plaintext = "to_" + secrets.token_hex(24)
    row = ApiToken(
        name=f"ci:{integration_name}",
        scope="ingest",
        allowed_projects=json.dumps([project_id]),
        token_hash=hashlib.sha256(plaintext.encode()).hexdigest(),
        created_by=current_user.username)
    return row, plaintext


def _integration_or_404(project, integration_id):
    row = db.session.get(CiIntegration, integration_id)
    if row is None or row.project_id != project.id:
        abort(404)
    return row


def _snippet_for(system: str, project) -> str:
    base = request.url_root.rstrip("/")
    return SNIPPETS[system].format(
        base=base, project=project.id,
        product_display_name=PRODUCT_DISPLAY_NAME)


def client_path():
    """Locate the distributed ingestion client inside source or frozen
    layouts — same sys._MEIPASS resolution as the migrations."""
    import sys
    base = Path(getattr(sys, "_MEIPASS",
                        Path(__file__).resolve().parent.parent))
    for cand in (base / "client" / "to_ingest.py",
                 base / "tools" / "ingest-client" / "to_ingest.py"):
        if cand.is_file():
            return cand
    return None


@portal_bp.route("/system/integrations/client")
@login_required
def download_ingest_client():
    """Any authenticated user may fetch the zero-dependency ingestion
    client — it carries no credentials itself; the bearer token comes
    from project-scoped connections."""
    from flask import send_file
    path = client_path()
    if path is None:
        abort(404)
    return send_file(path, as_attachment=True,
                     download_name="to-ingest.pyz",
                     mimetype="application/octet-stream")


@portal_bp.route("/projects/<project_id>/settings/ci")
@login_required
def ci_integrations(project_id):
    project = _project_or_404(project_id)
    integrations = CiIntegration.query.filter_by(
        project_id=project.id).order_by(CiIntegration.created_at).all()
    tokens = {t.id: t for t in ApiToken.query.filter(
        ApiToken.id.in_([i.token_id for i in integrations])).all()} \
        if integrations else {}
    snippets = {s: _snippet_for(s, project) for s in SYSTEMS}
    return render_template(
        "portal/project_ci.html", project=project,
        integrations=integrations, tokens=tokens, systems=SYSTEMS,
        snippets=snippets, can_manage=_can_manage(project),
        plain_form=PlainForm())


@portal_bp.route("/projects/<project_id>/settings/ci/new", methods=["POST"])
@login_required
def ci_integration_new(project_id):
    project = _project_or_404(project_id)
    _require_manage(project)
    if not PlainForm().validate_on_submit():
        abort(400)
    system = (request.form.get("system") or "").strip()
    name = (request.form.get("name") or "").strip()
    if system not in SYSTEMS:
        flash("Unknown CI system.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL_ENDPOINT, project_id=project.id, tab='ci'))
    if not name or len(name) > 128:
        flash("Connection name is required (max 128 characters).", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL_ENDPOINT, project_id=project.id, tab='ci'))
    clash = CiIntegration.query.filter_by(
        project_id=project.id, system=system, name=name).first()
    if clash is not None:
        flash(f"A {SYSTEMS[system]} connection named {name!r} already "
              "exists in this project.", "error")
        return redirect(url_for(PORTAL_PROJECT_DETAIL_ENDPOINT, project_id=project.id, tab='ci'))
    token_row, plaintext = _mint_token(name, project.id)
    db.session.add(token_row)
    db.session.flush()
    target_suite = (request.form.get("target_suite_id") or "").strip()
    row = CiIntegration(project_id=project.id, system=system, name=name,
                        token_id=token_row.id, target_suite_id=target_suite,
                        created_by=current_user.username)
    db.session.add(row)
    record_audit(current_user.username, "ci.integration.created",
                 f"{project.name}: {system}/{name}")
    return _ingest_token_secret_page(
        "CI ingestion token created", name, plaintext, project.id)


@portal_bp.route("/projects/<project_id>/settings/ci/<integration_id>/rotate",
                 methods=["POST"])
@login_required
def ci_integration_rotate(project_id, integration_id):
    project = _project_or_404(project_id)
    _require_manage(project)
    if not PlainForm().validate_on_submit():
        abort(400)
    row = _integration_or_404(project, integration_id)
    old = db.session.get(ApiToken, row.token_id)
    if old is not None and old.revoked_at is None:
        old.revoked_at = utcnow()
    token_row, plaintext = _mint_token(row.name, project.id)
    db.session.add(token_row)
    db.session.flush()
    row.token_id = token_row.id
    record_audit(current_user.username, "ci.integration.rotated",
                 f"{project.name}: {row.system}/{row.name}")
    return _ingest_token_secret_page(
        "CI ingestion token rotated", row.name, plaintext, project.id)


@portal_bp.route("/projects/<project_id>/settings/ci/<integration_id>/delete",
                 methods=["POST"])
@login_required
def ci_integration_delete(project_id, integration_id):
    project = _project_or_404(project_id)
    _require_manage(project)
    if not PlainForm().validate_on_submit():
        abort(400)
    row = _integration_or_404(project, integration_id)
    tok = db.session.get(ApiToken, row.token_id)
    if tok is not None and tok.revoked_at is None:
        tok.revoked_at = utcnow()
    db.session.delete(row)
    record_audit(current_user.username, "ci.integration.deleted",
                 f"{project.name}: {row.system}/{row.name} — credential revoked")
    db.session.commit()
    flash(f"Connection {row.name!r} deleted and its credential revoked.",
          "info")
    return redirect(url_for(PORTAL_PROJECT_DETAIL_ENDPOINT, project_id=project.id, tab='ci'))
