"""Users → Add from connected directory (2.8.0).

Server-rendered staged flow, Administrator-only:
  pick provider → search/select → preview with assignment → confirm.

Integrity: the confirm step never trusts client-posted directory
attributes. It re-fetches every selected subject from the directory and
re-classifies server-side, so tampered usernames/subjects cannot smuggle
a wrong identity binding into the product.
"""
from __future__ import annotations

from flask import (Blueprint, flash, redirect, render_template, request,
                   url_for)
from flask_login import current_user

from .directory_import import ImportFailure, classify_entries, directory_status, import_users
from .extensions import db
from .models import Role
from .scim_client import ScimError, search_users, test_connection as scim_test_connection
from .ldap_client import LdapError
from .security import role_required
from .sso import SsoProvider

DIRECTORY_SEARCH = 'directory.search'
DIRECTORY_PICK = 'directory.pick'

directory_bp = Blueprint("directory", __name__, url_prefix="/system/users/import")

PAGE_SIZE = 25


def _provider(provider_id: str) -> SsoProvider | None:
    p = db.session.get(SsoProvider, provider_id)
    if p is None or not p.enabled:
        return None
    return p


def _token_for(p: SsoProvider) -> str:
    from .secrets_store import read_secret
    from flask import current_app
    ref = ((p.directory_secret_ref or p.secret_ref)
           if p.directory_type == "ldap" else p.directory_secret_ref)
    if not ref:
        label = ("LDAP service-account" if p.directory_type == "ldap"
                 else "SCIM bearer token")
        raise ScimError(f"no directory credential configured — store the "
                        f"{label} in System → Credentials and reference it "
                        "on the provider")
    return read_secret(current_app._get_current_object(), ref)


def _ldap_settings(p: SsoProvider) -> tuple[str, str, str, bool]:
    return ((p.ldap_server_url or p.directory_url or ""),
            p.ldap_bind_dn or "", p.ldap_base_dn or "",
            bool(p.ldap_starttls))


def _is_scim(p: SsoProvider) -> bool:
    return p.directory_type == "scim"


def _directory_usable(p: SsoProvider) -> bool:
    return p.directory_type in {"scim", "ldap"}


def _search(p: SsoProvider, query: str, start: int):
    if p.directory_type == "ldap":
        from .ldap_client import search_users as ldap_search
        server_url, bind_dn, base_dn, starttls = _ldap_settings(p)
        return ldap_search(
            server_url, bind_dn, _token_for(p), base_dn,
            username_attr=p.ldap_user_attr or "sAMAccountName",
            query=query, start_index=start, count=PAGE_SIZE,
            subject_attr=p.directory_subject_attr or "objectGUID",
            starttls=starttls)
    return search_users(p.directory_url, _token_for(p), query,
                        start_index=start, count=PAGE_SIZE,
                        subject_attr=p.directory_subject_attr or "externalId")


@directory_bp.route("/", methods=["GET"])
@role_required(Role.ADMIN)
def pick():
    rows = []
    for p in SsoProvider.query.order_by(SsoProvider.created_at).all():
        rows.append({"provider": p, "status": directory_status(p)})
    return render_template("system/directory_pick.html", rows=rows)



def _single_match(matches, subject):
    if len(matches) != 1:
        raise ScimError(
            f"subject {subject!r} no longer resolves to exactly one "
            "directory entry — re-run the search")
    return matches[0]


def _refetch_ldap_entries(p, subjects):
    from .ldap_client import search_users as ldap_search
    server_url, bind_dn, base_dn, starttls = _ldap_settings(p)
    entries = []
    for subject in subjects[:100]:
        res = ldap_search(
            server_url, bind_dn, _token_for(p), base_dn,
            username_attr=p.ldap_user_attr or "sAMAccountName",
            query="", start_index=1, count=500,
            subject_attr=p.directory_subject_attr or "objectGUID",
            starttls=starttls)
        entries.append(_single_match(
            [e for e in res["entries"] if e["subject"] == subject], subject))
    return entries


def _primary_email(resource):
    primary = ""
    for em in resource.get("emails") or []:
        if em.get("primary") or not primary:
            primary = em.get("value", "")
    return primary


def _scim_entry(resource, attr):
    return {
        "subject": str(resource.get(attr) or resource.get("id") or ""),
        "username": str(resource.get("userName") or ""),
        "display_name": str(resource.get("displayName") or ""),
        "email": _primary_email(resource),
        "active": bool(resource.get("active", True)),
    }


def _refetch_scim_entries(p, subjects):
    from .scim_client import _http_get_json_bearer
    import urllib.parse
    token = _token_for(p)
    base = p.directory_url.rstrip("/")
    attr = p.directory_subject_attr or "externalId"
    entries = []
    for subject in subjects[:100]:
        escaped = subject.replace('"', '\\"')
        url = (f"{base}/Users?filter=" + urllib.parse.quote(
            f'{attr} eq "{escaped}"'))
        doc = _http_get_json_bearer(url, token)
        resource = _single_match(doc.get("Resources", []) or [], subject)
        entries.append(_scim_entry(resource, attr))
    return entries


def _refetch_entries(p: SsoProvider, subjects: list) -> list:
    """Re-verify every selected subject against the directory server-side.
    Posted attributes are never trusted: exactly one SCIM read per subject,
    and each must resolve to exactly one entry."""
    if p.directory_type == "ldap":
        return _refetch_ldap_entries(p, subjects)
    return _refetch_scim_entries(p, subjects)

@directory_bp.route("/<provider_id>/test", methods=["POST"])
@role_required(Role.ADMIN)
def test(provider_id):
    p = _provider(provider_id)
    if p is None or not _directory_usable(p):
        flash("provider unknown or has no SCIM directory connection", "error")
        return redirect(url_for(DIRECTORY_PICK))
    try:
        if p.directory_type == "ldap":
            from .ldap_client import test_connection as ldap_test_connection
            server_url, bind_dn, _base_dn, starttls = _ldap_settings(p)
            result = ldap_test_connection(
                server_url, bind_dn, _token_for(p), starttls)
        else:
            result = scim_test_connection(p.directory_url, _token_for(p))
        flash(f"directory connection succeeded: {result['tested']}"
              + (f"; {result['total_users']} total directory users visible"
                 if "total_users" in result else ""), "success")
    except (ScimError, LdapError) as exc:
        flash(f"directory connection failed: {exc}", "error")
    return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))


@directory_bp.route("/<provider_id>/search", methods=["GET"])
@role_required(Role.ADMIN)
def search(provider_id):
    p = _provider(provider_id)
    if p is None:
        flash("provider unknown or disabled", "error")
        return redirect(url_for(DIRECTORY_PICK))
    status = directory_status(p)
    if not _directory_usable(p):
        return render_template("system/directory_search.html", provider=p,
                               status=status, result=None, query="",
                               page=1, pages=0)
    query = request.args.get("q", "")
    page = max(1, int(request.args.get("page", "1") or 1))
    result, error = None, ""
    try:
        result = _search(p, query, 1 + (page - 1) * PAGE_SIZE)
    except (ScimError, LdapError) as exc:
        error = str(exc)
    pages = 0
    if result and result["total"]:
        pages = (result["total"] + PAGE_SIZE - 1) // PAGE_SIZE
    return render_template("system/directory_search.html", provider=p,
                           status=status, result=result, query=query,
                           page=page, pages=pages, error=error)


@directory_bp.route("/<provider_id>/preview", methods=["POST"])
@role_required(Role.ADMIN)
def preview(provider_id):
    p = _provider(provider_id)
    if p is None or not _directory_usable(p):
        flash("provider has no usable directory connection", "error")
        return redirect(url_for(DIRECTORY_PICK))
    subjects = request.form.getlist("subject")
    if not subjects:
        flash("select at least one directory user", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))
    try:
        entries = _refetch_entries(p, subjects)
    except ScimError as exc:
        flash(f"directory re-verification failed: {exc}", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))

    classified = classify_entries(p, entries)
    from .execution import Project
    mapping = {}
    import json as _json
    try:
        mapping = _json.loads(p.mapping_json or "{}")
    except ValueError:
        pass
    has_rules = bool((mapping or {}).get("role_rules"))
    return render_template(
        "system/directory_preview.html", provider=p, entries=classified,
        roles=list(Role),
        projects=Project.query.order_by(Project.name).all(),
        has_mapping_rules=has_rules)


@directory_bp.route("/<provider_id>/confirm", methods=["POST"])
@role_required(Role.ADMIN)
def confirm(provider_id):
    p = _provider(provider_id)
    if p is None or not _directory_usable(p):
        flash("provider has no usable directory connection", "error")
        return redirect(url_for(DIRECTORY_PICK))
    if request.form.get("confirm") != "yes":
        flash("import requires the explicit confirmation checkbox", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))
    subjects = request.form.getlist("subject")
    if not subjects:
        flash("select at least one directory user", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))
    try:
        entries = _refetch_entries(p, subjects)
    except ScimError as exc:
        flash(f"directory re-verification failed: {exc} — nothing imported", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))

    classified = classify_entries(p, entries)
    try:
        result = import_users(
            p, classified, Role(request.form.get("role", "tester")),
            request.form.getlist("project_ids"), current_user.username)
    except ImportFailure as exc:
        flash(str(exc), "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))
    except ValueError:
        flash("unknown role", "error")
        return redirect(url_for(DIRECTORY_SEARCH, provider_id=p.id))
    flash(f"imported {len(result['created'])} users from {p.name}: "
          f"{', '.join(result['created']) or 'none'}; they can sign in "
          "through their linked provider immediately", "success")
    return redirect(url_for("system.users"))
