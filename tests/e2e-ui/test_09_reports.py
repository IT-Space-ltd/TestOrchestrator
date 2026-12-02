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
    # State-independent: the section auto-opens once definitions exist, so
    # clicking the summary would CLOSE it again — force it open instead.
    page.locator("details.report-definitions").evaluate("d => d.open = true")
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
    # The link is generated from the install's advertised base URL (correct
    # for production on standard ports); point it at this scratch install's
    # actual base so the share-access feature itself is what gets verified.
    from urllib.parse import urlparse, urlunparse
    share_url = urlunparse(urlparse(share_url)._replace(
        scheme=urlparse(BASE_URL).scheme, netloc=urlparse(BASE_URL).netloc))

    # Explicit repeatable setup (was a hidden dependency on test_02 having
    # run first): ensure the tester account exists on this install.
    from test_02_users import TESTER_PW
    page.goto("/system/users")
    if "ui-tester" not in page.inner_text("body"):
        page.locator("details.add-block summary").click()
        form = page.locator("details.add-block")
        form.locator("input[name=username]").fill("ui-tester")
        form.locator("input[name=display_name]").fill("UI Tester")
        form.locator("input[name=role][value=tester]").check()
        form.locator("input[name=temporary_password]").fill(TESTER_PW)
        page.locator("details.add-block button[type=submit]", has_text="Create").click()
        page.wait_for_load_state("load")

    ctx = browser.new_context(ignore_https_errors=True, base_url=BASE_URL)
    tester = ctx.new_page()
    _login_tester(tester)
    assert "/login" not in tester.url, "tester login failed — explicit setup broken"
    tester.goto(share_url)
    tester.wait_for_url(lambda url: "/reports" in url)
    expect(tester.locator("h1")).to_contain_text("Reports")
    expect(tester.locator("body")).to_contain_text("executions")
    ctx.close()
