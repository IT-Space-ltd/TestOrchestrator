"""Minimal Arktos Drumlin extension used by the PLG regression tests.

Install from the repository root on the server with::

    .venv/bin/python -m pip install examples/extensions/tm_example_extension

The package deliberately has no runtime dependencies and reads TM data only
through the service object supplied by the product.
"""

EXTENSION = {
    "key": "example",
    "name": "Example case inventory extension",
    "api_version": 1,
    "compatible_versions": ">=2.9.0,<3.0",
    "capabilities": ["report", "panel"],
    "settings": [
        {"key": "heading", "type": "string", "label": "Panel heading",
         "default": "Example extension",
         "description": "Read-only text shown by the example case panel."},
    ],
}


def case_inventory_report(service, project_id, plan_id, args):
    """Report contract: return headers, rows and an optional summary."""
    cases = service.list_cases(project_id)
    rows = [[row["identifier"], row["title"], row["status"]]
            for row in cases]
    return {
        "headers": ["Identifier", "Title", "Status"],
        "rows": rows,
        "summary": f"{len(rows)} cases visible to the calling user.",
    }


def case_panel(service, context):
    """Panel contract: choose a package template and JSON-like context."""
    case = service.get_case(context.get("project_id"),
                            context.get("case_id"))
    return {
        "template": "case_panel.html",
        "context": {
            "case": case,
            "heading": service.get_setting("heading", "Example extension"),
        },
        "styles": ["example.css"],
    }


def register(context):
    context.add_report_kind("inventory", "Example case inventory",
                            case_inventory_report)
    context.add_panel("case", "Example case information", case_panel)
