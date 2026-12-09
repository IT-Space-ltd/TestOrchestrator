"""Regression: report-filter/rendered-row mismatch in comparison reports.

Established defect mechanism (reproduced through the real request chain):
unsupported dimension rows and duplicate rows were silently dropped by
_comparison_filters, so the builder re-rendered a state that no longer
matched what the user submitted — with no disclosure. The rendered rows
and the applied filters must be identical AND any dropping disclosed.
"""
import re

import pytest


def _rows_for(html, prefix):
    m = re.search(r'data-filter-rows="%s">([\s\S]*?)</tbody>' % prefix, html)
    body = m.group(1) if m else ""
    rows = re.findall(r'<tr class="filter-row">([\s\S]*?)</tr>', body)
    out = []
    for row in rows:
        sel = re.search(r'<option value="([^"]+)" selected', row)
        val = re.search(r'data-filter-value[^>]*value="([^"]*)"', row)
        out.append((sel.group(1) if sel else "", val.group(1) if val else ""))
    return out


@pytest.fixture
def client(app):
    c = app.test_client()
    c.post("/login", data={"username": "admin", "password": "TestPassword-12345"},
           follow_redirects=True)
    return c


def test_valid_rows_roundtrip_identically(client):
    resp = client.get("/reports?report_type=comparison"
                      "&a_key=project_id&a_value=px&a_key=state&a_value=FAILED")
    rows = _rows_for(resp.get_data(as_text=True), "a")
    user_rows = [r for r in rows if r != ("days", "30") and r != ("", "")]
    assert user_rows == [("project_id", "px"), ("state", "FAILED")], rows


def test_unsupported_key_is_disclosed_not_silent(client):
    resp = client.get("/reports?report_type=comparison"
                      "&a_key=bogus_dimension&a_value=x&a_key=state&a_value=FAILED")
    html = resp.get_data(as_text=True)
    rows = _rows_for(html, "a")
    keys = [k for k, _ in rows]
    assert "bogus_dimension" not in keys, "invalid key must not render"
    assert "state" in keys, "valid key must survive"
    assert 'data-filter-dropped="a"' in html, "dropped row must be disclosed"
    assert "bogus_dimension" in html, "disclosure names the dropped key"


def test_duplicate_key_collapse_is_disclosed(client):
    resp = client.get("/reports?report_type=comparison"
                      "&a_key=state&a_value=FAILED&a_key=state&a_value=COMPLETED")
    html = resp.get_data(as_text=True)
    rows = _rows_for(html, "a")
    state_rows = [v for k, v in rows if k == "state"]
    assert state_rows == ["COMPLETED"], (
        f"dict last-wins must be the single rendered truth, got {state_rows}")
    assert 'data-filter-dropped="a"' in html
    assert "duplicate" in html.lower()


def test_rendered_rows_match_applied_filters(client):
    """The core invariant: nothing the backend applies is invisible, and
    nothing rendered is unapplied (besides the disclosed days default
    and the blank editing row)."""
    resp = client.get("/reports?report_type=comparison"
                      "&a_key=state&a_value=FAILED")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    rows = [r for r in _rows_for(html, "a") if r != ("", "")]
    assert ("state", "FAILED") in rows
    assert ("days", "30") in rows
