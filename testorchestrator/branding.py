"""User-facing product branding names and naming explanations.

These constants are presentation-only. Licence payload identity is deliberately
kept separate in licensing.py so display rebrands cannot invalidate issued
licences.
"""

PRODUCT_DISPLAY_NAME = "Arktos Cryosphere"
TM_DISPLAY_NAME = "Arktos Drumlin"
TO_DISPLAY_NAME = "Arktos Firn"

# Concise naming facts used by the all-role About page/dialog. The module
# purpose sentences are also the module registry descriptions, so the About
# explanation and System → Modules cannot disagree about what a module does.
PRODUCT_SUMMARY = (
    "The complete self-hosted suite for manual, hybrid and automated testing."
)
PRODUCT_NAME_MEANING = (
    'Arktos is the ancient Greek word for "bear" and can also mean "north"; '
    "the cryosphere is the frozen part of the Earth."
)
TM_MODULE_PURPOSE = (
    "Manual and hybrid test management: specification trees, test plans, "
    "builds, manual execution, requirements and coverage."
)
TO_MODULE_PURPOSE = (
    "Automated test orchestration: discovery from Git, runtimes and targets, "
    "executions, evidence and automation reports."
)
TM_NAME_MEANING = (
    "A drumlin is a smooth hill left behind by a moving glacier — a fitting "
    "name for the module that keeps the lasting record of testing."
)
TO_NAME_MEANING = (
    "Firn is snow gradually compacting into glacier ice — a fitting name "
    "for the module that turns test work in motion into solid results."
)


def naming_facts():
    """Structured concise naming facts for the shared About content."""
    return {
        "product": {
            "name": PRODUCT_DISPLAY_NAME,
            "summary": PRODUCT_SUMMARY,
            "meaning": PRODUCT_NAME_MEANING,
        },
        "modules": (
            {
                "key": "tm",
                "name": TM_DISPLAY_NAME,
                "purpose": TM_MODULE_PURPOSE,
                "meaning": TM_NAME_MEANING,
            },
            {
                "key": "to",
                "name": TO_DISPLAY_NAME,
                "purpose": TO_MODULE_PURPOSE,
                "meaning": TO_NAME_MEANING,
            },
        ),
    }
