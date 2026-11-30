# 2.8.0 schedule — all five items, target 2026-12-19 (owner decision 2026-11-30)

Scope locked: CI ingestion (8 systems), SSO (OIDC/LDAP/SAML), Reporting,
unified Test Tab + collections, **full PostgreSQL incl. migration tool**.
Nothing moves to 2.8.1. No cutting migration proofs, negative-test
suites, the security review, or RC evidence.

## Honest verdict up front

**2026-12-19 does not fit.** The remaining critical path is ~34–44
engineer-days of focused work against 13 working days before the target
(and the RC itself needs soak/evidence days at the end). Earliest
realistic RC date with one focused engineer-equivalent: **mid-to-late
January 2027 (2027-01-15 ± 1 week)**. The owner decides: hold scope and
slip, or re-scope. Breakdown below.

## Remaining slices and estimates (engineer-days, focused)

### Track PG — PostgreSQL full support (critical-path driver)
- P-a backend abstraction + config: 2–3
- P-b alembic dual-backend chain repair + verification: 2–3
- P-c SQLite-specifics elimination (inventory in plan §PG): 2–3
- P-d install/packaging both backends: 1–2
- P-e backup/restore/recover on PG (pg_dump design + proofs): 2–3
- P-f SQLite→PG migration tool **with proofs on seeded production-shape
  data**: 3–4
- P-g full suite + e2e-ui green on PG: 2–4 (unknown unknowns live here)
Subtotal **14–22**

### Track CI — ingestion (owner order: Jenkins, Azure, then six)
- Endpoint + ingest scope + auto-confirm guardrails (owner item 3): 2–3
- Client zipapp + auto-detection + fixture tests: 2–3
- Jenkins snippet + REAL pipeline evidence on VM: 1–2
- Azure DevOps mapping + fixtures + snippet: 1
- Other six systems: fixtures trivial once harness exists, but
  GitLab-Runner real-pipeline evidence + snippet docs: 2–3
Subtotal **8–12**

### Track SSO
- OIDC S2 (Entra/Google presets, admin UI, group mapping UI): 2–3
- LDAP slice: 1–2 (foundation exists, pin done)
- SAML completion (already partial): 1
- S-G1 preview-token expiry+session binding: 0.5
Subtotal **4.5–6.5**

### Reporting / Test Tab / collections
- R1 closure (installed-instance export round-trips): 0.5
- R2 performance evidence (5000-row honesty): 1
- R3 documentation verification: 0.5–1
- collections C1 picker + fan-out + run integration: 2–3
- UTT remaining slices: 2–3 (per plan)
Subtotal **6–8.5**

### Cross-cutting (not optional per owner rule)
- Security review — all seven elements incl. fresh-context pass: 2–3
- RC evidence: install/upgrade matrix on both backends, Windows guest
  leg (owner approval pending), corrected-order e2e matrix incl.
  real-node pw/cy provisioning, rollback re-exercise: 3–4
Subtotal **5–7**

**Total: 37.5–55.5 engineer-days.** Even at the optimistic end with
zero interruptions this cannot fit 13 working days.

## Critical path

PG migration proofs (P-f) → PG full-suite green (P-g) → RC evidence on
both backends. PG is the longest pole because every other track's
evidence must eventually run on both backends. Secondary path: CI
endpoint+client → Jenkins real evidence (needed before the six follow-ons
can be called accepted).

## Recommended order (owner item 6 honored)
1. R1 closure — 0.5d (immediate)
2. Jenkins ingestion slice (endpoint+guardrails+client+real pipeline) —
   front-loads the CI critical path
3. P-a/P-b/P-c start in parallel slots — PG must start NOW or the date
   slips further
4. collections C1, OIDC S2, LDAP slice
5. Azure + six CI systems, PG P-d/e/f/g
6. S-G1 + security review + RC evidence

## What would make 2026-12-19 fit (owner decision, not mine)
Nothing fits it honestly without cutting what you forbade cutting. The
smallest honest slip: full scope → RC mid-January. If the date is
immovable, the only levers are scope (deferred PG full support — the
withdrawn experimental option — saves 14–22d and makes 12-19 tight-but-
possible) or additional parallel hands on the PG track.
