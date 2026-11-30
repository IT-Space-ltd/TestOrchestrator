# Threat model — 2.8.0 security surface (living document)

Scope: SSO (OIDC/LDAP/SAML), CI push ingestion endpoint + client. Feeds
the tool-based layered security review (release plan §5). Rows marked
[implemented] have code + tests; others are design-stage.

## Assets

- User accounts and their roles (authorization decisions)
- The local-admin break-glass path (last-resort access)
- Project-scoped ingest tokens (write access to result history)
- Execution/result integrity (an attacker's forged results corrupt
  quality decisions)
- Session secrets, SSO state/nonce/PKCE verifiers, preview tokens

## Actors

- External unauthenticated attacker (network-reachable endpoint)
- Malicious or compromised CI pipeline holding a project-scoped token
- Malicious IdP user (valid IdP login, no product authorization)
- Compromised/impersonated IdP (forged tokens/assertions)

## Trust boundaries

1. HTTPS endpoint ↔ internet (ingest, SSO callbacks)
2. SSO callback ↔ IdP (discovery, JWKS, token exchange)
3. Client inside customer pipeline ↔ endpoint (token custody)
4. Admin UI ↔ mapping/preview machinery (configuration integrity)

## Threat rows — SSO

| id | threat | mitigation | status |
|---|---|---|---|
| S-T1 | token substitution/replay at callback | state+nonce+PKCE mandatory, single-use | [implemented] |
| S-T2 | forged ID token | JWKS signature verification, issuer+audience pinning | [implemented] |
| S-T3 | account takeover via email re-use | subject-id is the only linkage key; takeover-negative tests | [implemented] |
| S-T4 | operator lockout via SSO misconfig | break-glass invariant, enforce-SSO refused at zero local admins | [implemented] |
| S-T5 | **preview-token forgery** — an attacker (or malicious admin-adjacent user) crafting a valid preview token without seeing the preview | HMAC over canonical payload with instance secret key; key never in db/exports | [implemented — see key-handling rows below] |
| S-T6 | **preview-token replay** — reusing a captured token to save a mapping later or in another session | token binds exact mapping+claims payload — replay only re-saves what was previewed; remaining exposure: no expiry, see gap row S-G1 | partial |
| S-T7 | mapping overwrite of local role edits surprises admins | documented design decision; mandatory preview shows the effect before saving | [implemented] |

### Key handling for the HMAC preview token (owner item 5, 2026-11-30)

- Key source: `TO_SSO_PREVIEW_KEY` env if set, else the instance
  `secret.key` file bytes — the same protected store as credential
  encryption; never logged, never exported, never in the database.
- Rotation: rotating secret.key invalidates outstanding preview tokens —
  acceptable because tokens are single-flow short-lived by design;
  documented in the admin manual.
- **Gap S-G1 (recorded honestly): tokens currently carry no expiry and
  no single-use marking.** A captured token remains valid for the exact
  payload it binds. Risk is bounded: the token authorizes only re-saving
  what was already previewed, and saving a mapping is an admin-
  privileged operation audited in the log. Residual risk accepted for
  S1; expiry+binding-to-admin-session is scheduled with the admin-UI
  slice (the token will be session-bound, 10-minute expiry).
- Replay across instances: impossible — keys are per-instance.

## Threat rows — CI ingestion (design-stage)

| id | threat | mitigation | status |
|---|---|---|---|
| I-T1 | forged provenance in client-reported metadata | server treats envelope as display/identity data only, never executable paths; audit-logged | design |
| I-T0 | auto-confirm abuse — a leaked ingest token silently writing forged results | write-only scope minimality, rate+size caps, idempotent identity (flooding one identity = duplicates), instant revocation, dry-run for operator validation, full audit trail in the ingestion log | design |
| I-T2 | archive bomb / oversized payload | D8 caps: payload, per-member, count, nesting depth, XML-bomb parser posture | design |
| I-T3 | token leakage from pipeline logs | token-file pattern (never inline), ingest-scope minimality (write-only, no read), 14-day expiry warning | design |
| I-T4 | malicious zip paths (zip-slip) | extraction path containment validation, no symlinks | design |
| I-T5 | rate-limit evasion / noise flooding | per-token rate limit + ingestion log visibility | design |
