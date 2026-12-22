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

# Owner-approved long-form naming story used on the administrator-only
# Settings About page. Keep the exact prose centralized here as well: the
# display names and their explanation have one maintenance point.
PRODUCT_STORY_PARAGRAPHS = (
    f"{PRODUCT_DISPLAY_NAME} is the name of our complete test suite. It "
    "combines two words, and each one tells part of the story.",
    'Arktos is the ancient Greek word for "bear". It also came to mean '
    '"north", because the constellation of the Great Bear (Ursa Major) '
    "points toward the North Star. That is why our logo shows a polar bear, "
    "a globe and the North Star's light.",
    "Cryosphere (pronounced KRY-oh-sfeer) is the Earth science term for all "
    "the frozen parts of our planet: glaciers, ice sheets, sea ice, snow and "
    'permafrost. It comes from the Greek kryos, meaning "icy cold", and '
    'sphaira, meaning "sphere".',
    'Put together, the name means roughly "the bear\'s frozen world". '
    f"{PRODUCT_DISPLAY_NAME} is the one place where both of our products "
    "live. You can switch between them in Settings, and each one works on "
    "its own or together with the other.",
)
MODULE_STORY_INTRO = (
    "The product names come from the same frozen landscape, and each one "
    "describes what the product does."
)
TM_MODULE_STORY = (
    f"{TM_DISPLAY_NAME} (DRUM-lin) is our test management product. A "
    "drumlin is a smooth hill that a moving glacier leaves behind. In the "
    f"same way, {TM_DISPLAY_NAME} holds the lasting record of your testing: "
    "specifications, plans and results."
)
TO_MODULE_STORY = (
    f'{TO_DISPLAY_NAME} (pronounced like "fern") is our test orchestration '
    "product, also known as TestOrchestrator. Firn is the granular snow "
    "that gradually packs down into glacier ice. In the same way, "
    f"{TO_DISPLAY_NAME} takes your work in motion, such as test runs and "
    "executions, and turns it into solid, reliable results."
)
MODULE_STORY_CONCLUSION = (
    "Both drumlins and firn are part of the cryosphere, so the product "
    "names fit naturally inside the suite name. Firn becomes ice, the ice "
    "moves, and the drumlin is what it leaves behind."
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


def naming_story():
    """Structured owner-approved long-form product naming story."""
    return {
        "product_paragraphs": PRODUCT_STORY_PARAGRAPHS,
        "modules_intro": MODULE_STORY_INTRO,
        "tm_paragraph": TM_MODULE_STORY,
        "to_paragraph": TO_MODULE_STORY,
        "modules_conclusion": MODULE_STORY_CONCLUSION,
    }
