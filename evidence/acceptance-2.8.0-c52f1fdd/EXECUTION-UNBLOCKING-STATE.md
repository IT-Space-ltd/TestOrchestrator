
## 2026-12-03 13:25 — GENUINE PIPELINE EXECUTION PASSED

**Execution `9c7788748d6246c7b8c84aa07c3c14c4`: COMPLETED / PASSED** — 2/2 genuine
Playwright chromium tests on VM 10.97.0.3, full product pipeline:
discovery → staging → buildbot dispatch → agentless SSH → remote npm ci (178 pkgs)
→ real chromium run → junit → SFTP collect → DirectoryUpload → normalize →
2 test_results rows PASSED. Artifacts: proj/src/Reports/junit/results.xml (468b,
mapped), run.out, exit_code, manifest.json sealed.

### Root cause of the INCOMPLETE series (8c5610ad, c77768fc, 8aa705b4, 8472c721)
NOT a product defect — clone-configuration defect: the clone's
`instance/buildbot/master/master.cfg` was a SYMLINK to
`/tmp/to28-scratch/instance/buildbot/master.cfg` (inherited from the scratch
copy). `os.path.realpath(__file__)` in master.cfg resolves BB_DIR to the scratch
tree, so the master loaded the scratch targets.json and all DirectoryUpload
transfers landed in `/tmp/to28-scratch/instance/buildbot/artifacts/` — while the
(correct) portal finalize code read the verify-local artifacts dir, found it
empty, and produced INCOMPLETE with 0 results. Product dispatcher, collection,
upload, and finalize code all verified correct at every stage (dispatcher diag
probe: collected files=4 in-pipeline).
Fix: symlink repointed to verify-local master.cfg (realpath now resolves inside
the clone), master restarted, upload confirmed landing in verify tree.
Scratch-leaked artifacts of the four probe executions remain under
/tmp/to28-scratch/instance/buildbot/artifacts/ (evidence; scratch is ours).

### Cypress + collection sequencing + cancellation/recovery: NOT YET RUN

## Handoff pointer
Full continuation state in HANDOFF.md (same directory) — read it first.
