# Release plan — 2.8.0: SSO, collections, Universal Test Tab

Status: plan for owner approval. Nothing implemented. Owner decisions of
2026-11-30 are incorporated (A1 snapshot-only, A2 reject mixed-framework
suites, A3 backfill to parallel-with-explicit-mode, A4 1h configurable,
A5 schedules in slice 2; B1–B5 as designed with mandatory mapping preview
and lockout test; python-ldap rejected; full SSO ships — OIDC+LDAP+SAML,
no unsupported fallback).

## 1. Branches and freeze discipline

Three separate feature branches off the frozen evidence head:
`feature/sso`, `feature/collections`, `feature/universal-test-tab`.
The mainline `feature/2.8.0-backlog` stays frozen except owner-approved
changes and evidence blockers. Each feature merges back only with its
acceptance gates green.

## 2. Slices and order

### Track 1 — SSO (feature/sso)
1. **S1: OIDC core** — authlib pinned (exact version + hash verification
   like export deps); providers table + users additive columns; code flow
   with mandatory PKCE/state/nonce; subject-ID linking; group/role mapping
   with mandatory preview; break-glass local admin + lockout test.
2. **S2: Entra ID + Google presets** — configuration, not code: tenant
   restriction, `hd` validation, overage-claim treated as no-groups.
3. **S3: LDAP** — blocked on owner's LGPL license decision for ldap3.
   LDAPS/StartTLS only, objectGUID/entryUUID linkage, RFC 4515 escaping.
4. **S4: SAML** — blocked on the xmlsec packaging decision (see gate
   evidence below). Signed assertions required, persistent NameID,
   no IdP-initiated SSO in v1.
5. **S5: hardening + acceptance** — item-27 negative tests per provider,
   account-takeover-negative test, token-invalidation regression,
   stand-in provider matrix on the VM (Keycloak, OpenLDAP/Samba),
   labelled "stand-in, not live-provider accepted".

Dependencies: authlib pin decision (changelog check below); owner LGPL
decision for ldap3; xmlsec/lxml packaging decision for SAML. Effort:
S1 largest (schema + flows + admin UI + preview), roughly 40–50% of the
track; S3/S4 medium; S2/S5 small-to-medium. Cut-if-slips: S2 presets
(generic OIDC still works), S5 matrix breadth — never the negative tests.

### Track 2 — Collections (feature/collections)
1. **C1 (slice 1, owner-approved shape): product-defined collections,
   sequential only, run-now only, Katalon members only** — two tables +
   CHECK constraints, picker reuse, fan-out via existing unit-run
   machinery, ordering via parent collector tick. No dispatcher hot-path
   change.
2. **C2: parallel mode + capacity warning (A4, 1h configurable).**
3. **C3: collections as schedule targets (A5) + overlap policy.**
4. **C4: suite generalization** — `suites.framework` backfill migration
   with ISS-025-pattern resolution-identity proof; mixed-framework
   rejected (A2); item_id references with CHECK.
5. **C5: plan polymorphism + Plan.parallelism real semantics** — includes
   the A3 migration backfilling existing plans to parallel with an
   explicit mode; two-level fan-out aggregation.

Dependencies: none outside the repo for C1–C3; C4/C5 depend on C1 schema
settling. Effort: C1 small (machinery reuse), C4/C5 medium (migration
proofs are the cost). Cut-if-slips: C5 parallelism enforcement (ships
cosmetic with documentation) — never the migration correctness proofs.

### Track 3 — Universal Test Tab (feature/universal-test-tab)
Design with open decisions is in
`docs/universal-test-tab-design.md`. Implementation starts only after
owner decisions there. Depends on collections C4 (framework-neutral
suite references) for full value but slice 1 is independently useful.

### Track 4 — CI ingestion (feature/ci-ingestion)
1. **I1: push ingestion for Jenkins** — ingest endpoint with dedicated
   `ingest` token scope, provenance_json schema (D1), CI identity tuple
   (system, job, build, attempt — D3), JUnit artifact parsing,
   status-only push (D7), D8 safety bounds (HTTPS-only, archive-bomb
   limits, member/nesting caps, per-token rate limit), 14-day token
   expiry warning, ingestion log in System health, Jenkins snippet docs.
2. **I2: Azure DevOps** — Runs-API-shaped payloads accepted alongside
   JUnit, ADO pipeline task snippet.

Dependencies: none outside the repo; the endpoint reuses api_tokens
machinery and the import dedup/confirm contract. Effort: I1 medium
(endpoint + bounds + docs), I2 small-medium. Cut-if-slips: I2 —
never the D8 bounds.

## 3. Test strategy (all tracks)

- Failing test first, then implementation, per repo convention.
- Full serial SQLite suite green on every merge; PostgreSQL suite runs
  as experimental evidence only (PG stays experimental in 2.8.0).
- Browser tests for every new UI surface; accessibility at the existing
  admin-form standard.
- Migration: upgrade tests on real-shape database copies; downgrade
  wording in the manual where data loss exists.
- Every track's final gate: fresh install + 2.7.0 upgrade evidence
  rehearsal on clean guests, then full evidence on the release candidate.

## 4. Cross-track dependencies

- SAML packaging decision gates S4 only.
- UTT consumes collections' framework-neutral references for its full
  form; order therefore: collections C1–C4 can run parallel to SSO;
  UTT design decisions can be made in parallel now.
- All three share: no overlap in schema namespaces (auth_* vs
  collection* vs test-tab additive columns) — migration ordering is by
  merge order, alembic chain resolved at merge time.

## 5. Evidence plan (rehearsal → RC)

**Rehearsal now (on `504b3a67`-lineage installer):** build installer on
frozen head; second clean Linux guest — fresh install, service systemd
units, HTTPS self-signed, 2.7.0 upgrade with new packages, 2.7.0-encrypted
secret still decrypts; then clean Windows guest (never a guest that may
have held the Katalon key without asking). Recorded in the ledger with
counts, hashes, free disk.
**Full evidence on the release candidate:** same matrix repeated on the
final RC build, plus tests/e2e-ui against the installed instance, plus
the full serial suite on the RC head. Numbers replace rehearsal numbers
in the release evidence pack; rehearsal exists to de-risk installer
breakage early.

## 6. Consolidated security review — schedule

Scope: SAML validation module (`testorchestrator/saml_sp.py`), OIDC
flows (S1), CI push-ingest endpoint and D8 bounds. Timing: **after S4
and I1 land, before the RC branch is cut** — findings must be fixable
without re-running release evidence. Target date: **2026-12-19**
(concrete anchor; adjust with the RC date).

Method (owner decision 2026-11-30): the previously planned independent
human review is replaced by a **tool-based layered review** — it is not
an independent review and must not be called one. Layers:
1. Static analysis over the security-sensitive modules (SAML/OIDC/
   ingest): bandit + semgrep rule sets for XML signature, XML parsing,
   and OAuth/OIDC misuse — clean or every finding dispositioned.
2. Dependency/CVE scanning of the pinned security dependency set
   (signxml, authlib, joserfc, cryptography, lxml, ldap3) with results
   recorded in the evidence pack.
3. The negative-test suites as executable specifications — SAML's 16
   wrapping/replay/parser-differential tests, OIDC state/nonce/PKCE/
   linking negatives, ingest D8 bounds tests — all green on the RC head.
4. Checklist-driven self-review against OWASP SAML Security Cheat
   Sheet and the OAuth 2.0 Security Best Current Practice, each item
   marked conforming / not-applicable / deviation-with-rationale,
   signed by the author and countersigned by the owner.
