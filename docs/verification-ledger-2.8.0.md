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

## 2026-11-30 — quota finding, invalid suite attempts, VM deletion

**Quota finding.** The repeated full-suite failures on `to-accept-linux`
were caused by `Disk quota exceeded (os error 122)` for the ubuntu user —
not ordinary disk-full. `df` showed 1.2–1.5 GiB free while writes failed.
This explained the 0-byte logs, sqlite `disk I/O error` mid-run, and dying
background processes. A secondary cause chain compounded it: the deployed
2.7.0-era venv (a) lacked all 2.8.0 export pins and (b) was root-owned, so
the first `pip install` of the missing pins failed silently with
permission denied — fixed later with sudo.

**Invalid suite attempts (never counted as results, per owner rule):**

1. `vm_full_suite.log` — crashed ~69% at disk I/O error; also ran WITHOUT
   the 2.8.0 export pins. Invalid.
2. `vm_full_suite2.log` — 0 bytes; started before the pins actually
   landed (silent permission failure). Invalid.
3. `vm_full_suite3.log`/`vm_full_suite4.log` — 0 bytes; quota write
   failures and backgrounding/session issues. Invalid.

Evidence copies now host-side at
`verification-evidence/vm-logs/` (vm_full_suite*.log, pg_focused*.log,
full_suite_29024bbc.log). The PostgreSQL focused/full results were always
host-side artifacts (suites ran on the host against the VM's PostgreSQL).

**PDF 500 finding — verdict: environment, not product.** The VM venv
silently lacked Pillow; after a verified install the export returns 200
with valid `%PDF-` bytes. Host probes with form-urlencoded, multipart, and
empty bodies all return 200. No malformed-POST 500 exists in product code.

**Bandit substitute for SonarLint.** SonarLint (IDE plugin v6.4.0,
confirmed installed in Windsurf) has no headless CLI mode without a
SonarQube server or cloud token — SonarLint itself was NOT run. Substitute:
bandit over the 20 product files changed since the 2.7.0 release commit —
no medium/high findings in 2.8.0-written lines; the three medium/high hits
blame to pre-2.8.0 November code.

**Pin consistency check.** fpdf2 2.9.0, Pillow 13.0.0, fonttools 4.68.0,
python-docx 1.2.0, lxml 6.1.3, openpyxl 3.1.5, et-xmlfile 2.0.0 identical
across requirements.txt, root and Windows-payload THIRD-PARTY-NOTICES.txt
(diff empty); optional-wheel hashes in install_optional_kaleido.py match
the six shipped wheel files byte-for-byte; manuals state no contradictory
versions.

**VM deletion (owner-approved, this VM only).** Deleted:
`to-accept-linux` (multipass, Ubuntu 26.04) including snapshot
`pre-280-verify`, disk allocation 19.3 GiB. Everything of value was
secured first: all commits pushed through `7a7734f0`, evidence logs copied
to `verification-evidence/vm-logs/`. Host free disk before deletion:
111 GiB. After: see below (filled at deletion time).
