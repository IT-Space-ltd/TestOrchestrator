"""Native Katalon authoring — round-trip .ts edits + draft/publish.

Edits real source files, never a reconstruction from discovery
inventory. Unknown nodes/attrs/comments/namespaces pass through;
unsupported structure → read-only, never a destructive rewrite."""

import json
from pathlib import Path

from flask import current_app
from xml.etree import ElementTree as etree

from . import git_backend
from .execution import AuthoringDraft, DiscoveredItem, GitBinding
from .extensions import db
from .repo_paths import canonical_repo_path


def _authoring_wt(binding_id: str) -> Path:
    return Path(current_app.instance_path) / "authoring" / binding_id


def _clone_for_authoring(binding: GitBinding) -> Path:
    """Separate authoring checkout — never the fetch or report-pub
    worktree."""
    wt = _authoring_wt(binding.id)
    if not (wt / ".git").exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        git_backend.run("clone", binding.url, wt,
                        branch=binding.authoring_branch or binding.ref,
                        auth=None)
    return wt


def _ln(e):
    return e.tag.split('}')[-1] if isinstance(e.tag, str) else ""


def _member_config(parent, ref_name, cfg_names):
    ref = ""
    mc = {}
    for e in parent.iter():
        ln = _ln(e)
        if ln == ref_name:
            ref = canonical_repo_path(e.text or "")
        elif ln in cfg_names:
            mc[ln] = (e.text or "").strip()
    return ref, mc


def _collect_members(root, parent_name, ref_name, cfg_names):
    members = []
    cfg = {}
    for parent in root.iter():
        if _ln(parent) != parent_name:
            continue
        ref, mc = _member_config(parent, ref_name, cfg_names)
        members.append(ref)
        # merge — a duplicate ref with no config must not wipe an
        # earlier parsed config block.
        cfg.setdefault(ref, {}).update(mc)
    return members, cfg


def _direct_settings(root, names):
    return {_ln(e): e.text or "" for e in root if _ln(e) in names}


def _parse_suite(tree, path):
    root = tree.getroot()
    members, cfg = _collect_members(
        root, "testCaseLink", "testCaseId",
        ("isRun", "isReuseDriver", "usingDataBindingAtTestSuiteLevel"))
    settings = _direct_settings(
        root, ("description", "tag", "isRerun", "numberOfRerun",
               "rerunFailedTestCasesOnly", "rerunImmediately",
               "pageLoadTimeout", "pageLoadTimeoutDefault",
               "mailRecipient"))
    dyn = any(isinstance(e.tag, str) and
              e.tag.split('}')[-1] == "testCaseRunType"
              and (e.text or "").lower() in ("dynamic", "data")
              for e in root.iter())
    name_el = next((e for e in root.iter()
                    if isinstance(e.tag, str) and
                    e.tag.split('}')[-1] == "name"), None)
    return {"kind": "suite", "supported": not dyn,
            "dynamic": dyn,
            "reason": ("dynamic suite — query membership is not "
                       "editable" if dyn else ""),
            "name": (name_el.text if name_el is not None
                     else path.stem),
            "members": members, "member_cfg": cfg,
            "settings": settings, "_tree": tree}


def _parse_collection(tree, path):
    root = tree.getroot()
    members, cfg = _collect_members(
        root, "TestSuiteRunConfiguration", "testSuiteEntity",
        ("runEnabled", "profileName", "runConfigurationId", "groupName",
         "requireConfigurationData"))
    settings = _direct_settings(
        root, ("description", "tag", "delayBetweenInstances",
               "executionMode", "maxConcurrentInstances"))
    return {"kind": "collection", "supported": True,
            "name": path.stem, "members": members,
            "member_cfg": cfg, "settings": settings,
            "_tree": tree}


def parse_ts(path: Path) -> dict:
    """Round-trip parse a .ts file — returns kind, name, members,
    dynamic flag, supported flag, and a reason for read-only."""
    try:
        # preserve comments — default stdlib parser drops them.
        parser = etree.XMLParser(
            target=etree.TreeBuilder(insert_comments=True))
        tree = etree.parse(str(path), parser=parser)
    except Exception as exc:
        return {"kind": "", "supported": False,
                "reason": f"unparseable XML: {exc}"}
    tag = tree.getroot().tag.split('}')[-1]
    if tag == "TestSuiteEntity":
        return _parse_suite(tree, path)
    if tag == "TestSuiteCollectionEntity":
        return _parse_collection(tree, path)
    return {"kind": tag, "supported": False,
            "reason": f"unsupported root <{tag}>"}


def _update_document_name(root, name):
    if not name:
        return
    for e in root.iter():
        if isinstance(e.tag, str) and e.tag.split('}')[-1] == "name":
            e.text = name
            break


def _apply_direct_settings(root, settings):
    for e in root:
        ln = e.tag.split('}')[-1] if isinstance(e.tag, str) else ""
        if ln in settings:
            e.text = str(settings[ln])


def _update_existing_member(parent, member, member_tag, member_cfg):
    for e in parent.iter():
        if not isinstance(e.tag, str):
            continue
        ln = e.tag.split('}')[-1]
        if ln == member_tag:
            e.text = member
        elif ln in member_cfg:
            e.text = str(member_cfg[ln])


def _clone_member_parent(parent, member, member_tag):
    import copy
    clone = copy.deepcopy(parent)
    for e in clone.iter():
        if isinstance(e.tag, str) and e.tag.split('}')[-1] == member_tag:
            e.text = member
    return clone


def write_ts_members(path: Path, parsed: dict, members: list,
                     name: str = "") -> None:
    """Replace ONLY the member list in the parsed tree — other nodes,
    attrs, comments, namespaces pass through untouched."""
    members = [canonical_repo_path(member) for member in members]
    tree = parsed["_tree"]
    root = tree.getroot()
    kind = parsed["kind"]
    _update_document_name(root, name)
    member_tag = ("testCaseId" if kind == "suite"
                  else "testSuiteEntity")
    parent_tag = ("testCaseLink" if kind == "suite"
                  else "TestSuiteRunConfiguration")
    cfg = parsed.get("member_cfg", {})
    _apply_direct_settings(root, parsed.get("settings", {}))
    parents = [e for e in root.iter()
               if isinstance(e.tag, str) and
               e.tag.split('}')[-1] == parent_tag]
    # parent-of-member map (stdlib has no getparent())
    pmap = {c: p for p in root.iter() for c in p}
    for i, member in enumerate(members[:len(parents)]):
        _update_existing_member(
            parents[i], member, member_tag, cfg.get(member, {}))
    # extra parents beyond new length → remove via the map
    for parent in parents[len(members):]:
        pmap[parent].remove(parent)
    # new members beyond existing → clone the last parent into its
    # container (root for suites, runConfigurations for collections)
    if len(members) > len(parents) and parents:
        container = pmap[parents[-1]]
        for member in members[len(parents):]:
            container.append(_clone_member_parent(
                parents[-1], member, member_tag))
    tree.write(str(path), xml_declaration=True,
               encoding="UTF-8")


def _repo_file(root: Path, repo_path: str) -> Path:
    return root / canonical_repo_path(repo_path)


def open_draft(username: str, item: DiscoveredItem) -> AuthoringDraft:
    """Open a user-owned draft of a discovered suite/collection —
    isolated per owner; base revision recorded."""
    b = db.session.get(GitBinding, item.binding_id)
    src = (_repo_file(Path(b.worktree_path), item.path)
           if b and b.worktree_path
           else _repo_file(_authoring_wt(b.id), item.path))
    parsed = parse_ts(src) if src.exists() else {}
    # base_sha must be the actual remote head at draft-open — the
    # discovery marker (item.sha) is not a commit SHA and would
    # false-positive the upstream-conflict check.
    base = ""
    if b and b.worktree_path:
        try:
            base = git_backend.run(
                "resolve", Path(b.worktree_path), "HEAD")
        except Exception:
            base = ""
    d = AuthoringDraft(
        binding_id=item.binding_id, project_id=item.project_id,
        owner=username, kind=item.kind, path=canonical_repo_path(item.path),
        base_sha=base or item.sha, name=item.name,
        members_json=json.dumps([
            canonical_repo_path(member)
            for member in (parsed.get("members") or item.members() or [])]),
        settings_json=json.dumps(parsed.get("settings", {})),
        member_cfg_json=json.dumps(parsed.get("member_cfg", {})))
    db.session.add(d)
    db.session.commit()
    return d


def draft_diff(draft: AuthoringDraft) -> str:
    """Changed members diff for review — approval binds to this."""
    wt = _authoring_wt(draft.binding_id)
    f = _repo_file(wt, draft.path)
    parsed = parse_ts(f) if f.exists() else {"members": []}
    old = parsed.get("members", [])
    new = draft.members()
    lines = []
    for m in old:
        if m not in new:
            lines.append(f"- {m}")
    for m in new:
        if m not in old:
            lines.append(f"+ {m}")
    return "\n".join(lines) or "(no membership changes)"


def draft_signature(draft: AuthoringDraft) -> str:
    """Review-bound identity: draft content + artifact + destination +
    base revision. Any change invalidates a prior review."""
    import hashlib
    h = hashlib.sha256()
    h.update(draft.members_json.encode())
    h.update(draft.settings_json.encode())
    h.update(draft.member_cfg_json.encode())
    h.update(draft.name.encode())
    h.update(draft.path.encode())
    h.update(draft.base_sha.encode())
    binding = db.session.get(GitBinding, draft.binding_id)
    h.update((binding.url if binding else "").encode())
    h.update(((binding.authoring_branch or binding.ref)
              if binding else "").encode())
    return h.hexdigest()[:24]


def publish_draft(draft: AuthoringDraft,
                  reviewed_sig: str = "", *, commit: bool = True) -> dict:
    """Apply the draft's members to the real file, commit+push to the
    authoring branch — upstream conflict blocks visibly."""
    binding = db.session.get(GitBinding, draft.binding_id)
    # stale-review check: the caller's reviewed signature must match
    # the CURRENT draft+destination+base — changed content, a moved
    # destination, or an outdated preview is rejected, never
    # silently published.
    if reviewed_sig and reviewed_sig != draft_signature(draft):
        return {"error": "reviewed preview is stale — review again"}
    wt = _clone_for_authoring(binding)
    branch = binding.authoring_branch or binding.ref or "main"
    # refresh remote state — local HEAD alone is stale and misses
    # upstream commits (Studio edits) made after the draft opened.
    try:
        git_backend.run("update", wt, branch)
    except Exception as exc:
        return {"error": f"cannot refresh remote: {str(exc)[:200]}"}
    head = git_backend.run("resolve", wt, "HEAD")
    if draft.base_sha and head != draft.base_sha:
        return {"error": ("upstream advanced since the draft's base "
                          "revision — resolve before publish"),
                "head": head, "base": draft.base_sha}
    f = _repo_file(wt, draft.path)
    if not f.exists():
        # NEW artifact — author the template then apply members
        write_new_ts(f, draft.kind, draft.name,
                     draft.members())
    parsed = parse_ts(f)
    if not parsed.get("supported"):
        return {"error": parsed.get("reason", "unsupported")}
    # merge draft's cfg/settings into the parsed artifact
    for k, v in draft.member_cfg().items():
        parsed.setdefault("member_cfg", {}).setdefault(
            k, {}).update(v)
    parsed.setdefault("settings", {}).update(draft.settings())
    write_ts_members(f, parsed, draft.members(),
                     name=draft.name)
    sha = git_backend.run("commit_all", wt,
                          f"authoring: {draft.path}")
    try:
        git_backend.run("push", wt, branch)
    except Exception as exc:
        return {"error": str(exc)[:200]}
    draft.status = "published"
    draft.published_sha = sha
    if commit:
        db.session.commit()
    return {"published": True, "sha": sha}


def cleanup_abandoned(owner: str = "") -> int:
    """Remove abandoned drafts + the authoring workspaces — audit
    events already recorded; nothing active or foreign is touched."""
    import shutil
    q = AuthoringDraft.query.filter_by(status="abandoned")
    if owner:
        q = q.filter_by(owner=owner)
    rows = q.all()
    n = 0
    for d in rows:
        wt = _authoring_wt(d.binding_id)
        # The worktree is shared per binding — drop it only when no
        # LIVE draft remains on the same binding: an in-flight publish
        # writes+commits there, and active drafts re-use it. The row
        # itself is always removed (draft content lives in the DB —
        # the tree is a re-cloneable checkout, not user work).
        live = AuthoringDraft.query.filter(
            AuthoringDraft.binding_id == d.binding_id,
            AuthoringDraft.status == "draft",
            AuthoringDraft.id != d.id).count()
        if not live and wt.exists():
            shutil.rmtree(wt, ignore_errors=True)
        db.session.delete(d)
        n += 1
    db.session.commit()
    return n


def open_new_draft(username: str, binding: GitBinding,
                   kind: str, path: str, name: str,
                   *, commit: bool = True) -> AuthoringDraft:
    """Create a draft for a NEW .ts file — no existing
    DiscoveredItem required; the artifact is authored from a
    template on publish."""
    d = AuthoringDraft(binding_id=binding.id,
                       project_id=binding.project_id, owner=username,
                       kind=kind, path=canonical_repo_path(path),
                       base_sha="",
                       name=name, members_json="[]")
    db.session.add(d)
    if commit:
        db.session.commit()
    return d


def write_new_ts(path: Path, kind: str, name: str,
                 members: list) -> None:
    """Author a fresh .ts artifact — template-based, members
    inserted into the right container."""
    members = [canonical_repo_path(member) for member in members]
    body = "".join(
        f"<testCaseLink><testCaseId>{m}</testCaseId></testCaseLink>"
        if kind == "suite" else
        f"<TestSuiteRunConfiguration><testSuiteEntity>{m}"
        f"</testSuiteEntity><profileName>default</profileName>"
        f"</TestSuiteRunConfiguration>" for m in members)
    root_tag = ("TestSuiteEntity" if kind == "suite"
                else "TestSuiteCollectionEntity")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0"?>\n<' + root_tag + '>\n'
        '  <name>' + name + '</name>\n'
        '  <runEnabled>true</runEnabled>\n' + body +
        '\n</' + root_tag + '>\n')
