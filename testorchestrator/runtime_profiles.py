
PYTHON_EXECUTABLE_OR_VIRTUALENV = 'Python executable or virtualenv'
APPROVED_ENVIRONMENT_OVERRIDES = 'Approved environment overrides'
NODE_JS_EXECUTABLE_OPTIONAL = 'Node.js executable (optional)'
OPTIONAL_KEY_VALUE_LINES = 'Optional KEY=VALUE lines.'
"""Runtime-profile registry for the guided Add Runtime wizard (M16).

Maps each supported framework to the toolchain fields the
wizard shows, contextual examples, and engine choices. KRE is
included as the "katalon" profile — it maps onto the existing KRE
RuntimeConnection fields (credential_ref delivery, legacy
credential_file, concurrency), not config_json.

A runtime profile = an approved toolchain + execution settings bound
to one execution target (Runner). It holds reusable settings only;
repository-specific settings stay on the framework project.
"""

# Field kinds rendered by the wizard:
#   path   — absolute path on the TARGET host
#   text   — free text
#   select — fixed choices
#   secret — a 'runtime'-kind secrets-store reference (never a value)
#   kv     — approved environment overrides (KEY=VALUE lines)

RUNTIME_PROFILES = {
    "katalon": {
        "label": "KRE — Katalon Runtime Engine",
        "desc": "Katalon Runtime Engine (katalonc) — runs Katalon "
                "Studio test suites and collections on the selected "
                "target. KRE itself must be installed and licensed "
                "on that host; the wizard never installs it.",
        "fields": [
            ("exec_path", "path", "KRE executable (katalonc)",
             "Required. Absolute path on the target. Linux example: "
             "/usr/local/bin/katalonc — Windows example: "
             "C:\\Katalon\\Katalon_Studio_Engine\\katalonc.exe"),
            ("credential_ref", "secret", "Credential reference",
             "Recommended when KRE authenticates with an API key. "
             "Name of a 'runtime'-kind secret (System → Secrets) — "
             "delivered to the target per execution and removed "
             "afterwards; the value is never shown. Example: "
             "kre-api-key"),
            ("credential_file", "text",
             "Credential file on target (legacy)",
             "Optional legacy mode: absolute path to an "
             "operator-placed 0600 key file on the target — prefer a "
             "credential reference, which needs no manual file "
             "placement. Linux example: "
             "/opt/to/cred/kre-api-key.txt — Windows example: "
             "C:\\to\\cred\\kre-api-key.txt"),
            ("license_org_id", "text", "Katalon organization ID",
             "Optional numeric orgID for organization-assigned "
             "online licenses. Emitted as -orgID; not a secret."),
            ("concurrency", "text", "Max parallel sessions",
             "Required. Integer ≥ 1, capped by the worker's free "
             "slots. Example: 1 — a KRE licence typically allows "
             "one session per key."),
        ],
    },
    "pytest": {
        "label": "pytest",
        "desc": "Python test framework — runs inside a project "
                "checkout on the target via the configured "
                "interpreter.",
        "fields": [
            ("python_env", "path", PYTHON_EXECUTABLE_OR_VIRTUALENV,
             "Example: /opt/test-env/bin/python — required packages "
             "must already be installed in this environment."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             "Optional KEY=VALUE lines applied to collection and "
             "execution."),
        ],
    },
    "pytest-bdd": {
        "label": "pytest-bdd",
        "desc": "BDD via pytest — collection and execution run "
                "through pytest in the configured environment.",
        "fields": [
            ("python_env", "path", PYTHON_EXECUTABLE_OR_VIRTUALENV,
             "Example: /opt/test-env/bin/python — pytest and "
             "pytest-bdd must be installed there."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "behave": {
        "label": "Behave",
        "desc": "BDD framework — feature files resolved by the "
                "project; the interpreter carries behave + step "
                "dependencies.",
        "fields": [
            ("python_env", "path", PYTHON_EXECUTABLE_OR_VIRTUALENV,
             "Example: /opt/test-env/bin/python — behave must be "
             "installed there."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "robot": {
        "label": "Robot Framework",
        "desc": "Keyword-driven framework — runs via the configured "
                "Python interpreter (-m robot).",
        "fields": [
            ("python_env", "path", PYTHON_EXECUTABLE_OR_VIRTUALENV,
             "Example: /opt/robot-venv/bin/python — robotframework "
             "must be installed there."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "jest": {
        "label": "Jest",
        "desc": "Node.js test runner — resolved project-locally; "
                "dependencies must already be installed in the "
                "checkout.",
        "fields": [
            ("node_bin", "path", NODE_JS_EXECUTABLE_OPTIONAL,
             "Example: /usr/bin/node — used to resolve the "
             "project-local jest binary; leave empty to use PATH."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "playwright": {
        "label": "Playwright Test — JavaScript/TypeScript",
        "desc": "Node.js Playwright Test — resolved project-locally; "
                "matching browsers must be installed on the target.",
        "fields": [
            ("node_bin", "path", NODE_JS_EXECUTABLE_OPTIONAL,
             "Example: /usr/bin/node — leave empty to use PATH."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "playwright-pytest": {
        "label": "Playwright — Python/pytest",
        "desc": "Playwright through the pytest plugin — runs in the "
                "configured Python environment with "
                "pytest-playwright installed; browsers on target.",
        "fields": [
            ("python_env", "path", PYTHON_EXECUTABLE_OR_VIRTUALENV,
             "Choose the environment containing the approved pytest "
             "and Playwright integration."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "cypress": {
        "label": "Cypress",
        "desc": "Node.js Cypress — package + binary resolved from "
                "the project; browser availability checked on the "
                "target.",
        "fields": [
            ("node_bin", "path", NODE_JS_EXECUTABLE_OPTIONAL,
             "Example: /usr/bin/node — leave empty to use PATH."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "gtest": {
        "label": "GoogleTest",
        "desc": "C/C++ test binaries — prebuilt executable or an "
                "approved build-and-run mode configured per "
                "project.",
        "fields": [
            ("exec_path", "path", "Prebuilt test executable (optional)",
             "Example: build/tests/unit_tests — repository-relative "
             "path on the target; blank = project supplies it."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             "Optional KEY=VALUE lines. GTEST_* settings that affect "
             "execution are scrubbed unless explicitly approved."),
        ],
    },
    "postman": {
        "label": "Postman",
        "desc": "Postman collections — the engine choice determines "
                "supported formats: Newman runs v2.1 JSON "
                "collections only; Postman CLI runs native-git v3 "
                "YAML.",
        "engine_field": (
            "engine", "Engine",
            [("newman", "Newman — v2.1 JSON collections"),
             ("postman-cli", "Postman CLI — v3 native-git YAML "
              "collections")]),
        "fields": [
            ("exec_path", "path", "Engine executable (optional)",
             "Absolute path on the target, e.g. "
             "/usr/local/bin/newman — blank resolves via "
             "npx --no-install (never downloads)."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
    "bruno": {
        "label": "Bruno",
        "desc": "Bruno collections — the bru CLI runs from the "
                "collection root; safe sandbox is the default.",
        "fields": [
            ("exec_path", "path", "bru CLI executable (optional)",
             "Example: /usr/local/bin/bru — blank resolves via "
             "PATH/npx --no-install."),
            ("sandbox", "select", "Sandbox policy",
             "safe is the default. developer_mode is configuration, "
             "not authorization — recorded and shown on every run."),
            ("env", "kv", APPROVED_ENVIRONMENT_OVERRIDES,
             OPTIONAL_KEY_VALUE_LINES),
        ],
    },
}

# runtime_kind on RuntimeConnection rows comes from
# dispatch.FRAMEWORK_RUNTIME (framework → shared runtime kind) —
# several frameworks share one toolchain kind (pytest-bdd and
# playwright-pytest both run on a "pytest" profile).

# Structured readiness states (M16 §5).
READINESS_STATES = (
    "not-checked", "checking", "ready-discovery",
    "ready-execution", "project-validation-required",
    "missing-dependency", "unsupported-version",
    "target-unavailable", "evidence-stale",
)


# What each state means + the action that advances it — rendered on
# the infrastructure list so a pending check is never unexplained.
READINESS_HELP = {
    "not-checked": ("No probe evidence.", "Run Check runner readiness."),
    "checking": ("A readiness probe is running on the target.",
                 "Wait for it to finish."),
    "ready-discovery": ("Toolchain verified — repository discovery "
                        "may run. Execution also needs per-project "
                        "validation.", "Validate for project."),
    "project-validation-required": ("Toolchain verified but project "
                                    "validation is missing or "
                                    "failed.", "Validate for project."),
    "ready-execution": ("Toolchain + project checks passed — "
                        "eligible to dispatch executions.", ""),
    "missing-dependency": ("Probe found absent tooling.", "Install "
                           "the dependency on the target, re-check."),
    "unsupported-version": ("Tool version is not supported.",
                            "Install a supported version, re-check."),
    "target-unavailable": ("The target could not run the probe.",
                           "Fix target connectivity, re-check."),
    "evidence-stale": ("Probe-relevant config changed since the last "
                       "check.", "Re-run Check runner readiness."),
}


def profile(framework: str) -> dict:
    return RUNTIME_PROFILES.get(framework)


def sandbox_choices():
    return [("safe", "safe (default — scripts cannot run)"),
            ("developer_mode", "developer_mode (explicit opt-in — "
             "recorded, never automatic)")]
