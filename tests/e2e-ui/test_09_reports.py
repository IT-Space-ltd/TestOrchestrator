"""Flow 9 — Reports UI: charts, structured builder, saved/shared reports, links."""
import re
from playwright.sync_api import expect

from conftest import BASE_URL
from test_02_users import _login_tester


def test_reports_chart_filter_builder_saved_shared_and_share_link(browser, admin_page):
    page = admin_page
    page.goto("/reports?report_type=trends")
    expect(page.locator("h1")).to_contain_text("Reports")
    expect(page.locator(".js-plotly-plot").first).to_be_visible()

    page.goto("/reports?report_type=comparison")
    expect(page.locator("select[name=a_key]").first).to_be_visible()
    page.locator("select[name=a_key]").first.select_option("outcome")
    page.locator("input[name=a_value]").first.fill("passed")
    page.locator("button[data-add-filter='a']").click()
    # initial render is two rows — the deliberate days=30 default
    # (routes._comparison_filters setdefault) plus one blank editing
    # row — so one Add yields three
    expect(page.locator("tbody[data-filter-rows=a] tr.filter-row")).to_have_count(3)

    page.goto("/reports?report_type=execution-summary")
    page.locator("details.report-definitions summary").click()
    page.fill("input[name=definition_name]", "ui-shared-report")
    page.select_option("select[name=scope]", "shared")
    page.locator("details.report-definitions button", has_text="Save report").click()
    expect(page.locator("body")).to_contain_text("My reports")
    expect(page.locator("body")).to_contain_text("ui-shared-report")

    row = page.locator("tr", has_text="ui-shared-report").first
    row.get_by_text("Rename/edit").click()
    expect(page.locator("h1")).to_contain_text("Edit saved report")
    page.fill("input[name=expires_hours]", "1")
    page.get_by_role("button", name="Create expiring link").click()
    body = page.inner_text("body")
    match = re.search(r"https?://\S+/reports/shared/\S+", body)
    assert match, body
    share_url = match.group(0)

    ctx = browser.new_context(ignore_https_errors=True, base_url=BASE_URL)
    tester = ctx.new_page()
    _login_tester(tester)
    tester.goto(share_url)
    tester.wait_for_url(lambda url: "/reports" in url)
    expect(tester.locator("h1")).to_contain_text("Reports")
    expect(tester.locator("body")).to_contain_text("executions")
    ctx.close()
