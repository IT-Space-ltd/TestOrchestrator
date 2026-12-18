# Arktos Drumlin extension service interface (Delta 2 PLG)

Extensions are ordinary server-installed Python packages. Administrators
install them with the same package tooling used for the product; the web UI
never uploads, downloads or installs code. A package advertises itself with
an entry point in the `arktos_cryosphere.extensions` group. The entry point
name is the extension key and must use lowercase letters, digits and
underscores.

The loaded module exposes:

- `EXTENSION` (dict or zero-argument callable returning one) with `key`,
  `name`, `api_version: 1`, `compatible_versions` as a PEP 440 specifier,
  `capabilities`, optional `settings`, and optional `template_folder` /
  `static_folder` names;
- `register(context)`, called only after compatibility and enablement
  checks pass.

Supported capabilities are `report`, `issue_tracker`,
`requirement_source`, `import_format`, `export_format`, `panel` and
`observer`. Registration methods fail unless the capability is declared.
Identifiers are namespaced by the product (`ext_<extension>_<local>`), so
extensions cannot replace core report kinds, tracker types or formats.

## Registrations

- `add_report_kind(kind, label, handler)` — handler signature
  `(service, project_id, plan_id, args)`, returning
  `{headers: [...], rows: [[...]], summary: "..."}`. Enabled kinds use the
  normal browser/API report surface and generated-document export pipeline.
- `add_tracker_adapter(type, label, adapter_class)` — the class must
  subclass `BaseIssueTrackerAdapter` and is invoked through the same
  adapter contract as native trackers. Construction and method invocation
  are fault-isolated. When the contributing package is later disabled,
  incompatible or uninstalled, persisted connections of that type remain
  visible but advertise no capabilities and remote operations fail through
  the normal tracker error paths rather than breaking core pages.
- `add_requirement_source_adapter(type, label, adapter)` — adapter methods
  `fetch_items(service, connection, binding)` and
  `test_connection(service, connection)`. Connection/binding values are
  plain dictionaries; returned items use identifier/title/description/
  status/priority/type/url/closed keys.
- `add_import_format(name, label, parser, file_extensions=())` — parser
  signature `(service, project_id, content)`, returning `(rows, errors)` or
  `{rows, errors}` in the same normalized shape as CSV import rows.
- `add_export_format(name, label, exporter, file_extension=".txt",
  content_type="text/plain; charset=utf-8")` — exporter signature
  `(service, project_id, rows)`, returning bytes/text or
  `{content, filename?, content_type?}`.
- `add_panel(slot, title, renderer)` — slots are `case`, `requirement`,
  `plan` and `execution`. Renderer signature `(service, context)` returns
  `{template, context, title?, styles?, scripts?}`. Templates are rendered
  server-side in an autoescaping sandbox rooted at the extension package.
  Scripts/styles must be package files and are served by the product at
  the product origin; inline script/style, event-handler attributes and
  `javascript:` URLs are rejected.
- `add_observer(event, callback)` — events are `after_save` and
  `after_result`. Callbacks receive `(service, event)` and are read-only
  notifications. They run after the core commit and their result is ignored.
  The defined `after_save` object scope is test cases, requirements and
  test plans in their primary browser/REST object create and edit paths;
  import, copy and bulk batch engines do not synthesize additional per-object
  save notifications. `after_result` is emitted for newly recorded manual,
  bulk, REST, automated-intake and XML-imported result records and for
  browser/REST result corrections.

## Service object

`service` is the only supported data path. It exposes plain dictionaries,
never ORM objects:

- `actor` (plain `{id, username, role}` dictionary or `None`)
- `project(project_id)`
- `get_case(project_id, case_id)` / `list_cases(project_id)`
- `get_requirement(project_id, requirement_id)` /
  `list_requirements(project_id)`
- `get_plan(project_id, plan_id)` / `list_plans(project_id)`
- `list_executions(project_id, plan_id=None)`
- `get_setting(key, default=None)`
- `secret_reference(setting_key)` and `read_secret(setting_key)`
- `read_credential(reference)` for trusted adapter network calls

Project visibility is reapplied for the calling actor on every object
method. There are no write methods. Extension settings are declared in the
manifest as `string`, `text`, `boolean`, `integer` or `secret_ref` values;
they are stored in the product settings store. `secret_ref` stores only the
name of an existing credential-store reference — never a secret value.

In-process Python extensions are administrator-trusted code rather than a
security sandbox. The product boundary is contractual and operational:
every registration and invocation is isolated, exceptions are logged and
shown on Settings → Extensions, and repeated consecutive failures disable
the extension automatically with an audit entry. Core pages continue to
render when an extension fails.

A minimal installable example is provided in
`examples/extensions/tm_example_extension/`. It registers one report kind
and one read-only case panel and is exercised by the extension regression
tests.
