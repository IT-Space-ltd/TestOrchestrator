"""Behavioral coverage for scheduled saved-report generation helpers."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import current_app

from testorchestrator import settings as settings_mod
from testorchestrator.extensions import db
from testorchestrator.models import AuditEvent
from testorchestrator.reporting import builder, queries, scheduled


BERLIN = "Europe/Berlin"
GENERATED_REPORTS = "generated-reports"


def definition(config_json="{}", report_type="execution-summary"):
    return SimpleNamespace(config_json=config_json, report_type=report_type)


def test_retention_limits_decode_missing_invalid_and_clamped_values(app, monkeypatch):
    with app.app_context():
        values = {
            "report_files_keep_count": None,
            "report_files_max_age_days": "not-a-number",
            "report_files_total_cap_bytes": ["not-an-integer"],
        }
        monkeypatch.setattr(
            settings_mod, "get", lambda key, default=None: values.get(key, default))

        assert scheduled._retention_limits() == {
            "keep": scheduled.DEFAULT_KEEP_COUNT,
            "age": scheduled.DEFAULT_MAX_AGE_DAYS,
            "cap": scheduled.DEFAULT_TOTAL_CAP_BYTES,
        }

        values.update({
            "report_files_keep_count": "-4",
            "report_files_max_age_days": "0",
            "report_files_total_cap_bytes": "1024",
        })
        assert scheduled._retention_limits() == {"keep": 1, "age": 0, "cap": 1024}


def test_generated_reports_disk_use_counts_files_not_parts_or_directories(app):
    with app.app_context():
        assert scheduled.generated_reports_disk_use() == 0

        root = Path(current_app.instance_path) / GENERATED_REPORTS
        root.mkdir(parents=True)
        (root / "report-a.csv").write_bytes(b"abc")
        (root / "report-b.xlsx").write_bytes(b"defg")
        (root / "partial.pdf.part").write_bytes(b"ignored")
        nested = root / "nested-directory"
        nested.mkdir()
        (nested / "nested.csv").write_bytes(b"not-counted")

        assert scheduled.generated_reports_disk_use() == 7


class _FakeEntry:
    def __init__(self, name, size=0, is_file=True, error=False):
        self.name = name
        self._size = size
        self._is_file = is_file
        self._error = error

    def is_file(self):
        if self._error:
            raise OSError("simulated metadata failure")
        return self._is_file

    def stat(self):
        if self._error:
            raise OSError("simulated stat failure")
        return SimpleNamespace(st_size=self._size)


class _FakeGeneratedRoot:
    def __init__(self, entries=(), root_error=False):
        self._entries = entries
        self._root_error = root_error

    def __truediv__(self, child):
        assert child == GENERATED_REPORTS
        return self

    def is_dir(self):
        if self._root_error:
            raise OSError("simulated unreadable root")
        return True

    def iterdir(self):
        return iter(self._entries)


def test_generated_reports_disk_use_tolerates_entry_and_root_io_errors(app, monkeypatch):
    with app.app_context():
        entries = [
            _FakeEntry("good.csv", size=5),
            _FakeEntry("broken.csv", size=100, error=True),
            _FakeEntry("unfinished.csv.part", size=100),
            _FakeEntry("directory", is_file=False),
        ]
        monkeypatch.setattr(
            scheduled, "Path", lambda _base: _FakeGeneratedRoot(entries))
        assert scheduled.generated_reports_disk_use() == 5

        monkeypatch.setattr(
            scheduled, "Path", lambda _base: _FakeGeneratedRoot(root_error=True))
        assert scheduled.generated_reports_disk_use() == 0


@pytest.mark.parametrize(("config_json", "expected"), [
    ('{"filters": {"days": "7"}, "report_type": "trends"}',
     {"filters": {"days": "7"}, "report_type": "trends"}),
    ("", {}),
    ('["not", "a", "dict"]', {}),
    ("not-json", {}),
])
def test_config_accepts_only_well_formed_json_objects(config_json, expected):
    assert scheduled._config(definition(config_json=config_json)) == expected


def test_config_treats_non_text_config_as_empty():
    assert scheduled._config(definition(config_json=object())) == {}


def test_report_and_csv_dispatches_comparison_custom_mapped_and_refuses_unknown(monkeypatch):
    owner = SimpleNamespace(timezone=BERLIN)
    calls = []

    def comparison_report(owner_arg, filters, filters_b, tz):
        calls.append(("comparison", owner_arg, filters, filters_b, tz.key))
        return {"kind": "comparison"}

    def comparison_csv(report):
        calls.append(("comparison-csv", report))
        return "comparison-csv-body"

    def compute_custom(owner_arg, filters, sections, tz):
        calls.append(("custom", owner_arg, filters, sections, tz.key))
        return {"kind": "custom"}, "custom-csv-body", {"custom": "figure"}

    def execution_summary(owner_arg, filters, tz):
        calls.append(("summary", owner_arg, filters, tz.key))
        return {"kind": "summary"}

    def execution_csv(report):
        calls.append(("summary-csv", report))
        return "summary-csv-body"

    monkeypatch.setattr(queries, "comparison_report", comparison_report)
    monkeypatch.setattr(queries, "comparison_csv", comparison_csv)
    monkeypatch.setattr(builder, "compute_custom_report", compute_custom)
    monkeypatch.setattr(queries, "execution_summary", execution_summary)
    monkeypatch.setattr(queries, "execution_csv", execution_csv)

    comparison_definition = definition(config_json=json.dumps({
        "report_type": "comparison",
        "filters": {"days": "7"},
        "filters_b": {"days": "14"},
    }))
    rtype, report, body, tz = scheduled._report_and_csv(comparison_definition, owner)
    assert (rtype, report, body, tz.key) == (
        "comparison", {"kind": "comparison"}, "comparison-csv-body", BERLIN)

    custom_sections = [{"type": "metric", "metric": "pass-rate"}]
    custom_definition = definition(config_json=json.dumps({
        "report_type": "custom",
        "filters": {"days": "30"},
        "builder_sections": custom_sections,
    }))
    rtype, report, body, tz = scheduled._report_and_csv(custom_definition, owner)
    assert (rtype, report, body, tz.key) == (
        "custom", {"kind": "custom"}, "custom-csv-body", BERLIN)

    summary_definition = definition(config_json=json.dumps({
        "report_type": "execution-summary", "filters": {"project": "p1"}}))
    rtype, report, body, tz = scheduled._report_and_csv(summary_definition, owner)
    assert (rtype, report, body, tz.key) == (
        "execution-summary", {"kind": "summary"}, "summary-csv-body", BERLIN)

    unsupported_definition = definition(report_type="unknown")
    with pytest.raises(ValueError, match="unsupported scheduled report type"):
        scheduled._report_and_csv(unsupported_definition, owner)

    assert calls == [
        ("comparison", owner, {"days": "7"}, {"days": "14"}, BERLIN),
        ("comparison-csv", {"kind": "comparison"}),
        ("custom", owner, {"days": "30"}, custom_sections, BERLIN),
        ("summary", owner, {"project": "p1"}, BERLIN),
        ("summary-csv", {"kind": "summary"}),
    ]


def test_run_file_path_confines_generated_downloads_to_instance(app, tmp_path):
    with app.app_context():
        root = Path(current_app.instance_path).resolve()
        valid = SimpleNamespace(file_path=str(Path(GENERATED_REPORTS) / "out.csv"))

        assert scheduled._run_file_path(SimpleNamespace(file_path="")) is None
        assert scheduled._run_file_path(valid) == root / GENERATED_REPORTS / "out.csv"
        assert scheduled._run_file_path(
            SimpleNamespace(file_path="../outside.csv")) is None
        assert scheduled._run_file_path(
            SimpleNamespace(file_path=str(tmp_path / "outside.csv"))) is None
        assert scheduled._run_file_path(SimpleNamespace(file_path=".")) is None


def test_update_cap_warning_audits_transition_once_and_clears_below_cap(app):
    with app.app_context():
        root = Path(current_app.instance_path) / GENERATED_REPORTS
        root.mkdir(parents=True)
        payload = root / "large-report.csv"
        payload.write_bytes(b"12345")
        settings_mod.set("report_files_total_cap_bytes", 4)
        settings_mod.set("report_files_cap_warned", False)
        db.session.commit()

        scheduled._update_cap_warning()
        assert settings_mod.get("report_files_cap_warned") is True
        warnings = AuditEvent.query.filter_by(
            event="report_schedule.retention_cap_warning").all()
        assert len(warnings) == 1
        assert "use 5 bytes" in warnings[0].detail
        assert "cap 4" in warnings[0].detail

        scheduled._update_cap_warning()
        assert len(AuditEvent.query.filter_by(
            event="report_schedule.retention_cap_warning").all()) == 1

        settings_mod.set("report_files_total_cap_bytes", 6)
        db.session.commit()
        scheduled._update_cap_warning()
        assert settings_mod.get("report_files_cap_warned") is False
        assert len(AuditEvent.query.filter_by(
            event="report_schedule.retention_cap_warning").all()) == 1
