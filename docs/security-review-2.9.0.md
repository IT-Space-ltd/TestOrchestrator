# Application security review — 2.9.0

**Scope:** `feature/2.9.0` working tree, covering the automation and test
management applications: browser and REST routes, file/archive handling,
git evidence handling, Buildbot artifact transfer, rich-text rendering,
authentication/SSO, authorization, secret handling, security headers,
outbound integrations, expensive endpoints, and the pinned Python
dependency set. Method: targeted manual review plus focused regression
tests and `pip-audit`. This is a point-in-time code review, not a proof of
absence or a substitute for penetration testing.

## Fixed findings

| Severity | Evidence | Disposition |
|---|---|---|
| **High** — git checkout path traversal | `git_backend._export_tree` decoded Dulwich tree entry names and joined them directly to the extraction directory. A hostile repository could contain `../` or platform-separator names and write outside the evidence checkout. | **Fixed.** Tree entry names now reject empty, dot, parent, slash, backslash, NUL, and non-UTF-8 values before filesystem use. Regression coverage verifies both rejection and ordinary nested-tree extraction. |
| **Medium** — LDAP login not throttled | The direct-bind LDAP form performed a directory bind on every unauthenticated POST, unlike local login. Remote password guessing was not subject to the account lockout/rate-limit control. | **Fixed.** LDAP login shares the sliding login limiter before any directory bind, resets it after success, audits throttled/failed attempts, and canonicalises the limiter identity with `casefold()` so case variation cannot bypass it. Regression coverage verifies that repeated mixed-case failures stop reaching the directory after the configured threshold. |
| **Medium** — one-time credentials passed through client-side flash storage | API tokens, Buildbot worker passwords, and CI ingestion bearer tokens were placed in Flask `flash()` messages during redirects. Flask's default session is signed but client-side, so the plaintext credential was temporarily stored in the browser cookie rather than existing only in the POST response. | **Fixed.** New credentials are rendered once in the POST response through `system/one_time_secret.html` and are never stored in flash/session state. Regression coverage checks both visibility and absence from the session for API-token and CI-ingestion flows; existing CI integration tests cover creation and rotation. |
| **Medium** — Buildbot artifact symlink escape | `_materialize_buildbot_artifacts` used `Path.is_file()` and copied entries without checking their resolved target. In a legacy, malformed, or locally manipulated artifact tree, a symlink could make the master copy a host file outside the per-execution artifact root into downloadable reports. | **Fixed.** Every materialized file is resolved and must remain beneath the resolved artifact root; escaping entries fail the materialization loudly instead of being copied. Regression coverage verifies refusal and non-copying of an escaping symlink. |
| **Medium** — spreadsheet formula injection in case CSV export | The test-case exchange CSV wrote user-controlled titles, suites, text and related cells verbatim. Other user-facing CSV exports already neutralised spreadsheet formulas; opening this export in a spreadsheet application could interpret a leading `=`, `+`, `-`, `@`, tab, or carriage-return cell as a formula. | **Fixed.** Exchange CSV export cells now use the same leading-apostrophe neutralisation convention as the rest of the application. This intentionally trades exact round-trip fidelity for the rare already-formula-like leading value in favour of safe spreadsheet handling. Regression coverage parses the generated CSV and asserts the neutralised cell. |
| **Low** — case-selector DOM output encoding | `static/js/case-selector.js` interpolated repository-controlled case references into `innerHTML` attribute and hidden-input values without escaping. The strict CSP prevented inline script execution, but attribute/markup injection was still a defect in depth. | **Fixed.** All interpolated case references are HTML-escaped before insertion, in addition to the existing escaping of display labels. Regression coverage checks the generated script for the unsafe interpolation pattern. |

## Dependency CVE scan

At the original review scan, `pip-audit` was run in exact-pin mode
(`--no-deps --disable-pip`) against `requirements.txt` (then 56 direct
runtime entries), against the five additional development-requirement
entries in `requirements-dev.txt` (one of which, `packaging`, overlaps the
runtime set), and against three further resolved runtime wheels surfaced by
the final closure review: `psycopg-binary` (indirectly constrained by the
`psycopg[binary]` extra) plus the Cheroot transitives `jaraco-functools`
and `more-itertools` (then not explicit pins; the follow-up below closes
that gap). The dev file's `-r requirements.txt` include is covered by the
runtime scan. Machine-readable point-in-time results are retained in
[`security-review-2.9.0-pip-audit-runtime.json`](security-review-2.9.0-pip-audit-runtime.json),
[`security-review-2.9.0-pip-audit-runtime-transitives.json`](security-review-2.9.0-pip-audit-runtime-transitives.json),
and
[`security-review-2.9.0-pip-audit-dev.json`](security-review-2.9.0-pip-audit-dev.json).
Finalize repeated the runtime-requirements scan byte-identically before
committing that artifact; the development-entry and resolved-transitive scans
are finalize evidence additions and required no product-code change.

- **Pillow 13.0.0 — GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940:** an
  `ImageMath` integer division/modulo integer overflow can crash an
  application that evaluates those operations on attacker-controlled mode-I
  image data. The scan lists no fixed version. This application uses Pillow
  for image/chart rendering (`Image`, `ImageDraw`, `ImageFont`) and does
  not import or evaluate `PIL.ImageMath`, so the vulnerable operation is not
  reachable through the reviewed application paths. Accepted for this row
  on that basis and explicitly handed to the dependency-update row: upgrade
  Pillow as soon as a fixed, compatible release is available and old enough
  under the supply-chain age rule. The dependency-maintenance follow-up
  below records the upstream re-check outcome.
- No other scanned runtime, resolved runtime-transitive, or development requirement carried a known vulnerability.


### Dependency-maintenance follow-up (2026-12-23)

The dependency-maintenance row re-checked upstream and applied the safe exact-pin
updates recorded in [`dependency-update-2.9.0.md`](dependency-update-2.9.0.md).
In particular, urllib3 is now 2.8.1, closing the newly published upstream
proxy-redirect/framing/decompression advisory set; the Cheroot runtime
transitives `jaraco.functools` and `more-itertools` plus `psycopg-binary` are
explicit exact pins; and the resolved runtime closure is fully represented in
the offline wheelhouse. The post-update exact-pin runtime scan covers 58
dependencies and still reports only the unfixed-upstream Pillow advisory
above; the development-entry scan reports no known finding. Those scan outputs
are retained as
[`dependency-update-2.9.0-pip-audit-runtime.json`](dependency-update-2.9.0-pip-audit-runtime.json)
and
[`dependency-update-2.9.0-pip-audit-dev.json`](dependency-update-2.9.0-pip-audit-dev.json).

## Areas reviewed with no confirmed vulnerability

- **SQL injection:** raw SQL use is limited to static `db.text()` strings
  with bound parameters; no user-controlled table/column interpolation was
  found. Ordinary queries use SQLAlchemy expressions.
- **Command execution:** subprocess use is list-argv based; no `shell=True`
  or `os.system` command concatenation was found in the reviewed runtime
  paths. Generated worker/runner scripts validate operator-controlled
  identity and label components.
- **Template selection:** templates are selected from application constants
  or validated extension contribution metadata; no user-controlled template
  path/name rendering primitive was confirmed.
- **Uploads, archives, and file serving:** attachment and import paths have
  type/size/count constraints; zip/XML exchange parsing is bounded;
  updater/restore extraction applies archive-member rewriting and Python's
  tar data filter; report and evidence serving uses containment rather than
  caller-controlled absolute paths.
- **Rich text and HTML output:** portable Markdown is canonicalised at
  storage and rendered centrally; raw HTML is inert, links are scheme
  filtered, and inline images are limited to same-object stored image
  attachments. Reviewed Jinja `|safe` uses are either JSON-in-hidden-input
  conventions, already escaped content, or sandboxed extension-panel HTML
  generated under autoescaping with active-content rejection.
- **CSRF:** browser state-changing routes are covered by the global
  Flask-WTF protection. Exemptions are limited to bearer-token API/ingestion
  blueprints and the SAML ACS endpoint; SAML login-CSRF resistance is
  structural through SP-initiated `InResponseTo` correlation rather than a
  form token.
- **Authentication and session controls:** cookies are HttpOnly, SameSite
  Lax, and Secure by default; session-version checks invalidate stale
  sessions after credential/permission-relevant changes; local login and
  signing re-authentication are rate/time bounded; SSO users are provisioned
  with unusable random local passwords; SAML/OIDC/LDAP identity conflict
  handling refuses duplicate or rebound identities.
- **Authorization and workspace isolation:** reviewed project, report,
  audit, integrity, signature, copy, alarm, and settings routes apply the
  fixed permission matrix, plan/project visibility, non-member 404 behavior,
  and per-project object lineage checks. Copy wizards separately enforce
  source readability and target create rights; copy-report access remains
  creator-or-history-permission based as designed.
- **Secret handling:** reusable secrets use the encrypted store with a
  restrictive key file; exposed-secret reads are refused where marked
  non-exposable; API/ingestion bearer tokens are stored as hashes; audit,
  operational-log, export, and error paths use layered key/value and bearer
  redaction. Reviewed outbound integration exceptions deliberately omit
  credential material.
- **Security headers:** the global CSP preserves `script-src 'self'`
  without inline-script allowances, with nosniff and frame denial; selected
  downloadable/HTML artifact responses use stricter sandboxing or explicit
  CSP overrides where required.
- **Outbound integrations:** issue-tracker and repository-link requests use
  bounded timeouts, no redirects, URL scheme/credential rejection, optional
  TLS verification configuration, and explicit private/loopback/link-local
  target refusal. Credentials are supplied through secret references rather
  than embedded URLs.
- **Expensive endpoints:** audit search, exports, verification triggers,
  report generation, background jobs, copy jobs, and result processing use
  bounded windows, row/object caps, batching, streaming, single-runner
  controls, or worker isolation. No unbounded authenticated endpoint was
  confirmed in the reviewed paths.

## Residual risks and precise follow-ups

1. **Outbound DNS rebinding/resolution race — low/medium, accepted
   architectural limitation.** The tracker/repository SSRF guard resolves
   and validates the target immediately before `requests` performs its own
   resolution. A hostile authoritative DNS server could theoretically return
   different answers between those lookups. Redirects are disabled and
   private targets are refused, but complete prevention requires pinning the
   validated address through a custom resolver/connection layer while
   preserving correct TLS SNI/hostname validation. That is not a small safe
   in-row change; it should be designed separately if these integrations
   must protect against DNS operators outside the configured trust boundary.
2. **LDAP operational error detail — low, accepted for operability.** Some
   non-credential LDAP failures can expose directory connectivity detail in
   the unauthenticated login response. They do not include passwords or
   service credentials, and unknown/ambiguous user outcomes are already
   collapsed. A future hardening pass can introduce a deliberate LDAP error
   taxonomy so end users receive generic availability/credential messages
   while administrators retain actionable audited detail; doing that without
   a taxonomy risks masking real outage causes as bad passwords.
3. **Pillow vulnerability dependency update — low in this application but
   unresolved upstream.** The dependency-maintenance pass re-checked upstream:
   Pillow 13.0.0 remains the newest release and the advisory still lists no
   fixed version, so no eligible upgrade exists. The vulnerable ImageMath
   operation remains unreachable through the reviewed application paths.
4. **CSV exchange escaping trade-off — accepted.** Formula-leading exchange
   values now gain a protective apostrophe when exported. This is deliberate
   and consistent with the application's other spreadsheet exports, but it
   means such rare values do not byte-for-byte round-trip through CSV. The
   alternative is re-exposing spreadsheet users to formula execution, so the
   security behavior is retained.

## Focused implementation feedback run in this phase

- `tests/test_tm_security_review.py`: **8 passed**
- `tests/test_tm_import.py`: **6 passed**
- `tests/test_project_ci_integrations.py`: **26 passed** (one stale deletion
  test was corrected to provide the now-mandatory audit reason)

Those were implementation-phase feedback results. Independent external
verification then reran the release gates.

## Final external verification

Final memory-capped external verification **passed at
2026-12-23T02:29:41+01:00**:

- Python compilation of the eight changed Python files passed.
- Parsing of all Jinja templates passed.
- The fresh-SQLite Alembic migration chain passed; this row added no schema
  migration.
- The TM/module/workspace regression core passed **1039 tests in 1168.87 s**
  with 158 warnings limited to the pre-existing deprecation and pytest
  collection categories.
- SonarLint scanned 503 Python files with zero file errors and no
  Major-or-higher findings. The scan-wide gate reported four gate-passing
  Minor/Low `python:S7504` diagnostics already introduced and explained in the
  resource-lifecycle row as deliberate mutation-safe dictionary snapshots.

The first external static-analysis pass correctly rejected cognitive
complexity in the LDAP-login repair and one composite test assertion; those
were refactored before the passing run recorded above.
