"""Flow 9 — Reports UI: charts, structured builder, saved/shared reports, links."""
import re
from playwright.sync_api import expect

from conftest import BASE_URL
from test_02_users import _login_tester


def _ensure_result_data(page):
    """Explicit, repeatable data setup (was a hidden dependency on earlier
    flows): unless terminal results already exist, create a project and CI
    integration through the UI, then ingest representative JUnit results
    through the real authenticated API. The token is used in-process only
    and never logged or persisted."""
    page.goto("/reports?report_type=trends")
    # the trends empty state renders an explicit explanation; its absence
    # means outcome data exists (ingestion below is idempotent regardless)
    if "No outcome data" not in page.inner_text("body"):
        return
    # create a project if none exists
    page.goto("/projects")
    if "No projects" in page.inner_text("body") or page.locator(".card a.button").count() == 0:
        page.locator("details.add-block").first.evaluate("d => d.open = true")
        page.fill("input[name=name]", "ui-report-data")
        page.fill("[name=description]", "test_09 explicit data setup")
        page.locator("details.add-block form button[type=submit]").first.click()
        page.wait_for_load_state("load")
    # first project id from the projects page links
    page.goto("/projects")
    href = page.locator("a[href*='/projects/']").first.get_attribute("href")
    import re as _re
    pid = _re.search(r"/projects/([^/]+)", href).group(1)
    # mint an ingest token through the supported integration UI
    page.goto(f"/projects/{pid}/settings/ci")
    if "t09-ingest" not in page.inner_text("body"):
        det = page.locator("details.add-block")
        if det.count():
            det.first.evaluate("d => d.open = true")
        page.locator("select[name=system]").select_option("jenkins")
        page.fill("input[name=name]", "t09-ingest")
        page.locator("form[action*='/settings/ci/new'] button[type=submit]").first.click()
        page.wait_for_load_state("load")
    body = page.inner_text("body")
    m = _re.search(r"(to_[a-f0-9]{48})", body)
    if not m:
        # token already minted in a prior run — rotate for a fresh one
        page.locator("form[action*='rotate'] button[type=submit]").first.click()
        page.wait_for_load_state("load")
        body = page.inner_text("body")
        m = _re.search(r"(to_[a-f0-9]{48})", body)
    token = m.group(1)
    junit = """<?xml version='1.0'?>
<testsuite name='t09' tests='4' failures='1' skipped='0' time='6'>
 <testcase classname='a' name='test_one' time='1'/>
 <testcase classname='a' name='test_two' time='2'/>
 <testcase classname='b' name='test_three' time='2.5'/>
 <testcase classname='b' name='test_four' time='0.5'><failure message='x'>y</failure></testcase>
</testsuite>"""
    import json as _json
    meta = _json.dumps({"system": "jenkins", "job": "t09-job", "build_number": "1"})
    page.evaluate("""async ([pid, token, meta, junit]) => {
        const fd = new FormData();
        fd.append('metadata', new Blob([meta], {type: 'application/json'}), 'meta.json');
        fd.append('results', new Blob([junit], {type: 'application/xml'}), 'results.xml');
        await fetch('/api/ingest/results?project_id=' + pid, {
            method: 'POST',
            headers: {'Authorization': 'Bearer ' + token},
            body: fd});
    }""", [pid, token, meta, junit])


def test_reports_chart_filter_builder_saved_shared_and_share_link(browser, admin_page):
    page = admin_page
    _ensure_result_data(page)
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
        page.locator("details.users-create-details > summary").click()
        form = page.locator("details.users-create-details")
        form.locator("input[name=username]").fill("ui-tester")
        form.locator("input[name=display_name]").fill("UI Tester")
        form.locator("input[name=role][value=tester]").check()
        form.locator("input[name=temporary_password]").fill(TESTER_PW)
        form.locator("details.reason-confirm-inline > summary").click()
        modal = page.locator(".reason-modal-backdrop")
        expect(modal).to_be_visible()
        modal.locator("input[name=reason]").fill(
            "documented ui account provisioning")
        modal.locator("button[type=submit]", has_text="Create").click()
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
