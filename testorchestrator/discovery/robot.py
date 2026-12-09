"""Robot Framework adapter — bounded `.robot` parser. Supported
syntax: `*** Test Cases ***` section names (column-0 lines),
`[Tags]`, `[Template]`, section headers, native Given/When/Then
steps inside a test (distinct from raw .feature Gherkin — a Robot
GWT case is a normal robot test whose keyword names happen to
start with those words). Executable selectors: file-level suite
path + `--test 'name'` (exact within its suite file; duplicates
across files disambiguated by the suite arg).
Unsupported constructs (resources/variables in tests, task
sections≠test sections, template resolution) → warnings.
"""
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)

KIND = "robot"
SECTIONS = ("*** test cases ***", "*** tasks ***",
            "*** settings ***", "*** keywords ***",
            "*** variables ***", "*** comments ***")
GWT = ("given ", "when ", "then ", "and ", "but ")


def _robot_section_state(low):
    if low in SECTIONS:
        return low in ("*** test cases ***", "*** tasks ***")
    if low.startswith("***"):
        return False
    return None


def _apply_robot_test_line(cur, stripped):
    low = stripped.lower()
    if low.startswith("[tags]"):
        cur["tags"] += [t.strip() for t in stripped[6:].split() if t.strip()]
    elif low.startswith("[template]"):
        cur["templated"] = True
    elif low.startswith(GWT):
        cur["gwt"] = True


def _robot_line_kind(raw, line):
    if not line.strip() or line.lstrip().startswith("#"):
        return "skip"
    if raw[0] not in " \t":
        return "test"
    return "detail"


def _parse_robot(text, _rel, _res):
    """Yield (name, line, tags, templated, gwt) per test."""
    in_tests = False
    cur = None
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        low = line.strip().lower()
        section = _robot_section_state(low)
        if section is not None:
            in_tests = section
            cur = None
            continue
        if not in_tests:
            continue
        kind = _robot_line_kind(raw, line)
        if kind == "skip":
            continue
        if kind == "test":
            # new test name at column 0
            if cur:
                yield cur
            cur = {"name": line.strip(), "line": i, "tags": [],
                   "templated": False, "gwt": False}
            continue
        if cur is not None:
            _apply_robot_test_line(cur, line.strip())
    if cur:
        yield cur


def _robot_parse_settings(ctx, res):
    roots = ctx.fp.test_roots() or ["tests"]
    inc = ctx.fp.include() or ["*.robot"]
    exc = ctx.fp.exclude()
    res.effective["test_roots"] = setting(
        roots, "override" if ctx.fp.test_roots() else "default")
    res.effective["include"] = setting(
        inc, "override" if ctx.fp.include() else "default")
    res.effective["exclude"] = setting(
        exc, "override" if exc else "default")
    return roots, inc, exc


def _robot_test_item(p, rel, test):
    warn = ""
    if test["templated"]:
        warn = ("[Template] case — template expansion "
                "requires native collection")
    tags = ",".join(test["tags"])
    if test["gwt"]:
        tags = (tags + ",GWT-style").strip(",")
    return Item(
        kind="test", path=rel, name=test["name"],
        parent=p.stem, node_id=test["name"], granularity="test",
        selectable=True, tags=tags, warnings=warn)


def _parse_robot_file(p, base, rel, res):
    text = read_text_bounded(p, res.warnings, rel)
    if text is None:
        return False
    tests = list(_parse_robot(text, rel, res))
    if not tests:
        return False
    res.items.append(Item(
        kind="suite", path=rel, name=p.stem,
        parent=str(p.parent.relative_to(base)),
        node_id=rel, granularity="file", selectable=True,
        tags=f"{len(tests)} tests"))
    for test in tests:
        res.items.append(_robot_test_item(p, rel, test))
        if test["templated"]:
            res.needs_native = True
    return True


def _scan_robot_root(root, base, inc, exc, res):
    found = False
    rd = base / root
    if not rd.is_dir():
        res.warnings.append(f"test root {root!r} not found")
        return False
    for p in iter_files(rd, base, res.warnings):
        if p.suffix != ".robot" or not glob_match(p.name, inc):
            continue
        rel = rel_posix(p, base)
        if exc and glob_match(rel, exc):
            continue
        found = _parse_robot_file(p, base, rel, res) or found
    return found


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    roots, inc, exc = _robot_parse_settings(ctx, res)
    found = False
    for root in roots:
        found = _scan_robot_root(root, base, inc, exc, res) or found
    if not found:
        res.warnings.append("no .robot suites with tests discovered")
    return res
