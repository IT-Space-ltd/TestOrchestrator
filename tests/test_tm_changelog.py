"""Regression checks for the editorial structure of the 2.9.0 changelog."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"


def _unreleased_290_section():
    text = CHANGELOG.read_text(encoding="utf-8")
    section = text.split("## [2.9.0] — unreleased", 1)[1]
    return section.split("\n## [2.8.2]", 1)[0]


def test_290_section_stays_unreleased_and_uses_conventional_sections():
    section = _unreleased_290_section()
    headings = re.findall(r"^### (.+)$", section, re.MULTILINE)
    assert headings == ["Added", "Changed", "Removed", "Fixed", "Security"]


def test_290_incremental_entries_are_grouped_for_release_readers():
    section = _unreleased_290_section()
    top_level_entries = re.findall(r"^- \*\*", section, re.MULTILINE)
    all_top_level_entries = re.findall(r"^- ", section, re.MULTILINE)
    assert len(top_level_entries) == len(all_top_level_entries)
    assert len(top_level_entries) < 60
    assert "Product rename tier" not in section
    assert "the major feature of 2.9.0" not in section
    for grouping in (
        "**Projects, specification and requirement data.**",
        "**Planning and manual execution.**",
        "**Reports, content exchange and programmatic access.**",
    ):
        assert grouping in section


def test_290_avoids_internal_identifiers_and_task_archaeology():
    section = _unreleased_290_section()
    assert not re.search(
        r"\b(?:REP|REQ|EXE|WFL|CPY|STO|UIX|GX|T|D)-\d+\b", section)
    assert "REP report set" not in section
    assert "WFL state/actor table" not in section
    assert "Delta" not in section
    assert not re.search(r"\b\d+\s+tests?\b", section)
    assert not re.search(r"migration `[0-9a-z]{10,}`", section)


def test_290_user_visible_facts_survive_editorial_merging():
    section = " ".join(_unreleased_290_section().split())
    for phrase in (
        "arktos-cryosphere-<ver>-linux-x86_64.tar.gz",
        "Arktos-Cryosphere-Buildbot-Worker-Setup",
        "`TO_*` environment variables",
        "5,000-case projects",
        "mandatory dry-run preview",
        "1,000 watches",
        "35 days by default",
        "schema-versioned XML",
        "Enter in the search box",
        "Open/Closed separately from Active/Inactive",
        "at least ten characters",
        "never outbound mail",
        "private-target refusal",
    ):
        assert phrase in section
