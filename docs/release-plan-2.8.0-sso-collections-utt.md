# Release plan — 2.8.0: the four main items

Restructured 2026-11-30 per owner direction. The four main items of 2.8.0
are, in delivery order: **(R) the Test Reporting menu**, **(S) SSO and
auth**, **(U) the unified Test Tab including collections**, and **(I) CI
ingestion** — with CI running in parallel after R and S. Nothing outside
these four is added without owner approval. Precedence before everything:
the 2.7.0 baseline matrix reproduction and the downgrade guard
(evidence-integrity items, not features).

## 0. Branches, freeze, evidence discipline

Feature branches: `feature/sso-oidc`, `feature/sso-saml`, `feature/sso-ldap`,
`feature/collections`, `feature/universal-test-tab` (when started),
`feature/ci-ingestion` (when started). Mainline `feature/2.8.0-backlog`
carries Reporting and shared evidence. Every merge: alembic merge-head
revision + upgrade test on a real-shape 2.7.0 database + full serial
SQLite suite green. Evidence: rehearsal already done (ledgered); full
evidence repeated on the release candidate including tests/e2e-ui on a
fresh install with host_seed.py — every failure with a proven cause.

## 1. Item R — Test Reporting menu (nearest to done)

Implemented on the mainline (see CHANGELOG): five starter report slices
with filters/CSV, saved private filter sets, run rollups for trends,
custom report builder, PDF/DOCX/XLSX export with pinned deps, scheduled
reports with retention pruning and render-browser hardening.

Remaining slices:
- **R1: evidence closure** — verify every report type's browser tests
  exist and pass on the RC head; close any acceptance gaps found.
- **R2: performance evidence** — rollups validated against a
  large-shape seeded database (the 5000-row disclosure honesty check).
- **R3: documentation** — user manual sections verified against the
  shipped UI (screenshots current).

Dependencies: none. Effort: small — the code exists; this is proof work.
**Done definition:** report browser-test files green in the serial
suite; export round-trips (PDF/DOCX/XLSX) verified byte-nonempty with
correct MIME on the installed evidence instance; retention pruning
tested incl. the cap-pause path; no open correctness findings in the
ledger.

## 2. Item S — SSO and auth

Done so far (on branches, tests green): OIDC providers schema + flow core
(11), authlib integration with discovery/PKCE/JWKS (8), break-glass guard
(4), account linking/provisioning with takeover-negatives (5), login
routes (7); SAML validation module with 16 negative tests; ldap3 pinned.

Remaining slices:
- **S1-complete: group/role mapping with mandatory preview; lockout
  integration tests; admin UI for provider management.**
- **S2: Entra ID + Google presets** — configuration, not code.
- **S3: LDAP** — ldap3 pinned, license owner-confirmed; LDAPS/StartTLS
  only, objectGUID/entryUUID linkage, RFC 4515 escaping.
- **S4: SAML integration** — the validation module exists; remaining:
  SP metadata generation, IdP config UI, login flow wiring, the
  SLO/attribute-mapping decisions.
- **S5: hardening + acceptance** — stand-in matrix (Keycloak, OpenLDAP)
  on the VM labelled "stand-in, not live-provider accepted"; the
  tool-based layered security review (below) covering all SSO code.

Dependencies: S3 unblocked (ldap3 confirmed); S4 unblocked (signxml
chosen). Effort: S1-completion + S4 are the large remainder; S2 small;
S3/S5 medium. Cut-if-slips: S2 presets, S5 matrix breadth — never
negative tests.
**Done definition:** per-provider negative-test suites green; mapping
preview mandatory-path browser test; break-glass + lockout integration
tests pass; stand-in login demonstrated end-to-end on the VM for OIDC
and LDAP at minimum; layered security review report ledgered with
residual risk; upgrade test proving local-account coexistence.

## 3. Item U — unified Test Tab including collections

Done so far: collections schema foundation (5) + C1 service layer (10)
on `feature/collections`; UTT owner decisions recorded (U1a–U4a).

Remaining slices:
- **U1 (C1-complete): collection picker/UI wiring; run fan-out via
  unit-run machinery; ordering via parent collector tick.**
- **U2 (C2/C3): parallel mode + capacity warning; collections as
  schedule targets with overlap policy.**
- **U3 (C4): suite generalization — `suites.framework` backfill with
  ISS-025-pattern resolution-identity proof; item_id CHECK constraints.**
- **U4 (C5): plan polymorphism + real parallelism semantics with the
  A3 migration backfill.**
- **U5 (tab): tree view consuming the decisions — suite/collection run
  actions only (U1a), single payload (U4a) with a large-repo measurement
  as an acceptance item, product collections badged alongside .tsc (U2a),
  no ad-hoc multi-select (U3a).**

Dependencies: U5 tree consumes U3's framework-neutral references for
full value; U1 independently useful. Effort: U1 small-medium, U3/U4
medium (migration proofs are the cost), U5 medium. Cut-if-slips: U4
parallelism enforcement — never migration correctness proofs.
**Done definition:** collection CRUD + fan-out browser tests green;
sequential ordering proven by execution timestamps in test; migration
proof tests (backfill identity, CHECK rejection) pass on real-shape db
copies; tab tree browser test incl. keyboard/screen-reader semantics at
the existing admin standard; large-repo payload measurement ledgered.

## 4. Item I — CI ingestion (eight systems, owner-expanded 2026-11-30)

Scope: Jenkins, Azure DevOps, GitHub Actions, GitLab CI, CircleCI,
TeamCity, Bitbucket Pipelines, Harness. Design detail in
`docs/ci-ingestion-design.md` — one CI-neutral push endpoint plus an
official cross-platform ingestion client that auto-detects the CI from
environment variables and fills provenance. **Order: Jenkins first,
then Azure DevOps, then the remaining six.**

Slices:
- **I1: endpoint + client core** — ingest endpoint with `ingest` token
  scope, provenance_json schema, CI identity tuple (system, job, build,
  attempt), JUnit artifact parsing, status-only push, D8 bounds
  (HTTPS-only, archive-bomb limits, member/nesting caps, per-token rate
  limit), 14-day token expiry warning, ingestion log in System health.
  The client: single binary/python zipapp, zero deps, auto-detection.
- **I2: Jenkins** — tested snippet, env-var mapping table, failed-build
  handling (step must still run — post/always semantics), status-only
  push; real pipeline evidence on a VM Jenkins.
- **I3: Azure DevOps** — same deliverables; Runs-API-shaped payloads
  accepted alongside JUnit.
- **I4–I9: GitHub Actions, GitLab CI, CircleCI, TeamCity, Bitbucket,
  Harness** — same deliverables each; real pipelines where the CI can
  run on a VM (Jenkins, GitLab Runner); everything else labelled
  "stand-in, not live accepted".

Dependencies: none outside the repo; reuses api_tokens + the import
dedup/confirm contract. Effort: I1 medium-large (endpoint + client),
I2/I3 medium each (first-of-kind deliverable shape), I4–I9 small each
once the pattern exists — total track is the largest of the four.
Cut-if-slips: I6–I9 (TeamCity/Bitbucket/Harness/CircleCI snippets ship
as documented-but-stand-in) — never the D8 bounds or the Jenkins/ADO
live evidence.
**Done definition:** fixture-based mapping tests per CI green; Jenkins
live-pipeline ingestion demonstrated on the VM with a failing-before-
publication build visible in the ingestion log; D8 bounds tests green
(oversize, bomb, nesting, rate); client auto-detection tested per CI
env-var fixture; snippets copy-paste-verified; security review coverage
of endpoint + client ledgered.

## 5. Tool-based layered security review (owner-defined 2026-11-30)

Not an independent review and never called one. Seven elements, all
required, covering: SAML validation module, OIDC flows, LDAP bind logic,
the ingest endpoint AND the ingestion client:
1. **Threat model** — assets, actors, trust boundaries per feature;
   written before the review passes begin.
2. **Static analysis + pip-audit** — bandit/semgrep over the security
   modules; pip-audit over every new pin with advisories recorded and
   dispositioned.
3. **Standards checklists** — OWASP SAML cheat sheet, OAuth 2.0 BCP,
   LDAP injection (RFC 4515) coverage, each item conforming / n-a /
   deviation-with-rationale.
4. **Attack corpora + fuzzing** — known SAML/OIDC attack-xml corpora
   replayed against the validators; fuzz the ingest endpoint's archive
   and XML parsing.
5. **A fresh-context separate review pass** — a reviewer (human or
   agent) with no prior context on the implementation reviews the
   threat model against the code as-written, not as-intended.
6. **Dynamic stand-in checks** — Keycloak/OpenLDAP stand-ins on the VM:
   token tampering, replay, wrong-audience attempts observed failing.
7. **Report with residual risk** — findings, dispositions, what remains
   exposed and why it is acceptable; ledgered before the RC cut.

Timing: after S4/I1 land, before the RC branch — target 2026-12-19.

## 6. Order and dependencies summary

1. 2.7.0 baseline matrix reproduction + downgrade guard (evidence
   integrity — in progress).
2. R (reporting evidence closure) and S-completion — parallelizable.
3. U (collections then tab); I in parallel from I1 once S is done.
4. Security review window, then RC evidence.

Cross-item: U5 needs U3; I has no feature dependencies; S and U share
only migration-ordering concerns resolved at merge time.
