"""Create custom report definition and PDF/DOCX/XLSX schedules through the installed UI."""
import json
import re
import sqlite3
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()
BASE = "https://127.0.0.1:8445"
DB = "/home/szefi/to-chart-verify-85c/data/testorchestrator.db"
OUT = Path(__file__).resolve().parent / "scheduled"
OUT.mkdir(parents=True, exist_ok=True)
SECTIONS = [
    "outcome-trend-chart", "pass-rate-chart", "duration-chart",
    "failure-chart", "failure-kind-chart", "schedule-reliability-chart",
    "utilization-chart", "framework-comparison-chart",
]


def login():
    s = requests.Session(); s.verify = False
    r = s.get(BASE + "/login", timeout=15)
    csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text).group(1)
    r = s.post(BASE + "/login", data={
        "csrf_token": csrf, "username": "Admin", "password": "admin123"},
        headers={"Referer": BASE + "/login", "Origin": BASE}, allow_redirects=False, timeout=15)
    if r.status_code not in (302, 303):
        raise RuntimeError("login failed")
    return s


def csrf_from_page(s, path):
    r = s.get(BASE + path, headers={"Referer": BASE + "/reports"}, timeout=15)
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text)
    if not match:
        match = re.search(r'data-csrf="([^"]+)"', r.text)
    if not match:
        raise RuntimeError(f"no csrf on {path}: status {r.status_code}")
    return match.group(1), r.text


def main():
    s = login()
    csrf, _ = csrf_from_page(s, "/reports?report_type=custom")
    config = {"report_type": "custom", "filters": {"days": "30"},
              "builder_sections": SECTIONS}
    name = "Frozen chart verification custom report"
    r = s.post(BASE + "/reports/definitions/save", data={
        "csrf_token": csrf, "definition_name": name,
        "description": "Automated frozen-artifact chart export verification",
        "scope": "private", "config_json": json.dumps(config)},
        headers={"Referer": BASE + "/reports", "Origin": BASE}, allow_redirects=False, timeout=20)
    if r.status_code not in (302, 303):
        raise RuntimeError(f"definition save failed: {r.status_code} {r.text[:300]}")
    con = sqlite3.connect(DB)
    row = con.execute(
        "select id, config_json from report_definitions where owner_username='Admin' and name=? order by created_at desc limit 1",
        (name,)).fetchone()
    if not row:
        raise RuntimeError("definition not found after UI save")
    definition_id, config_json = row
    schedule_ids = {}
    for fmt in ("pdf", "docx", "xlsx"):
        csrf, _ = csrf_from_page(s, f"/reports/definitions/{definition_id}/edit")
        r = s.post(BASE + f"/reports/definitions/{definition_id}/schedules/create", data={
            "csrf_token": csrf, "interval_minutes": "15", "format": fmt},
            headers={"Referer": BASE + f"/reports/definitions/{definition_id}/edit", "Origin": BASE},
            allow_redirects=False, timeout=20)
        if r.status_code not in (302, 303):
            raise RuntimeError(f"schedule {fmt} failed: {r.status_code} {r.text[:300]}")
    rows = con.execute(
        "select id, format, next_run_at from report_schedules where definition_id=?", (definition_id,)).fetchall()
    for schedule_id, fmt, _next in rows:
        schedule_ids[fmt] = schedule_id
    # Make the UI-created schedules due, then leave firing to the real frozen worker.
    con.execute("update report_schedules set next_run_at=? where definition_id=?",
                ("2000-01-01 00:00:00.000000", definition_id))
    con.commit(); con.close()
    result = {"definition_id": definition_id, "definition_config": json.loads(config_json),
              "schedule_ids": schedule_ids, "ui_created_formats": sorted(schedule_ids)}
    (OUT / "setup.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
