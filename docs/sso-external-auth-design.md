# Design: external authentication (OIDC, LDAP/AD, SAML) and user administration

Status: **design for owner review only — no code, no schema, no dependency
choices made.** Covers backlog epic items 17–29. Library choices require
explicit owner approval before implementation (see §8). Stand-in provider
testing only (Keycloak for OIDC/SAML, OpenLDAP/Samba AD for LDAP), labelled
"stand-in, not live-provider accepted".

## 1. Current state

- Local users in `users` table: argon2 password hashes, four roles
  (Admin, Test Manager, Tester, Viewer — `Role` enum), per-user
  `allowed_projects` JSON, `session_version` for session invalidation,
  `must_change_password` bootstrap gate, per-user display timezone.
- Flask-Login sessions; API tokens (`api_tokens`) separate from sessions.
- Audit machinery already exists and covers auth-adjacent events.
- `SecretRef` machinery exists for named secrets — client secrets and
  bind passwords must use it, never plain config values (item 29).

## 2. Invariants (from the backlog epic — restated as design constraints)

1. Existing local users and API tokens keep working unchanged, with a
   rollback path. No migration may rewrite or invalidate them.
2. Account linking is by stable subject ID, **never by email alone**
   (item 21) — an IdP reassigning an email address must not transfer a
   product account.
3. HTTPS only; all claims and directory attributes are untrusted input —
   escaped on render, never concatenated into LDAP filters or SQL.
4. Deactivated users lose sessions **and** API tokens; worker
   authentication must not break (item 24 regression constraint).
5. Every provider passes the item-27 security gates with negative tests
   before it can be called supported.

## 3. Data model (proposed, additive — approval required)

```
users — additive columns:
  auth_source      TEXT NOT NULL DEFAULT 'local'   -- local|oidc|ldap|saml
  external_subject TEXT NULL    -- stable IdP subject (sub / objectGUID / NameID)
  external_issuer  TEXT NULL    -- issuer/directory identifier; subject is only
                                -- unique within an issuer
  last_login_at    timestamptz NULL
  UNIQUE (external_issuer, external_subject)

auth_providers
  id, kind (oidc|ldap|saml), name, enabled,
  config_json TEXT      -- non-secret settings only (endpoints, claim names,
                        -- mapping rules); secrets by SecretRef name only
  created_at, updated_at

auth_group_mappings
  id, provider_id FK, external_group, role, projects_json,
  priority INT          -- deterministic conflict resolution, documented order
```

Rollback path: providers can be disabled individually; `auth_source='local'`
users are untouched by construction; dropping the tables is a downgrade
migration that cannot affect local accounts because no local-account column
is ever reinterpreted.

## 4. Provider designs

### 4.1 Generic OIDC (item 17) with Entra ID and Google presets

- Authorization-code flow with PKCE, `state` and `nonce` — all three
  mandatory, no configuration to disable them.
- Issuer, audience, and signature validation against the provider's JWKS,
  with key-rotation tolerance and a bounded cache.
- **Entra ID preset**: tenant restriction (single-tenant by default;
  multi-tenant only with an explicit allowed-tenant list); role mapping
  from app roles first, group claims as fallback; overage-claim behavior
  (groups overage → `_claim_names`/`_claim_sources` indirection) documented
  per flow because it differs between implicit and code flows — the design
  treats unresolved overage as **no groups**, never as all-groups.
- **Google preset** (item 18): `hd` claim validated against the configured
  allowed domain; missing `hd` → reject; `email_verified` must be true.
- Claims-to-user mapping: subject → `external_subject`; display name and
  email are profile data only, never linkage keys.

### 4.2 LDAP/AD (item 17)

- LDAPS or StartTLS only — plaintext ldap:// rejected at validation time.
- Least-privilege bind account; the bind password is a SecretRef.
- Certificate validation on; no "disable verification" option in v1.
- Filter-input escaping per RFC 4515 for every user-supplied or
  claim-supplied value concatenated into a search filter.
- Stable subject: AD `objectGUID` (binary, stored hex-encoded); OpenLDAP
  `entryUUID`. Login-name lookup is a search key only, never linkage.
- Group membership: `memberOf` where available; documented fallback for
  directories without it (reverse group search) with performance warning.

### 4.3 SAML 2.0 (after OIDC+LDAP — item 17 ordering)

- Signed assertions required; unsigned or response-only-signed rejected.
- Audience restriction and clock-skew bound (proposed 5 minutes, fixed —
  not admin-configurable, because relaxing it is a security downgrade).
- NameID (persistent format required for linkage) → `external_subject`.
- No IdP-initiated SSO in v1 unless the owner explicitly asks —
  unsolicited responses add logout/semantics complexity.

## 5. Role and project mapping (item 20)

- Mapping rules ordered by `priority`; first match wins — documented,
  because "most specific" heuristics are unpredictable.
- A user with no matching rule gets the configured default: either a
  minimal role (Viewer, no projects) or rejection — admin's explicit
  choice per provider, never implicit privilege.
- **Mapping preview before saving** (acceptance-critical): the admin UI
  evaluates a mapping draft against sample/actual claims and shows the
  resulting role + project list before it is persisted. Wrong mappings
  grant excess privilege; the preview is the mitigation.
- Role mapping never exceeds what the role model already allows; project
  scope intersects, never widens, exactly like local assignment.

## 6. Provisioning, linking, sessions (items 21–24)

- First sign-in creates the user row with `auth_source` +
  (issuer, subject) linkage, provisioned role/projects from the mapping
  evaluation, audited.
- Re-sign-in re-evaluates mappings and updates role/projects — the IdP is
  authoritative for SSO users; manual local edits to an SSO user's role
  are either overwritten at next login (documented) or the admin must
  convert the user to local first. Owner decision flagged.
- Deactivation propagates: sessions invalidated via `session_version`
  bump; API tokens of deactivated SSO users revoked; worker tokens are
  unaffected because they are not user tokens (verify in regression).
- Break-glass: exactly one local admin account is always allowed even in
  enforce-SSO mode (item 22); the enforce setting refuses to save when it
  would leave zero local admins — recovery path test required.
- MFA: delegated to the IdP for SSO users; TOTP for local accounts is a
  separate slice (item 23) and does not block provider rollout.

## 7. Admin UI and audit (items 26, 28)

- Users list gains: source badge (local/OIDC/LDAP/SAML), last login,
  disable/enable, claims diagnostic view (escaped), "test connection"
  per provider with structured error output that never leaks secrets.
- Audit events: sign-in success/failure per provider (no claims logged —
  usernames only), provider configuration create/edit/disable, mapping
  changes, linking events, enforced-logout events. Secret values never
  appear in any audit detail.

## 8. Library decision points — owner approval required

No library is chosen here; each candidate needs the same
pinned-version/hash/license/installer review the export dependencies got.

- **OIDC**: candidates `authlib` (pure-Python, covers client+JWKS) vs
  `oic`/`pyoidc` vs MSAL/Google-specific libs (rejected — generic OIDC is
  the requirement, presets are configuration not code).
- **LDAP**: candidates `ldap3` (pure-Python, installer-friendly) vs
  `python-ldap` (C binding to system libldap — Windows installer impact,
  likely disqualifying).
- **SAML**: candidates `python3-saml` (xmlsec C binding — significant
  installer/platform impact on Windows) vs `signxml`-based in-house
  implementation (auth-critical — not recommended without strong
  justification). The xmlsec system dependency is a genuine packaging
  risk and may push SAML behind LDAP in delivery order.
- **TOTP** (local MFA, item 23): `pyotp` is the conventional choice.

Each proposal must list transitive dependencies and license obligations
before any implementation starts.

## 9. Testing plan (acceptance gates)

- Negative tests per item-27 requirement per provider: bad state/nonce/
  PKCE, wrong issuer/audience, unsigned SAML assertion, missing `hd`,
  unverified email, LDAP filter-injection input, cert-validation failure.
- Account-takeover-negative test: same email, different subject → must
  NOT link (item 21 acceptance).
- Lockout-recovery test: enforce-SSO cannot orphan the instance.
- Token-invalidation regression: deactivated user sessions/API tokens
  die; worker authentication survives.
- Mapping preview UI tests at the same accessibility standard as other
  admin forms (keyboard, aria, escaping).
- Stand-in provider matrix: Keycloak (OIDC+SAML), OpenLDAP or Samba AD
  (LDAP) on the single allowed VM, labelled "stand-in, not
  live-provider accepted" in all evidence.
