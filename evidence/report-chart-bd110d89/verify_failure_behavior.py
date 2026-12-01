"""Verify immediate and scheduled failure semantics while the packaged font is sabotaged."""
import json
import re
import sqlite3
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()
BASE = "https://127.0.0.1:8445"
DB = "/home/szefi/to-chart-verify-bd1/data/testorchestrator.db"
DATA = Path("/home/szefi/to-chart-verify-bd1/data")
OUT = Path(__file__).resolve().parent / "failure"
OUT.mkdir(parents=True, exist_ok=True)


def login():
    s = requests.Session(); s.verify = False
    r = s.get(BASE + "/login", timeout=15)
    csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text).group(1)
    r = s.post(BASE + "/login", data={
        "csrf_token": csrf, "username": "Admin", "password": "admin123"},
        headers={"Referer": BASE + "/login", "Origin": BASE},
        allow_redirects=False, timeout=15)
    if r.status_code not in (302, 303):
        raise RuntimeError(f"login failed: {r.status_code}")
    return s


def csrf_from_reports(s, report_type):
    page = s.get(BASE + f"/reports?report_type={report_type}&days=30",
                 headers={"Referer": BASE + "/"}, timeout=15)
    return re.search(r'data-csrf="([^"]+)"', page.text).group(1)


def post_export(s, report_type):
    csrf = csrf_from_reports(s, report_type)
    return s.post(BASE + "/reports/export/pdf", data={
        "csrf_token": csrf, "report_type": report_type, "days": "30"},
        headers={"Referer": BASE + "/reports", "Origin": BASE}, timeout=30)


def main():
    s = login()
    charted = post_export(s, "trends")
    chartless = post_export(s, "execution-summary")

    con = sqlite3.connect(DB)
    before_ids = {row[0] for row in con.execute("select id from report_runs")}
    con.execute("update report_schedules set next_run_at=?, enabled=1",
                ("2000-01-01 00:00:00.000000",))
    con.commit()
    deadline = time.time() + 90
    new_rows = []
    while time.time() < deadline:
        rows = con.execute(
            "select id,status,file_path,error_text from report_runs order by created_at").fetchall()
        new_rows = [row for row in rows if row[0] not in before_ids]
        if len(new_rows) >= 3 and all(row[1] in ("complete", "failed") for row in new_rows[:3]):
            break
        time.sleep(2)
    new_rows = new_rows[:3]
    con.close()

    result = {
        "immediate_charted": {
            "status": charted.status_code,
            "content_type": charted.headers.get("content-type", ""),
            "bytes": len(charted.content),
            "is_pdf": charted.content.startswith(b"%PDF-"),
            "body_prefix": charted.text[:600],
        },
        "immediate_chartless_resource": {
            "status": chartless.status_code,
            "content_type": chartless.headers.get("content-type", ""),
            "bytes": len(chartless.content),
            "is_pdf": chartless.content.startswith(b"%PDF-"),
            "body_prefix": chartless.text[:600],
        },
        "scheduled_failures": [
            {"id": row[0], "status": row[1], "file_path": row[2],
             "file_exists": bool(row[2]) and (DATA / row[2]).exists(),
             "error_text": row[3]}
            for row in new_rows
        ],
    }
    failures = []
    if not (charted.status_code == 500 and not charted.content.startswith(b"%PDF-")
            and "<html" not in charted.text.lower()
            and "Report chart rendering failed" in charted.text
            and "Cause:" in charted.text and "packaged report font" in charted.text):
        failures.append("charted immediate export did not fail with actionable plaintext")
    if not (chartless.status_code == 500 and not chartless.content.startswith(b"%PDF-")
            and "<html" not in chartless.text.lower()
            and "Report export generation failed" in chartless.text
            and "Cause:" in chartless.text and "packaged PDF font" in chartless.text):
        failures.append("chartless resource failure did not produce actionable plaintext")
    if len(new_rows) != 3:
        failures.append(f"expected 3 new scheduled failure rows, got {len(new_rows)}")
    for row in result["scheduled_failures"]:
        if row["status"] != "failed":
            failures.append(f"scheduled row {row['id']} status {row['status']} != failed")
        if row["file_path"] or row["file_exists"]:
            failures.append(f"scheduled row {row['id']} retained a partial file")
        if "packaged report font" not in row["error_text"]:
            failures.append(f"scheduled row {row['id']} lacks actionable font cause")
    result["failures"] = failures
    (OUT / "failure-summary.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({"failures": failures,
                      "charted_status": charted.status_code,
                      "chartless_status": chartless.status_code,
                      "scheduled_statuses": [r["status"] for r in result["scheduled_failures"]]}, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
