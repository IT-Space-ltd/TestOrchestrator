# Repository Sensitive-Data Exposure — assessment and removal plan
Incident sub-record. All facts verified 2026-12-02. Nothing in this file is secret.

## 1. Exposure facts

- **Repository `IT-Space-ltd/TestOrchestrator` is PUBLIC on GitHub** (API-verified: `visibility: public`, `private: false`). Unauthenticated access to the repo page returns HTTP 200 — anyone on the internet can clone it. The owner stated no assumption that private would make this acceptable; the actual state is worse than assumed: it is public.
- **Exposed objects** (introduced solely by commit `f76cbb30`, pushed dec 2 ~07:25 local):
  - `evidence/owner-incident-2026-12-01/testorchestrator-preserved-2026-12-02.db` — byte-copy of the owner development database (536,576 bytes).
  - `…db-shm` (32 KiB shared-memory index — no row content) and `…db-wal` (0 bytes — empty).
- **Affected refs**: branch `feature/2.8.0-backlog` only (local + origin). No tags. Not merged to `main`. No PR exists for this branch.
- **Copies in inspected generated outputs**: the inspected CI runs, releases and PRs all predate the exposure, and no copies were identified in those inspected locations. Public downloads and private copies remain unknowable. Forks: 0 per API (subject to the same unknowability for unrecorded clones).
- **Clone/access visibility limitations (stated honestly)**: GitHub does not expose clone logs or anonymous access logs to repository owners for public repos. Traffic API (views/clones, 14-day window) requires push access credentials not used here. **It cannot be ruled out that the data was cloned or downloaded during the exposure window. Absence of recorded access is not evidence of absence.**
- Exposure window: from the push of `f76cbb30` until removal is complete. Still open at the time of writing.

## 2. Sensitive-material inventory of the exposed database (values never printed)

| Material | Present | Notes |
|---|---|---|
| Owner Admin **argon2 password hash** | yes — 1 user | offline brute-force resistance depends entirely on password strength; must be treated as exposed. **Top rotation priority.** |
| `runners.agent_token_hash` | yes — 3 populated | hashes of agent tokens; high-entropy tokens are not practically reversible, but rotation is the safe assumption. |
| `secret_refs` table | present | reference metadata; actual encrypted secret material is held encrypted-at-rest — and the identified encryption keys (`instance/secret.key`, `instance/s.key`) were **not found in the inspected repository history** — search scope: git grep across the recent commit history of all branches in this clone plus tracked-file listing; `instance/` is untracked. This is not an absolute claim about all copies or recoverability: fast unsalted hashes, key derivation copies, or material in uninspected locations are not ruled out. |
| settings `buildbot_credential_ref`, `dagu_credential_ref` | present (2 keys) | reference strings, not credentials themselves. |
| api_tokens, sso_providers, external_identities, webhook_endpoints | 0 rows | no token/identity material of these kinds. |
| runtime_connections / git_bindings credential_ref | 0 populated | references only. |
| operational_logs | 0 rows | — |
| audit_events (22), executions (6), test_results (4), projects, suites | present | operational metadata: project names, internal paths, usernames, timestamps — low-grade but real information disclosure. |
| owner secret-store files (secret.key, s.key) | **NOT in the repo** | filesystem-only, untracked. No key material was uploaded. |

## 3. Removal plan (PREPARED — nothing executed; approval required)

Scope and exact steps, in order:

1. **Credential rotation FIRST** (independent of git cleanup, because clones may already exist — removal does not undo exposure):
   - Owner Admin password on the owner instance (requires owner action; application not running — propose rotation procedure at next approved startup, or offline hash replacement on a preserved-copy-verified procedure presented separately).
   - The 3 agent tokens whose hashes are exposed: rotation procedure per runner at next approved maintenance.
2. **GitHub tree removal** — a deletion commit removes the files from the current tree but **not from history**; the objects remain downloadable by commit hash. Therefore:
   - Rewrite history of `feature/2.8.0-backlog` (git filter-repo or equivalent) excising the three object paths, then **force-push** the rewritten branch.
   - Contact GitHub support (or use the API) to **drop unreachable objects / clear cached views** — without this, the objects remain fetchable by SHA even after force-push for an indefinite period. This is a required step for actual removal.
   - Verify removal: unauthenticated fetch of the commit-URL for the blob must 404.
3. **Affected references**: only `feature/2.8.0-backlog` (origin). Local clones: this machine (rewrite in lockstep), plus any owner clones — coordination needed: anyone who pulled `f76cbb30` must reset to the rewritten branch and delete local objects (`git gc`). Ask owner to enumerate other clones.
4. **Local evidence preservation**: the restricted copy at `/home/szefi/incident-2026-12-01-restricted/` (mode 700/600, outside git) is the incident evidence of record — retained per incident-handling practice. Deletion of it is a separate owner decision.
5. **Recovery implications**: history rewrite changes all commit SHAs after `f76cbb30` on the branch (currently 0 commits after it — cleanup is cheapest NOW). Force-push invalidates open work based on the old head — none exists besides this machine.
6. **Repository visibility**: whether the repo should be private is an owner decision independent of this incident — public exposure of the product source is the owner's standing choice; the sensitive objects must be removed regardless.

**Not done without explicit approval**: history rewrite, force-push, visibility change, credential rotation, deletion of the restricted evidence copy.

## 4. Prevention measures proposed

- `.gitignore`/pre-commit guard rejecting `*.db`, `*.db-wal`, `*.db-shm`, secret key files and `instance/` content under evidence paths.
- Evidence-sanitization rule: database evidence captured only as schema+count manifests or redacted extracts, never byte-copies; byte-copies go to restricted storage outside the repo by procedure.
