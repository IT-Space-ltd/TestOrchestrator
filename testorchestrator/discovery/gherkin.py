"""Bounded line-based Gherkin parser — shared by behave and
pytest-bdd adapters. Explicitly SUPPORTED syntax (English
keywords only): Feature:, Background:, Scenario[:], Scenario
Outline[/Template]:, Examples:, @tags (file + scenario level),
doc strings (\"\"\" and ```) skipped as multiline content.
Unsupported constructs (localized keywords, Rules, background
steps referencing) produce partial-discovery warnings, never
falsely validated selections.
"""
import re
from .base import MAX_FILE

BACKGROUND = 'Background:'

KW = ("Feature:", BACKGROUND, "Scenario Outline:",
      "Scenario Template:", "Scenario:", "Examples:", "Rule:")


class _FeatureState:
    def __init__(self, rel):
        self.out = {"title": "", "tags": [], "scenarios": [], "warnings": []}
        self.pending_tags = []
        self.pending_step_tags = []
        self.current = None
        self.seen_step = False
        self.localized = set()
        self.rel = rel

    def add_tags(self, line):
        tokens = [t.lstrip("@") for t in line.split() if t.startswith("@")]
        if self.current is None and not self.out["scenarios"] and \
                not self.out["title"]:
            self.pending_tags += tokens
        else:
            self.pending_step_tags += tokens

    def start_scenario(self, line, keyword, line_no):
        self.current = {
            "name": line.split(":", 1)[1].strip(),
            "line": line_no,
            "kind": "scenario",
            "outline": "Outline" in keyword or "Template" in keyword,
            "tags": self.pending_tags + self.pending_step_tags,
            "examples": 0,
        }
        self.pending_tags, self.pending_step_tags = [], []
        self.out["scenarios"].append(self.current)

    def scenario_keyword(self, line, line_no):
        for keyword in ("Scenario Outline:", "Scenario Template:",
                        "Scenario:", BACKGROUND):
            if not line.startswith(keyword):
                continue
            if keyword == BACKGROUND:
                self.current = None
                self.pending_step_tags = []
            else:
                self.start_scenario(line, keyword, line_no)
            return True
        return False

    def examples(self, line_no):
        if self.current is not None and self.current["outline"]:
            self.current["examples"] += 1
        else:
            self.out["warnings"].append(
                f"{self.rel}:{line_no}: Examples: outside a "
                "scenario outline")

    def plain_line(self, line):
        if re.match(r"^(Given|When|Then|And|But)\b", line):
            self.seen_step = True
            return
        if re.match(r"^[\|\-#\s\*]", line):
            return
        if line and not self.seen_step and self.out["title"] == "" and \
                not any(line.startswith(k) for k in KW):
            # looks like non-English keywords or free text
            self.localized.add(line.split()[0] if line else "")

    def feature(self, line):
        self.out["title"] = line.split(":", 1)[1].strip()
        self.out["tags"] += self.pending_tags
        self.pending_tags = []

    def rule(self, line_no):
        self.out["warnings"].append(
            f"{self.rel}:{line_no}: Rule: not supported — scenarios "
            "still listed but rule grouping ignored")


def _parse_content_line(state, line, line_no):
    if line.startswith("@"):
        state.add_tags(line)
    elif line.startswith("Feature:"):
        state.feature(line)
    elif line.startswith("Rule:"):
        state.rule(line_no)
    elif line.startswith("Examples:"):
        state.examples(line_no)
    elif not state.scenario_keyword(line, line_no):
        state.plain_line(line)


def parse_feature(text, rel=""):
    """Return dict {title, tags, scenarios:[{name, line, kind,
    tags, outline, examples:int}], warnings:[]}."""
    state = _FeatureState(rel)
    in_doc = False
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if in_doc:
            if line.startswith(('"""', "```")):
                in_doc = False
            continue
        if line.startswith(('"""', "```")):
            in_doc = True
            continue
        if line and not line.startswith("#"):
            _parse_content_line(state, line, line_no)
    if state.localized:
        state.out["warnings"].append(
            f"{rel}: unrecognised keywords {sorted(state.localized)[:4]} — "
            "localized Gherkin is not supported; inventory may be "
            "partial")
    return state.out
