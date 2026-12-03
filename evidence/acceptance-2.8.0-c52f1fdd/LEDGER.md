# 2.8.0 Acceptance Ledger — baseline c52f1fdd

## Artifact traceability (frozen acceptance baseline)

| Artifact | SHA-256 | Identity |
|---|---|---|
| testorchestrator-2.8.0rc1-linux-x86_64-frozen-c52f1fdd.tar.gz | 2d1952295f45662e28483e0f304051453a853ac77fa1ed5968e2472a81daa260 | PRIMARY verified artifact (frozen bundle, embedded stamp c52f1fdda23f) |
| testorchestrator-2.8.0rc1-linux-x86_64.tar.gz | b1bf282a329e9c6cac3452c277a26113f2833a72435e348dbac88ff2327ebf9d | distributable Linux tarball — same payload as frozen primary |
| testorchestrator-2.8.0rc1-linux-x86_64.run | 69132d07bdc27d86d7bff9be5a288c17ff06d53b8d15c329781f9e3c295d3c63 | distributable Linux installer — same payload, self-extracting wrapper |
| testorchestrator-2.8.0rc1-windows-amd64-setup-UNSIGNED.exe | 38b544569937f36734c8ef1fa7cca74557e170460db9301347b4c4de11c710dd | Windows installer (NSIS cross-build, unsigned) |
| TestOrchestrator-Buildbot-Sources-4.3.0.tar.gz | ce97046846f4e43516c4709be4a750d7da575492d205cc0c0fef03da890de284 | GPL compliance source archive |

Relationship: all three Linux artifacts are built from the same exact commit c52f1fdd
in one build invocation; the frozen-* name is the canonical reference bundle used for
installation/migration verification. The distributable tarball/installer wrap the same
payload. Source-tree pytest results are identified separately below and are NOT
attributed to installed artifacts.

## signxml 5.4.0 provenance record (verified)

- Immutable upstream reference: https://github.com/XML-Security/signxml/releases/tag/v5.4.0
  (tag exists, HTTP 200; tag commit: 2786396420fc8fb01d50d3796ae12b5f7afe508b)
- Exact wheel URL: https://files.pythonhosted.org/packages/0b/23/66949ba0250d266e6630a08e9b83e9a48f21cffd56560ccf7189ed46c990/signxml-5.4.0-py3-none-any.whl
- Full SHA-256: eca5899fb1cb9ef3abbf606746168b6103f9f945faac34349ecb1fb1b6c10e64
- Upload time: 2026-12-03T06:21:56 (PyPI); requires_python >=3.9
- Dependencies: certifi>=2023.11.17, cryptography>=45, lxml<7,>=5.2.1 — all satisfied by candidate pins
- Vendored wheel hash verified byte-identical to PyPI-published digest before inclusion

## Results

| # | Requirement/scenario | Artifact/env | Result | Evidence |
|---|---|---|---|---|
| 1 | Installed artifact boots, login page serves | frozen-c52f1fdd / verify clone (PG) | PASS | login 200 https://localhost:18443 |
| 2 | Authenticated login (argon2) | frozen-c52f1fdd / verify clone | PASS | 302 redirect, authenticated session |
| 3 | Migration caed188da092→b1c2d3e4f5a6 on PG copy of real data | frozen-c52f1fdd db-upgrade | PASS | head correct, collection_id present, 36 execs + 642025 results preserved |
| 4 | Collections: create via UI | frozen-c52f1fdd installed | PASS | 302 → detail 200, name rendered |
| 5 | Collections: tree tab renders collections section | frozen-c52f1fdd installed | PASS | subtab=tree 200 |
| 6 | Consolidated sqlite regression | SOURCE TREE (not installed artifact) | IN PROGRESS — 0 failures in completed portion; cheroot flake under investigation (passes isolated) | /tmp/to28-accept-sqlite2.log |
| 7 | PG live-interruption (destructive, disposable DBs, target verified 10.97.0.144) | SOURCE TREE | PASS 5/5 after harness JSON-decode fix (1927809c, test-only) | /tmp/to28-accept-pglive2.log |
| 8 | PG migration/activation/frozen-defects matrix | SOURCE TREE vs PG | PASS 24, skip 1 | /tmp/to28-accept-pgmig.log |

| 9 | Windows cross-build validation pipeline (5/5 verify+publish) | windows-amd64-setup-UNSIGNED.exe | PASS — final hashes match ledger | dist/release/logs/build-windows-20261203-110332.log |
| 10 | Windows NATIVE install/start/runtime | windows exe | NOT RUN — no approved Windows environment available; precise blocker: need Windows host/VM with install permission | — |
| 11 | Live execution of collection end-to-end (worker+master+target) | frozen-c52f1fdd verify clone | BLOCKED mid-setup — verify clone worker started; projects lack discovered tests (clone has no git bindings with content); needs test-target environment provisioning | /tmp/to28-verify-worker2.log |
| 12 | Browser-driven E2E (Chromium+Firefox, Playwright/Cypress genuine) | VM ubuntu@10.97.0.3 | NOT RUN — browser libs verified installed; campaign not yet executed | — |
| 13 | Live-provider SSO acceptance | external providers | NOT RUN — provider environment access required | — |
| 14 | CI ingestion live-pipeline acceptance | 8 integrations | NOT RUN — campaign phase | — |
| 15 | test_09 original installed-browser failure reproduction on scratch HTTPS | scratch | NOT RUN — campaign phase | — |
| 16 | collections run action visibility on empty collection | frozen-c52f1fdd installed | OBSERVED: Run action hidden on empty collection (no members) — consistent with empty-rejection design; needs re-check with populated collection | item 11 blocker |

## Update 2 — consolidated results (test-harness revision 1927809c + 05793500)

Harness revision note: results marked [H] used harness commits 1927809c/05793500 (test-only,
no shipped code). Baseline artifact c52f1fdd results remain valid for shipped behavior;
a41642c1 is a SHIPPED-CODE fix requiring rebuild before candidate replacement.

| # | Item | Result | Notes |
|---|---|---|---|
| 17 | Consolidated sqlite suite (source tree) | 1692 passed / 7 failed / 23 skipped in 818s | failures triaged below |
| 17a | test_frontend_cheroot flake | PASSES isolated — test-ordering interaction, not product | |
| 17b | 3× test_reports_browser[chromium] | ENVIRONMENT — browsers provisioned on VM, not this host | not product |
| 17c | test_instance_isolation guard | ENVIRONMENT — fails only when TO_INSTANCE_DIR exported; passes clean | not product |
| 17d | test_templates_have_no_inline_javascript | **PRODUCT DEFECT — FIXED a41642c1** | onsubmit inline JS in 2 templates; CSP blocked confirm |
| 17e | test_kre_exec_requires_explicit_suite | UNRESOLVED — fails isolated, needs investigation (invocation log content) | open |
| 18 | Slow-parse cap expiry (600s bound) | PASS [H] | ParseRenewalExpired surfaces as unparsable evidence |
| 19 | Ownership loss mid-parse → no stale publication, no state overwrite | PASS [H] | zero result rows; recovered state preserved |

## Update 3 — KRE resolution + distributable verification (2d11d3fb)

| # | Item | Result | Notes |
|---|---|---|---|
| 20 | KRE root cause | PRODUCT DEFECT — kre-exec CLI used import-time INSTANCE_DIR instead of app.instance_path; fixed in 2d11d3fb (2nd shipped-code fix); 6/6 runbook tests pass | genuinely latent in production, architecturally wrong |
| 21 | Distributable tarball install+boot | PASS — install.sh → payload install → db-upgrade (sqlite) → boot → login 200 | distinct artifact path from frozen bundle; c52f1fdd bits |
| 22 | Reporting pages on installed artifact | PASS — /reports, /executions serve 200 with chart/filter markup; outcome filter accepts query | c52f1fdd verify clone |

## Update 4 — genuine runtime provisioning (execution-unblocking)

| # | Item | Result | Notes |
|---|---|---|---|
| 23 | Genuine Playwright execution capability on VM | PROVEN — 2/2 real chromium tests pass against live target page (direct, pre-pipeline) | replaces prior SIMULATED fake-node evidence; pipeline wiring pending |
| 24 | Runtime stack provisioned | userspace Node v20.11.1 + chromium binaries on VM — no system packages | disclosed userspace install |

## Genuine pipeline execution — PASSED (2026-12-03)

| Item | Evidence |
|---|---|
| Execution `9c7788748d6246c7b8c84aa07c3c14c4` | COMPLETED / PASSED — full product pipeline on frozen baseline c52f1fdd install |
| Genuine framework proof | 2/2 Playwright chromium tests, real browser on VM 10.97.0.3, node v20.11.1 userspace |
| Result ingestion | 2 test_results rows PASSED; junit results.xml artifact mapped, sha256-sealed manifest |
| Repo commit | ui-repo @ lockfile commit; specs pw.spec.js (banner render + interaction round-trip) |
| INCOMPLETE-series root cause | clone-config symlink defect (master.cfg → scratch), NOT product; fixed clone-locally |

Artifact chain: npm ci 178 packages remote, chromium 2 passed 767ms, SFTP collect,
DirectoryUpload, junit parse, manifest seal — all verified genuine, no simulation.

## Replacement candidate artifact identities (source commit ab4eb265e678f49ee4e242521c63b964f4112243, built dirty-tree — see caveat)

| Artifact | SHA-256 (full) |
|---|---|
| linux .run | b4eddcc9cfe4163d3be41d1da5fa5643cf1966ac7b1e12e48ed84a342d57c2c0 |
| linux .tar.gz | 1544d16357513cbdf6215b8b655f8718c2d595b6a91e0c5a5c3770725cb950b8 |
| windows exe UNSIGNED | 9b8884538956df197bcfee6af04d8f75ed4fae73241dedc9ca49a0cc25c15704 |

CAVEAT: build-manifest records dirty=true (uncommitted evidence files in tree at build time);
payload-affecting sources were committed at ab4eb265. Clean-tree rebuild confirmation advised before release sign-off.

## Replacement-candidate acceptance (2026-12-03)

- Replacement installed via intended distributable path: tarball install.sh → /tmp/to28-verify/repl-payload (source-layout venv payload, ports 18643/18288)
- Clone product worker restarted on replacement payload against the same instance/PG database
- **Execution f333a8780207434884b142e3383dcb64: COMPLETED / PASSED, 2/2 test_results PASSED** — genuine
  Playwright chromium through full pipeline ON THE REPLACEMENT. Baseline pass 9c7788748d6246c7b8c84aa07c3c14c4
  preserved separately as c52f1fdd evidence; not transferred.

## Scratch-impact inventory (isolation incident)

- 16 files written under /tmp/to28-scratch/instance/buildbot/artifacts/ in 4 NEW per-execution dirs
  (8c5610ad/attempt-41, c77768fc/attempt-42, 8aa705b4/attempt-43, 8472c721/attempt-44) — additive only.
- Verified NOT overwritten: scratch master.cfg (mtime 2026-11-27T20:11 intact), scratch targets.json
  content confirmed scratch-local correct, scratch master/worker processes unaffected, scratch database
  untouched (all executions lived in the verify PG database). No scratch files deleted/moved/repaired.
- Root cause evidence: verify master/master.cfg was a symlink to /tmp/to28-scratch/.../master.cfg;
  realpath resolution directed BB_DIR + targets.json + artifacts_dir into the scratch tree. Clone-local
  correction: symlink repointed to verify-local master.cfg; subsequent upload confirmed landing in
  /tmp/to28-verify/instance/buildbot/artifacts/ (master log 13:20:05).
