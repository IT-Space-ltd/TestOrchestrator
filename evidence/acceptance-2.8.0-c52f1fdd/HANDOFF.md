# Continuation handoff — acceptance campaign state as of 2026-12-03 ~13:35

## Baselines and artifacts
- Shipped baseline (frozen): c52f1fdd. Preserved pass: execution 9c7788748d6246c7b8c84aa07c3c14c4 PASSED (c52f1fdd).
- Replacement source baseline: ab4eb265e678f49ee4e242521c63b964f4112243 (a41642c1 CSP-fix + 2d11d3fb kre-exec-fix + changelog). REQUIRES clean-tree rebuild: original build was dirty=true.
- Replacement hashes (dirty-built, ledger has full): linux .run b4eddcc9…c2c0, .tar.gz 1544d163…50b8, win exe 9b888453…5704.
- Commit 03aafe24 = evidence-only (ledger/state). No shipped code changes beyond ab4eb265.
- Test harness revision: 1927809c+05793500 (test-only).

## Running acceptance environment (PRESERVE — do not rebuild/restart blindly)
- Verify clone instance dir: /tmp/to28-verify/instance — PG database to28verify on 10.97.0.144 (role to_test; credentials in the approved protected store / instance secrets store, NOT in this handoff).
- Replacement payload installed at /tmp/to28-verify/repl-payload/payload (source-layout venv; install config in /tmp/to28-verify/repl-payload/config; installer ports 18643/18288 are the payload's own, not the clone UI).
- RUNNING NOW: replacement product worker: `cd /tmp/to28-verify/repl-payload/payload && TO_INSTANCE_DIR=/tmp/to28-verify/instance venv/bin/flask worker` (nohup, log /tmp/to28-verify/repl-worker.log). Master: `/home/szefi/Documents/TestOrchestrator/.venv/bin/buildbot start` in /tmp/to28-verify/instance/buildbot/master. Workers: buildbot-worker in …/buildbot/local and …/buildbot/dispatcher (same venv). Buildbot ports 19989/18010; PG 10.97.0.144; VM target 10.97.0.3 (ubuntu, userspace node /home/ubuntu/nodejs/bin, chromium installed, target page on loopback).
- master/master.cfg is now a symlink to /tmp/to28-verify/instance/buildbot/master.cfg — DO NOT revert to scratch symlink. Verify uploads stay clone-local: master twistd.log line `DirectoryUpload started … to master '/tmp/to28-verify/…'`.
- Old c52f1fdd frozen install still at /tmp/to28-verify/testorchestrator-2.8.0rc1-linux-x86_64-frozen-c52f1fdd (baseline evidence).
- ui-repo: /tmp/ui-repo (genuine specs; HEAD has root lockfile). Binding vm-bind id 2a15fd760188490aad886b5a43ad2a41, worktree /tmp/to28-verify/instance/bindings/2a15fd…, playwright fp f34ff3663985 test_roots ["playwright"], cypress fp 4ebb14c58c02. Correct runtime pw-ssh 28e23e4b158f473985884bf36e206270 (genuine npx); runner 36a9db2efe0149b3bf4cb957f4150a22. NEVER use pw-simfail/fake-node runtimes for acceptance.

## Exact next commands (proven pattern)
Dispatch: env TO_INSTANCE_DIR=/tmp/to28-verify/instance, repo .venv python, create_app(); dispatch.create_execution("acc_admin", binding=<vm-bind>, source_sha=binding.last_synced_sha, run_config=rc, source_item=<DiscoveredItem framework playwright|cypress>, trigger_origin="manual"); db.session.commit(). rc template in EXECUTION-UNBLOCKING-STATE.md history / prior thread — runtime_id 28e23e4b158f473985884bf36e206270 for playwright; use cy-ssh runtime id 7dcaead79fec4bbda70b4ce418e50019 for cypress. Poll executions table for state/outcome; results in test_results; artifacts in /tmp/to28-verify/instance/remote-runs/<id>/ and buildbot/artifacts/<id>/attempt-*/.
Cypress first-run unknowns: cypress binary cache (~/.cache/Cypress on VM — install via npx cypress install on VM as ubuntu, NO system packages); possible missing Electron shared libs — report exact libs if missing, system packages NOT approved.

## Completed results
- Genuine Playwright pipeline PASSED on baseline (9c77887…) and on replacement (f333a8780207434884b142e3383dcb64, 2/2).
- Distributable tarball install+boot PASS. PG migration/destructive suites PASS. Slow-parse cap+ownership PASS.
- Consolidated suite on final code: 1696 passed / 5 failed / 23 skipped — NOT superseded.

## Open items in priority order
1. Cheroot ordering interaction — UNRESOLVED, release impact open. Test passes isolated 10/10; fails in full-suite ordering. Investigate before final clean build if practical.
2. Clean-tree rebuild of ab4eb265 from isolated checkout; record hashes; install via distributable path; repeat integrated smoke + pipeline check. Do not transfer passes.
3. Cypress genuine execution; collection sequencing/cancellation/recovery/result navigation; test_vm_exec_evidence.
4. Delete-confirmation browser check (cancel/confirm); runtime-remapped KRE verification; frozen-PG activate/reconfigure/maintenance/restart.
5. Reporting test_09, filters, charts, scheduled exports; Chromium browser tests on VM; Firefox availability assessment.
6. Windows replacement validation pipeline completion (cross-build — NOT native acceptance).
7. Instance-isolation test: document env requirement (TO_INSTANCE_DIR unset); rerun consolidated suite clean.

## Approval boundaries / external blockers (OPEN — none waived)
- Native Windows: need Windows host/VM permitting unsigned installer execution (action: owner provisions).
- Live-provider SSO: need provider app-registration credentials (action: owner approval+provision).
- Live CI ingestion: need access to the 8 CI systems or approval for local stand-ins (e.g. local Jenkins in scratch).
- Additional PG versions: need server instances beyond 10.97.0.144.
- No new system packages; watchdog active; no owner-instance changes; no distribution.

## Isolation incident disposition (accepted)
16 additive files in 4 scratch artifact dirs (8c5610ad/41, c77768fc/42, 8aa705b4/43, 8472c721/44); no overwrite, no scratch DB impact; files preserved; no cleanup authorized.

## In-flight at handoff
- Clean-tree linux build running in background: worktree /tmp/to28-clean-build (detached at ab4eb265, clean),
  log /tmp/clean-build-linux.log, completion marker CLEANBUILD-LINUX-DONE. Artifacts will land in
  /tmp/to28-clean-build/dist/ — record hashes before use. Windows clean build NOT yet fired: use
  TO_BUILDBOT_INTERNAL_BUILD=1 with the windows build script in the same worktree after linux completes.
  Remove the worktree only after artifacts are copied out and hashes ledgered.
