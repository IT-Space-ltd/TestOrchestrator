"""Katalon discovery adapter — reproduces the legacy
`gitsync.discover_project` semantics exactly: one `.prj` under the
scope root, `.tc` cases under Test Cases/, `.ts` suites vs
collections by XML root tag under Test Suites/, `.glbl` profile
names under Profiles/. Static only; never executes repo code."""
import json
import xml.etree.ElementTree as ET

from .base import (Item, Result, SKIP_DIRS, MAX_FILE, iter_files,
                   safe_under, rel_posix, setting)
from ..repo_paths import canonical_repo_path

KIND = "katalon"


def _xml_root(path):
    try:
        if path.stat().st_size > MAX_FILE:
            return None, "oversized"
        for _ev, el in ET.iterparse(str(path), events=("start",)):
            return el.tag.split("}")[-1], None
    except Exception as exc:
        return None, f"malformed: {type(exc).__name__}"
    return None, "malformed: empty"


def _katalon_project_root(base, res):
    prjs = [p for p in base.rglob("*.prj")
            if not any(part.startswith(".") or part in SKIP_DIRS
                       for part in p.parts)]
    prjs = [p for p in prjs if safe_under(p, base)]
    if not prjs:
        res.warnings.append(
            "no Katalon .prj file found under the bound path — "
            "not a Katalon project root")
        res.effective[".prj detection"] = setting("none found",
                                                  "default")
        return None
    if len(prjs) > 1:
        names = ", ".join(rel_posix(p, base) for p in prjs[:5])
        res.warnings.append(
            f"multiple .prj files — select one explicitly: {names}")
        res.effective[".prj detection"] = setting(
            f"ambiguous ({len(prjs)})", "default")
        return None
    root = prjs[0].parent
    res.effective[".prj root"] = setting(
        rel_posix(root, base), "config")
    return root


def _scan_katalon_cases(root, base, res):
    for p in iter_files(root / "Test Cases", base, res.warnings):
        if p.suffix != ".tc":
            continue
        res.items.append(Item(
            kind="case", path=rel_posix(p, root), name=p.stem,
            parent=rel_posix(p.parent, root), selectable=False,
            granularity="case"))


def _suite_xml_details(p, kind):
    members, dynamic, run_mode = [], False, ""
    try:
        r = ET.parse(str(p)).getroot()
        if kind == "suite":
            members = [canonical_repo_path(t.text.strip())
                       for t in r.findall(".//testCaseLink/testCaseId")
                       if t.text]
            explicit = bool(r.findall(".//testCaseRunType"))
            hint = "dynamic" in (r.findtext("name") or "").lower()
            dynamic = explicit
            warning_suffix = ""
            if hint and not explicit:
                warning_suffix = " name suggests dynamic (unverified)"
        else:
            members = [canonical_repo_path(t.text.strip())
                       for t in r.findall(
                           ".//TestSuiteRunConfiguration/testSuiteEntity")
                       if t.text]
            run_mode = (r.findtext(".//runMode") or "").strip()
            warning_suffix = ""
    except Exception:
        warning_suffix = " members unparseable"
    return members, dynamic, run_mode, warning_suffix


def _scan_katalon_suite_file(p, root, res):
    tag, warn = _xml_root(p)
    if warn:
        res.warnings.append(f"{rel_posix(p, root)}: {warn}")
    kind = "collection" if tag == "TestSuiteCollectionEntity" \
        else "suite"
    members, dynamic, run_mode = [], False, ""
    if tag:
        members, dynamic, run_mode, suffix = _suite_xml_details(p, kind)
        warn = (warn or "") + suffix
    tags = ""
    if kind == "collection" and run_mode:
        tags = f"runmode:{run_mode.upper()}"
    res.items.append(Item(
        kind=kind, path=rel_posix(p, root), name=p.stem,
        parent=rel_posix(p.parent, root), members=members,
        dynamic=dynamic, warnings=warn or "", tags=tags,
        granularity="file", selectable=True))


def _scan_katalon_suites(root, base, res):
    for p in iter_files(root / "Test Suites", base, res.warnings):
        if p.suffix in (".ts", ".tsc"):
            _scan_katalon_suite_file(p, root, res)


def _scan_katalon_profiles(root, base, res):
    for p in iter_files(root / "Profiles", base, res.warnings):
        if p.suffix == ".glbl":
            res.items.append(Item(
                kind="profile", path=rel_posix(p, root), name=p.stem,
                selectable=False, granularity="case"))


def parse(ctx) -> Result:
    """ctx.base = worktree + subdirectory + project_root (already
    containment-resolved by the caller)."""
    res = Result(method="static")
    base = ctx.base
    res.effective["project_root"] = setting(
        canonical_repo_path(ctx.fp.project_root or ""), "override")
    root = _katalon_project_root(base, res)
    if root is None:
        return res
    _scan_katalon_cases(root, base, res)
    _scan_katalon_suites(root, base, res)
    _scan_katalon_profiles(root, base, res)
    res.items.sort(key=lambda i: (i.kind, i.path))
    return res


# serialize for DiscoveredItem rows
def member_json(item: Item) -> str:
    return json.dumps(item.members or [])
