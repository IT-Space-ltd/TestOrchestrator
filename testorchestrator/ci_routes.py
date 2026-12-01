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
import json
import secrets

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .execution import (ApiToken, CiIntegration, Project, utcnow)
from .extensions import db
from .models import Role, record_audit
from .portal.forms import PlainForm
from .portal.routes import _project_or_404, portal_bp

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
    "jenkins": """// Jenkinsfile — post-always so results push even when tests fail
post {{
  always {{
    sh 'python3 to-ingest.py --server {base} --project {project} \\
      --token $TO_TOKEN --system jenkins \\
      --job "$JOB_NAME" --build "$BUILD_NUMBER" \\
      --results "reports/*.xml"'
  }}
}}""",
    "azure-devops": """# azure-pipelines.yml
- task: Bash@3
  condition: always()   # push even when the test step failed
  inputs:
    targetType: inline
    script: |
      python3 to-ingest.py --server {base} --project {project} \\
        --token $(TO_TOKEN) --system azure-devops \\
        --job "$(Build.DefinitionName)" --build "$(Build.BuildNumber)" \\
        --results "reports/*.xml"
""",
    "github-actions": """# .github/workflows/tests.yml
- name: Push results to TestOrchestrator
  if: always()   # run even when the test step failed
  env:
    TO_TOKEN: ${{{{ secrets.TO_TOKEN }}}}
  run: |
    python3 to-ingest.py --server {base} --project {project} \\
      --token "$TO_TOKEN" --system github-actions \\
      --job "${{{{ github.workflow }}}}" --build "${{{{ github.run_number }}}}" \\
      --results "reports/*.xml"
""",
    "gitlab-ci": """# .gitlab-ci.yml
push_results:
  stage: .post
  when: always   # push even when the test job failed
  script:
    - python3 to-ingest.py --server {base} --project {project}
        --token "$TO_TOKEN" --system gitlab-ci
        --job "$CI_JOB_NAME" --build "$CI_PIPELINE_ID"
        --results "reports/*.xml"
""",
    "circleci": """# .circleci/config.yml
- run:
    name: Push results to TestOrchestrator
    when: always
    command: |
      python3 to-ingest.py --server {base} --project {project} \\
        --token "$TO_TOKEN" --system circleci \\
        --job "$CIRCLE_JOB" --build "$CIRCLE_BUILD_NUM" \\
        --results "reports/*.xml"
""",
    "teamcity": """# TeamCity build step (command line, execute even if previous steps failed)
python3 to-ingest.py --server {base} --project {project} \\
  --token "%env.TO_TOKEN%" --system teamcity \\
  --job "%system.teamcity.buildType.id%" --build "%build.number%" \\
  --results "reports/*.xml"
""",
    "bitbucket-pipelines": """# bitbucket-pipelines.yml — after-script runs even when the step fails
script:
  - python3 -m pytest --junitxml=reports/results.xml; TEST_RC=$?
  - python3 to-ingest.py --server {base} --project {project}
      --token "$TO_TOKEN" --system bitbucket-pipelines
      --job "$BITBUCKET_PIPELINE_UUID" --build "$BITBUCKET_BUILD_NUMBER"
      --results "reports/*.xml"
  - exit $TEST_RC
""",
    "harness": """# Harness pipeline step (shell script, execution conditional: always)
python3 to-ingest.py --server {base} --project {project} \\
  --token "<+secrets.getValue(\\"to_token\\")>" --system harness \\
  --job "<+pipeline.identifier>" --build "<+pipeline.executionId>" \\
  --results "reports/*.xml"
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
    return SNIPPETS[system].format(base=base, project=project.id)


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
        return redirect(url_for("portal.ci_integrations", project_id=project.id))
    if not name or len(name) > 128:
        flash("Connection name is required (max 128 characters).", "error")
        return redirect(url_for("portal.ci_integrations", project_id=project.id))
    clash = CiIntegration.query.filter_by(
        project_id=project.id, system=system, name=name).first()
    if clash is not None:
        flash(f"A {SYSTEMS[system]} connection named {name!r} already "
              "exists in this project.", "error")
        return redirect(url_for("portal.ci_integrations", project_id=project.id))
    token_row, plaintext = _mint_token(name, project.id)
    db.session.add(token_row)
    db.session.flush()
    target_suite = (request.form.get("target_suite_id") or "").strip()
    row = CiIntegration(project_id=project.id, system=system, name=name,
                        token_id=token_row.id, target_suite_id=target_suite,
                        created_by=current_user.username)
    db.session.add(row)
    db.session.commit()
    record_audit(current_user.username, "ci.integration.created",
                 f"{project.name}: {system}/{name}")
    flash(f"Connection {name!r} created. Bearer token — store it now, it "
          f"will never be shown again: {plaintext}", "success")
    return redirect(url_for("portal.ci_integrations", project_id=project.id))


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
    db.session.commit()
    record_audit(current_user.username, "ci.integration.rotated",
                 f"{project.name}: {row.system}/{row.name}")
    flash(f"Token rotated — store the new token now, it will never be "
          f"shown again: {plaintext}", "success")
    return redirect(url_for("portal.ci_integrations", project_id=project.id))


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
    record_audit(current_user.username, "ci.integration.deleted",
                 f"{project.name}: {row.system}/{row.name} — credential revoked")
    db.session.delete(row)
    db.session.commit()
    flash(f"Connection {row.name!r} deleted and its credential revoked.",
          "info")
    return redirect(url_for("portal.ci_integrations", project_id=project.id))
