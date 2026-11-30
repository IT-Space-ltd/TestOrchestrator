# 2.8.0 verification ledger

Environment actions on disposable VMs during 2.8.0 verification. Rule: ask
the owner before deleting anything, even with a snapshot.

## 2026-11-30 — deletion accepted after the fact

Deleted on `to-accept-linux` (multipass, Ubuntu 26.04, snapshot
`pre-280-verify` exists):

| path | size | reason |
|---|---|---|
| `/opt/cypress-cache` | 811 MB | regenerable Cypress binary cache left from old acceptance provisioning; disk hit 100% and crashed the full serial suite mid-run (`sqlite3.disk I/O error`) |
| `/opt/node-runtime` | 612 MB | regenerable Node runtime left from old acceptance provisioning; same cause |

Owner rule reminder recorded: deletions require prior owner approval even on
disposable snapshotted VMs. This deletion was performed first and accepted
after the fact only because the `pre-280-verify` snapshot exists. Nothing
else was deleted.

**Dependency check:** no pytest suite needs these directories — no reference
exists in `tests/` (including the matrix and e2e-ui suites) or in product
code. `docs/worker-host-prerequisites.md` mentions `/opt/cypress-cache` only
as a past provisioning convenience for acceptance guests that ran Cypress/
Jest executions manually. The runtime Node-framework adapter checks
`$HOME/.cache/ms-playwright` on worker hosts — a different path, unaffected.
Consequence: only *manual* Cypress/Jest acceptance executions on this VM
would need the cache/runtime re-provisioned; all automated suites are
unaffected.

## Disk-space log (VM `/`, 19 GiB total)

| when | free |
|---|---|
| before dependency install + suite restart | 1.5 GiB |
| after pip install of 2.8.0 export pins | 1.5 GiB |
