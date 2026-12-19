"""Delta 1 — D20/UIX-23: static template conformance lint."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TM_TEMPLATE_DIR = ROOT / "testorchestrator" / "tm" / "templates" / "tm"
STYLESHEET = ROOT / "testorchestrator" / "static" / "css" / "app.css"

CLASS_ATTR_RE = re.compile(r"\bclass\s*=\s*([\"'])(.*?)\1", re.IGNORECASE | re.DOTALL)
JINJA_EXPR_RE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
JINJA_STMT_RE = re.compile(r"\{%.*?%\}", re.DOTALL)
CLASS_TOKEN_RE = re.compile(r"[A-Za-z_-][A-Za-z0-9_-]*\Z")
DYNAMIC_PREFIX_RE = re.compile(r"([A-Za-z_-][A-Za-z0-9_-]*-)\s*\{\{.*?\}\}", re.DOTALL)

# Internal requirement identifiers are useful in specifications and
# implementation comments, but they are meaningless as product copy. Keep
# the family explicit so legitimate user-facing examples such as SHA-256,
# TC-0001 or PROJ-123 are not rejected.
SPEC_REQUIREMENT_PREFIXES = (
    "ACC", "API", "ARC", "ASG", "ATT", "BLD", "BSL", "CF", "CMP",
    "CPY", "CTR", "DOC", "ERS", "EXE", "HOME", "IMP", "INF", "INV",
    "ISS", "ITG", "KW", "KWV", "LNK", "MIL", "MOD", "MON", "OBS",
    "OPT", "PLAN", "PLAT", "PLG", "PRI", "PRJ", "REL", "REP", "REQ",
    "RES", "REV", "RTE", "SEC", "SET", "SPEC", "SRC", "STA", "STO",
    "SYN", "TIM", "TPL", "UI", "UIX", "UX", "VER", "WFL", "WS", "XCH",
)
SPEC_REQUIREMENT_ID_RE = re.compile(
    r"\b(?:" + "|".join(SPEC_REQUIREMENT_PREFIXES) + r")-\d+\b")
JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.DOTALL)

DYNAMIC_CLASS_PREFIXES = {
    "milestone-": {
        "milestone-reached", "milestone-on_track", "milestone-at_risk",
        "milestone-missed",
    },
    "priority-": {"priority-high", "priority-medium", "priority-low"},
    "result-": {
        "result-passed", "result-failed", "result-blocked", "result-skipped",
        "result-not-run",
    },
    "result-row-": {
        "result-row-passed", "result-row-failed", "result-row-blocked",
        "result-row-skipped", "result-row-not-run",
    },
}


def _stylesheet_classes():
    css = STYLESHEET.read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    css = re.sub(r"url\([^)]*\)", "url()", css)
    return set(re.findall(r"\.([A-Za-z_-][A-Za-z0-9_-]*)", css))


def _template_files():
    files = sorted(TM_TEMPLATE_DIR.glob("*.html"))
    link_panel = ROOT / "testorchestrator" / "templates" / "portal" / "_tm_link_panel.html"
    if link_panel.exists():
        files.append(link_panel)
    return files


def _class_usage(path):
    text = path.read_text(encoding="utf-8")
    static_tokens = set()
    dynamic_prefixes = set()
    unresolved_expressions = []
    unknown_prefixes = set()

    for match in CLASS_ATTR_RE.finditer(text):
        raw = match.group(2)
        for prefix_match in DYNAMIC_PREFIX_RE.finditer(raw):
            prefix = prefix_match.group(1)
            if prefix in DYNAMIC_CLASS_PREFIXES:
                dynamic_prefixes.add(prefix)
            else:
                unknown_prefixes.add(prefix)

        expressions = list(JINJA_EXPR_RE.finditer(raw))
        for expression in expressions:
            if not any(
                prefix_match.end() >= expression.start() and
                prefix_match.start() <= expression.end()
                for prefix_match in DYNAMIC_PREFIX_RE.finditer(raw)
            ):
                unresolved_expressions.append(" ".join(expression.group(1).split()))

        literal_text = JINJA_EXPR_RE.sub(" ", raw)
        literal_text = JINJA_STMT_RE.sub(" ", literal_text)
        for token in literal_text.split():
            if not CLASS_TOKEN_RE.fullmatch(token):
                continue
            if token in DYNAMIC_CLASS_PREFIXES:
                continue
            static_tokens.add(token)

    return static_tokens, dynamic_prefixes, unresolved_expressions, unknown_prefixes


def test_tm_template_classes_exist_in_stylesheet():
    css_classes = _stylesheet_classes()
    missing = []
    unresolved = []
    unknown_prefixes = []
    for path in _template_files():
        static, prefixes, unresolved_exprs, unknown = _class_usage(path)
        for token in sorted(static - css_classes):
            missing.append(f"{path.name}: {token}")
        for expression in unresolved_exprs:
            unresolved.append(f"{path.name}: {{{{ {expression} }}}}")
        for prefix in sorted(unknown):
            unknown_prefixes.append(f"{path.name}: {prefix}…")
        for prefix in sorted(prefixes):
            for expanded in sorted(DYNAMIC_CLASS_PREFIXES[prefix] - css_classes):
                missing.append(f"{path.name}: {expanded} (required for {prefix}…)")

    assert not missing, "TM template classes missing from app.css:\n" + "\n".join(missing)
    assert not unresolved, "Unbounded dynamic TM template class expressions:\n" + "\n".join(unresolved)
    assert not unknown_prefixes, "Unreviewed dynamic TM template class prefixes:\n" + "\n".join(unknown_prefixes)


def test_tm_templates_have_no_inline_handlers_styles_or_scripts():
    violations = []
    patterns = (
        (re.compile(r"\son[a-z0-9]+\s*=", re.IGNORECASE), "inline event handler"),
        (re.compile(r"\sstyle\s*=", re.IGNORECASE), "inline style"),
        (re.compile(r"<style\b", re.IGNORECASE), "inline style element"),
    )
    for path in _template_files():
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        for pattern, label in patterns:
            for match in pattern.finditer(text):
                line_number = text.count("\n", 0, match.start()) + 1
                line = lines[line_number - 1] if line_number <= len(lines) else ""
                violations.append(f"{path.name}:{line_number}: {label}: {line.strip()}")
        # PLG panels may declare external same-origin package scripts. Those
        # are not inline script: the tag must have a src attribute and an
        # empty body. A script tag without src, or one carrying text/Jinja
        # content, remains a CSP violation even though it is not yet executed.
        script_tags = re.compile(
            r"<script\b(?P<attrs>[^>]*)>(?P<body>.*?)</script\s*>",
            re.IGNORECASE | re.DOTALL)
        for match in script_tags.finditer(text):
            attrs = match.group("attrs")
            if (re.search(r"\bsrc\s*=", attrs, re.IGNORECASE)
                    and not match.group("body").strip()):
                continue
            line_number = text.count("\n", 0, match.start()) + 1
            line = lines[line_number - 1] if line_number <= len(lines) else ""
            violations.append(
                f"{path.name}:{line_number}: inline script: {line.strip()}")
        for match in re.finditer(r"<script\b(?![^>]*>)", text, re.IGNORECASE):
            line_number = text.count("\n", 0, match.start()) + 1
            violations.append(f"{path.name}:{line_number}: malformed script tag")
    assert not violations, "Inline TM template behaviour/styling violates UIX-15/UIX-23:\n" + "\n".join(violations)


def test_tm_data_driven_behaviour_is_implemented_in_shared_script():
    script = (ROOT / "testorchestrator" / "static" / "js" / "ui-inline.js").read_text(encoding="utf-8")
    assert 'addEventListener("change"' in script
    assert 'data-submit-on-change' in script
    assert "requestSubmit" in script
    assert 'data-print' in script
    assert "window.print" in script
    assert 'data-confirm' in script

    reports = (TM_TEMPLATE_DIR / "reports.html").read_text(encoding="utf-8")
    assert 'id="report" name="report" data-submit-on-change' in reports
    assert 'type="button" class="button secondary" data-print' in reports
    case_detail = (TM_TEMPLATE_DIR / "case_detail.html").read_text(encoding="utf-8")
    assert 'data-confirm="Delete this test case?"' in case_detail
    plan_detail = (TM_TEMPLATE_DIR / "plan_detail.html").read_text(encoding="utf-8")
    assert 'name="urgency" data-submit-on-change' in plan_detail


def test_tm_templates_do_not_expose_specification_requirement_ids():
    violations = []
    for path in _template_files():
        # Server-side Jinja comments never reach the user and are internal
        # implementation notes. HTML comments are not stripped: they are
        # delivered in the rendered page source.
        text = JINJA_COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
        lines = text.splitlines()
        for match in SPEC_REQUIREMENT_ID_RE.finditer(text):
            line_number = text.count("\n", 0, match.start()) + 1
            line = lines[line_number - 1] if line_number <= len(lines) else ""
            violations.append(
                f"{path.name}:{line_number}: {match.group(0)}: {line.strip()}")
    assert not violations, (
        "Specification requirement IDs must not appear in rendered templates:\n"
        + "\n".join(violations))


def _docstring_constant_ids(tree):
    constants = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            constants.add(id(first.value))
    return constants


def test_user_facing_python_strings_do_not_expose_specification_requirement_ids():
    violations = []
    package_root = ROOT / "testorchestrator"
    for path in sorted(package_root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        docstrings = _docstring_constant_ids(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant)
                    and isinstance(node.value, str)) or id(node) in docstrings:
                continue
            for match in SPEC_REQUIREMENT_ID_RE.finditer(node.value):
                compact = " ".join(node.value.split())
                violations.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: "
                    f"{match.group(0)}: {compact[:140]}")
    assert not violations, (
        "Specification requirement IDs must not appear in user-facing Python "
        "strings:\n" + "\n".join(violations))
