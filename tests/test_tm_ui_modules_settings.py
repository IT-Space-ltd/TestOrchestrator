"""Regression tests for the System → Modules design-system page."""

import pytest

from testorchestrator import modules
from tests.conftest import login


@pytest.fixture(autouse=True)
def _module_cache_reset():
    modules.invalidate_cache()
    yield
    modules.invalidate_cache()


def _modules_html(client):
    login(client, "admin")
    page = client.get("/system/modules")
    assert page.status_code == 200
    return page.get_data(as_text=True)


def test_modules_page_uses_wide_brand_hero_system_header(client):
    html = _modules_html(client)

    assert 'class="content wide"' in html
    assert '<div class="brand-hero">' in html
    assert '<h1>System &rarr; Modules</h1>' in html
    assert '<h1>Modules</h1>' not in html


def test_modules_page_uses_design_system_buttons(client):
    html = _modules_html(client)

    assert 'class="button secondary sm">Switch off…</button>' in html
    assert 'class="button primary sm">Switch on…</button>' in html
    assert 'class="button primary" id="module-confirm-ok"' in html
    assert 'class="button secondary" id="module-confirm-cancel"' in html
    for legacy in ("btn btn-primary", "btn btn-secondary", "btn-sm"):
        assert legacy not in html


def test_modules_table_uses_data_table_vocabulary_and_header_cells(client):
    html = _modules_html(client)

    assert '<table class="data-table">' in html
    assert '<th scope="col">Module</th>' in html
    assert '<th scope="col">Actions</th>' in html
    assert '<th scope="row">' in html
    assert 'class="cell-actions"' in html
    assert 'class="badge success"' in html
    assert 'class="table"' not in html
    assert 'badge-pass' not in html
