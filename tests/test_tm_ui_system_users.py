"""System → Users page layout regression tests (T96)."""

import html as html_lib
import re
from pathlib import Path

from testorchestrator.extensions import db
from testorchestrator.models import User
from tests.conftest import login

ADMIN = "admin"
TESTER = "tester"
USERS_URL = "/system/users"
ROOT = Path(__file__).resolve().parents[1]
STYLESHEET = ROOT / "testorchestrator" / "static" / "css" / "app.css"
USERS_TEMPLATE = ROOT / "testorchestrator" / "templates" / "system" / "users.html"
EXPECTED_WIDTHS = (25, 10, 13, 18, 19, 15)


def _users_page(client):
    login(client, ADMIN)
    response = client.get(USERS_URL)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _text(fragment):
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(
        r"<[^>]+>", " ", fragment))).strip()


def _table(html):
    match = re.search(
        r'<table class="data-table users-table">(?P<body>.*?)</table>',
        html, re.DOTALL)
    assert match, "redesigned users table missing"
    return match.group("body")


def _headers(table):
    head = re.search(r"<thead>\s*<tr>(?P<body>.*?)</tr>", table,
                     re.DOTALL)
    assert head, "users header row missing"
    return [_text(cell) for cell in re.findall(
        r"<th[^>]*>(.*?)</th>", head.group("body"), re.DOTALL)]


def _rows(html):
    return re.findall(r'<tr class="users-row">(?P<body>.*?)</tr>',
                      html, re.DOTALL)


def _row_for(html, username):
    matches = [row for row in _rows(html)
               if re.search(rf"<strong>{re.escape(username)}</strong>", row)]
    assert len(matches) == 1, f"users row for {username} missing"
    return matches[0]


def _cell(row, class_name):
    match = re.search(
        rf'<td class="[^"]*{re.escape(class_name)}[^"]*">(?P<body>.*?)</td>',
        row, re.DOTALL)
    assert match, f"cell .{class_name} missing"
    return match.group("body")


def test_users_page_uses_full_width_header_toolbar_and_fixed_table(client):
    html = _users_page(client)

    assert 'class="content content-wide"' in html
    assert '<div class="users-page">' in html
    assert 'class="page-head users-header"' in html
    toolbar_position = html.index('class="card users-toolbar-card"')
    list_position = html.index('class="card users-list-card"')
    assert toolbar_position < list_position

    toolbar = re.search(
        r'<section class="card users-toolbar-card"[^>]*>(?P<body>.*?)</section>',
        html, re.DOTALL)
    assert toolbar, "consolidated users toolbar missing"
    toolbar_html = toolbar.group("body")
    assert 'class="users-toolbar-actions"' in toolbar_html
    assert re.search(r'<a class="button secondary"[^>]*>'
                     r'Add from connected directory</a>', toolbar_html)
    assert 'class="users-directory-note muted"' in toolbar_html
    assert '<details class="users-create-details">' in toolbar_html
    assert "Create user" in toolbar_html
    assert 'class="add-block card"' not in html
    assert html.rindex("Create user") < list_position

    assert 'class="users-table-wrap"' in html
    assert _headers(_table(html)) == [
        "User", "Role", "Status", "Time zone", "Project access", "Actions"]


def test_users_rows_have_structured_cells_and_one_compact_action_group(
        client, app):
    with app.app_context():
        admin = User.query.filter_by(username=ADMIN).one()
        admin.display_name = "Site Administrator"
        db.session.commit()
    html = _users_page(client)
    rows = _rows(html)
    assert len(rows) >= 4

    for row in rows:
        assert row.count("<td") == 6
        for class_name in (
                "users-identity-cell", "users-role-cell", "users-status-cell",
                "users-timezone-cell", "users-access-cell", "users-actions-cell"):
            assert class_name in row

    admin_row = _row_for(html, ADMIN)
    identity = _cell(admin_row, "users-identity-cell")
    assert 'class="users-identity"' in identity
    assert "<strong>admin</strong>" in identity
    assert "Site Administrator" in identity
    assert "<br" not in identity

    access = _cell(admin_row, "users-access-cell")
    assert 'class="users-access-summary"' in access
    assert "All projects" in access
    assert re.search(r'<a class="button secondary sm"[^>]*aria-label="Edit project access for admin"[^>]*>Edit</a>',
                     access)

    actions = _cell(admin_row, "users-actions-cell")
    assert 'class="users-row-actions"' in actions
    assert 'class="users-action-menu"' in actions
    assert 'class="users-action-menu-panel"' in actions
    control_positions = [
        actions.index(">Reset</label>"),
        actions.index(">Manage</summary>"),
        actions.index(">Deactivate</summary>"),
        actions.index(">Delete</summary>"),
        actions.index(">Pseudonymise</summary>"),
    ]
    assert control_positions == sorted(control_positions)
    direct_controls = actions[:actions.index('<details class="users-action-menu">')]
    assert "Deactivate" not in direct_controls
    assert "Pseudonymise" not in direct_controls
    menu_panel = actions[actions.index('class="users-action-menu-panel"'):]
    for expected in ("Deactivate", "Delete", "Pseudonymise"):
        assert expected in menu_panel
    assert actions.count('class="reason-confirm-inline" data-reason-confirm') == 3
    assert "Reason (min" not in actions
    assert "Erasure reason" not in actions
    assert 'placeholder="Reason' not in actions


def test_create_user_form_is_part_of_the_toolbar_not_a_footer_strip(client):
    html = _users_page(client)
    toolbar = re.search(
        r'<section class="card users-toolbar-card"[^>]*>(?P<body>.*?)</section>',
        html, re.DOTALL)
    assert toolbar, "consolidated users toolbar missing"
    body = toolbar.group("body")

    create = re.search(
        r'<details class="users-create-details">(?P<body>.*?)</details>',
        body, re.DOTALL)
    assert create, "create-user disclosure missing from toolbar"
    form = create.group("body")
    for expected in (
            'name="username"', 'name="display_name"', 'name="temporary_password"',
            "<legend>Role</legend>", "<legend>Project access</legend>",
            'name="timezone"'):
        assert expected in form
    assert "At least 12 characters" in form
    assert 'data-cancel-details' in form


def test_reason_requiring_user_actions_use_the_shared_confirmation_contract():
    template = USERS_TEMPLATE.read_text(encoding="utf-8")
    assert template.count("reason_ui.reason_confirm") == 3
    assert template.index('reason_confirm("Deactivate"') < \
        template.index('reason_confirm("Delete"') < \
        template.index('reason_confirm("Pseudonymise"')
    assert "Reason (min" not in template
    assert "Erasure reason" not in template


def test_users_table_styles_are_fixed_width_design_system_rules():
    css = STYLESHEET.read_text(encoding="utf-8")
    for selector in (
            ".users-page", ".users-header", ".users-toolbar-card",
            ".users-toolbar-actions", ".users-directory-note",
            ".users-create-details", ".users-create-form", ".users-table-wrap",
            ".users-table", ".users-identity", ".users-row-actions",
            ".users-action-menu", ".users-action-menu-panel",
            ".users-access-summary"):
        assert selector in css

    table_rules = re.search(r"\.users-table\s*\{(?P<body>[^}]+)\}", css)
    assert table_rules, "users table rule missing"
    assert "table-layout: fixed" in table_rules.group("body")
    assert "width: 100%" in table_rules.group("body")
    assert "min-width: 68rem" in table_rules.group("body")
    for index, width in enumerate(EXPECTED_WIDTHS, start=1):
        column_rules = re.search(
            rf"\.users-table th:nth-child\({index}\),\s*"
            rf"\.users-table td:nth-child\({index}\)\s*\{{(?P<body>[^}}]+)\}}",
            css)
        assert column_rules, f"users column {index} width rule missing"
        assert f"width: {width}%" in column_rules.group("body")
    menu_rules = re.search(
        r"\.users-action-menu-panel\s*\{(?P<body>[^}]+)\}", css)
    assert menu_rules, "users action-menu panel rule missing"
    assert "flex-direction: column" in menu_rules.group("body")
    assert ".users-actions-head" in css
    assert "text-align: right" in css


def test_users_page_remains_admin_only(client):
    login(client, TESTER)
    response = client.get(USERS_URL)
    assert response.status_code in (302, 403)
    assert b"users-table" not in response.data
