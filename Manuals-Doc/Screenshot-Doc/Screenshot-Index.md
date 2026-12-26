# Screenshot Index — Arktos Cryosphere 2.9.0

The capture provenance below is historical: frames made before the 2.9.0
product rename were captured on TestOrchestrator-branded installations,
and their original version/revision statements are intentionally retained.

## 2.9.0 Test Management manual frames

Captured with `Manuals-Doc/capture/capture_tm_manual.py` from a disposable
seeded documentation instance using only synthetic users, projects, results,
audit entries, operational-log events, baselines, and automation links. The
capture used Chromium/Playwright at 1366×850 in the light theme; no real
credential, organization directory, customer project, tracker, repository,
or object-storage secret appears in any frame. Capture manifest:
`shots/tm-manual-capture-manifest.json`. Git provenance recorded by the
capture: `ab8f67e886020ffa4ffd58e7412e463b551fb3de` (dirty working tree).

The architecture and data-flow PNGs below are generated documentation
assets, not UI captures. They were rendered locally from the committed
`.mmd` sources with the Mermaid 10.9.5 browser bundle and headless
Chromium/Playwright at device scale 2. The renderer uses the base theme,
white cluster backgrounds, HTML labels, `useMaxWidth: false`, and a
3400×1800 viewport, matching the pipeline used for the pre-existing
diagrams.

| File | Shows | SHA-256 |
|---|---|---|
| `shots/um29-tm-home.png` | Arktos Drumlin module-home dashboard with project health, assignments, progress, recent executions, and watched-change summaries | `2d5e5a412f35d9730348040515617ea3a40588f7af0c4377cdcfecf342285f1d` |
| `shots/um29-tm-projects.png` | Project directory with permission-scoped status, membership, content, plan, and activity columns | `52b98a3ff46c4ecf9d8563f0a23f5f688834c4735df4f4cf40bde04b0b492c50` |
| `shots/um29-tm-project-overview.png` | Project overview with navigation context, lifecycle, content, plan, and execution summaries | `951a95582d40c76ed30d35dfac297f013537e87cd980e1a324bfd9dca3be1150` |
| `shots/um29-tm-specification.png` | Test-case suite tree and detail pane | `43438b92eb3aefa86b32de403de4d313b45ffd39e5085e84e05f94b52035ddcb` |
| `shots/um29-tm-requirements.png` | Requirement tree and detail/coverage area | `1a6e05a49bd4a94d71db29bceead280f743265cd28882817ab607cbdd3967758` |
| `shots/um29-tm-plan-detail.png` | Test-plan detail with entries, pinned versions, builds, milestone state, assignments, and proportional progress | `d2c86bda1ca0a50fbf7bf9c4c9c625e170696921000dd45400fbb608fe3441b0` |
| `shots/um29-tm-plan-add-cases.png` | Add-cases picker with suite/case filtering and already-planned eligibility feedback | `388654472e5ba73e72e369774dd9705e0f88108702c6c795834c55c13b740fda` |
| `shots/um29-tm-execution.png` | Manual execution workspace with run tree, filters, effective-result counters, and result panel | `232ee0b14d9059b5b930c1c52acf78d8054191ec1b99c2d6c75c1db4f9e74a29` |
| `shots/um29-tm-workspace-reports.png` | Workspace-level project-independent Reports overview across visible projects | `edbaefa743605c9c67bafe04fd2f68da63cab7e9e6c38897561dffe714b3d476` |
| `shots/um29-tm-project-reports.png` | Project report chooser linking fixed and configurable report families | `24382f8f06c1cb792c8bb04e8739bdf9af9a104ff5b4b0d67293704b575755f9` |
| `shots/um29-tm-settings-signatures.png` | Project electronic-signature settings and always-required signature operations | `5aa17188817c35027d2144b6b3c9e977a3a6e4ef39c67b7816c2b3179ade55de` |
| `shots/um29-tm-audit-reviews.png` | Audit review workspace with scoped reviews, exceptions, coverage, integrity, and export panels | `3f9a6ab2b65f7fbc05576e72380f9690dbe9f323f98c8517e810881d4b298046` |
| `shots/um29-tm-baselines.png` | Immutable project baseline list and comparison actions | `f4921f6dac046f082f8a5bb3b8392c95b0680eb1f1b61e058ec580d59090a558` |
| `shots/um29-tm-xml-exchange.png` | Schema-versioned XML export/import exchange controls | `13c9ad1beb2b9826de00ad51040a621585c6edbf920f6e426db52ab3b93ce56a` |
| `shots/um29-tm-automation-link.png` | Arktos Firn automation project link, object mapping, health, and history | `c02b22747ae6b7aba263e1a78c188e049179c392edad47a157de6283a2c9ae80` |
| `shots/ad29-settings-groups.png` | Administration settings grouped into General, Drumlin, and Firn areas | `9e8e5012eae1036faa9a901c8e537b8cd29c856189acaed8f4f884ceebece0f9` |
| `shots/ad29-tm-module-settings.png` | Drumlin project-option defaults and result-precedence administration | `2bda943d637988dcfda31fc8656db3830ee9a4e478a2f24cdc04bd46497f2059` |
| `shots/ad29-tm-storage-settings.png` | Drumlin attachment, document, and baseline storage destination administration | `1979077f4c3535b5470dd2dd427e3d830f9b754a949e90229e790d47cbb69acc` |
| `shots/ad29-tm-audit-review-settings.png` | Drumlin audit-review procedure, aging alarm, and critical-filter settings | `7b07fba97e2298faa5795014f33afde63e592223838d02443353647ba70461dd` |
| `shots/ad29-operational-logs.png` | Operational-log structured events, filters, integrity status, retention, and export controls | `a2664e35787dd32e5fbcb0eaf1b831cff7212b99b7e8c69a34b40b27f15f5f4b` |
| `shots/ad29-validation.png` | Validation-support page with installation verification, configuration baselines, periodic review, restore evidence, and validation pack download | `409178e52c1f3001519d5619c04ef895f3009e3ab07d507bcdaced0f2e5294c1` |

## 2.8.0 final-build additions

Captured on the verified final Linux installation reporting version `2.8.0`,
build/source revision `c16eed15fd38`, using the isolated acceptance instance
and synthetic demonstration data. The database frame has connection values
redacted; no password, token, API key, or real organization directory appears
in any frame. The S3 frames use a synthetic project, bucket, key pair,
disposable CA, and an isolated SeaweedFS 4.55 simulation on loopback. Viewport:
1440×960; some frames are cropped to keep the printed documentation readable.

| File | Shows | SHA-256 |
|---|---|---|
| `shots/um28-test-tab.png` | Unified project Test tab with tree, suites, collections, and run actions | `72e7ea902c818dd58d00d4b4e28e9c1b9cc6b48e08df792b60e80732737930e5` |
| `shots/um28-collection-detail.png` | Product collection detail, member ordering area, run control, and child executions | `2934044a649f3bda28adcad32b0275a17b836f993b4b9e3dfac3ac71866e7ab2` |
| `shots/um28-reports.png` | Reports workspace with filters, export controls, saved and shared reports | `6fad9093c697bb9b72575d710fc1bed8a4ba4291c386fc69aeb02ae106d8c651` |
| `shots/um28-report-export.png` | Reports workspace crop showing CSV/XLSX/PDF/DOCX export controls and report definitions | `00c41d81f5e85e3833da0e5ac5fcfbe97a89580d6fcbb2d71b2a79b911bcb621` |
| `shots/ad28-infrastructure-capacity.png` | Infrastructure page showing workers/runtimes and runner edit controls used for capacity management | `66c534f872c99cf8574a3779bf63fa552d7b6fc4ab41d8e668d25f563df229ea` |
| `shots/ad28-sso-providers.png` | SSO and authentication provider administration with enforce-SSO control | `4959af96d3111644ee7a960a5d8e6b20f8f3aef71f8a031e71a1b9ca5ad1f7b0` |
| `shots/ad28-database.png` | Database status after PostgreSQL activation; demo connection values redacted | `39723ed069154d36f4898caa692e7c1ec02f513cea8bccad5dfe3514514b2529` |
| `shots/ad28-reporting-settings.png` | Reporting settings including retention and generated scheduled-report controls | `4d836bb7b1939e15f06965b06dabbda45daa073f2f9612e8c426dedcba7c1dbd` |
| `shots/ad28-storage-s3-secret.png` | Synthetic object-storage credential reference being stored; value masked | `75269b107881526452551b150553ab12cb8c56364e52b8eb8fd15eacbb33c885` |
| `shots/ad28-storage-s3-form.png` | Object-storage type, Other (Manual) provider, endpoint, bucket, prefix, region, and credential reference for the SeaweedFS example | `03de2eeefcabe6f2c9121f4fd806f78392fcfd939cf62bc8b610ebb74ac041bf` |
| `shots/ad28-storage-s3-advanced.png` | Path-style addressing, custom CA bundle, project scope, and test/save controls for the SeaweedFS example | `f1c240f29f7cc5d54cc29618113155cd662893368b8613824581e0a9e10f5aa6` |
| `shots/ad28-storage-s3-test.png` | Successful write/read/delete connection-test checklist against the isolated SeaweedFS 4.55 simulation | `3731e6b8aaf353e404b787ace35fd122fc589773cc3740adbc85ba1f84f01048` |
| `shots/ad28-storage-s3-saved.png` | Saved active S3-compatible destination with validation timestamp and masked credential reference | `7af002756554b7cf9adbac62304eb8cd141d229967a442dbccf8fd35ade49c88` |

Older frames below are retained only where the visible workflow remains
unchanged; their original provenance is preserved for auditability. For
2.9.0 they are workflow/content references rather than current navigation
chrome references: the product rename, workspace switcher, project nesting,
grouped Settings menu, user-menu contents and canonical About placement all
changed the surrounding shell. Frames whose primary subject was itself
superseded are annotated inline below; use the 2.9.0 manual frame set above
for current Drumlin and administration-settings chrome.


- **Provenance (2.6.0 recapture):** essentially the full set was
  recaptured from the **2.6.0 codebase** (head `46822493`) — all
  `admin/` page frames and `install-*` frames against a seeded
  documentation instance + a fresh-install instance; all `user/`
  frames as the Test Manager `manager`. The two mermaid diagrams
  (`architecture-diagram`, `dataflow-diagram`) were re-rendered
  from updated `.mmd` sources covering KRE + Node.js + Python
  runtimes on both transports.
- **Login frames re-captured for 2.8.1:** `user/login.png` and
  `user/login-unsupported.png` now show the 2.8.1 split-panel sign-in
  design, captured at 1440×900 through Chromium headless against the
  live final-build regression install (Linux `.run`, commit
  `08cd7fed`). The instance carries no application licence, so the
  informational unsupported-version notice is genuinely visible in
  both frames — matching the manual text that a fresh unlicensed
  install shows the notice while sign-in remains fully usable.
- **Retained 2.5.x frames (not recaptured):**
  `admin/storage-layout.png` and `admin/evidence-prune.png` are
  command-output renders — the instance layout and `toctl
  evidence-prune` are unchanged in 2.6.0;
  `user/import-preview-duplicates.png` — the import preview page
  was not restyled in 2.6.0 and reproducing a seeded multi-candidate
  preview adds no visual information. `user/login*.png` show the
  genuine missing-licence notice (informational only, login is
  never blocked, Admin Manual §12.4).
- **Captured:** Chromium headless at 1440×900 against two live
  instances: a **fresh install** (bootstrap state, `install-*` frames)
  and a **populated instance** carrying real project/execution history.
  `install-transcript.png` is a terminal rendering of actual
  `install.sh`/`install.py` output lines from the 2.5.0 package.
- **User point of view:** all `user/` frames are captured as the
  non-administrator account `manager` (role **Test Manager**) — the
  sidebar shows only what a regular user sees. `admin/` frames are
  captured as Administrator and used only for administrator-context
  captions.
- **Recapture (2.5.1 docs pass):** `user/` frames re-captured on the
  populated 2.5.1 instance — earlier frames had been taken as
  Administrator on a development tree and included a *Method Not
  Allowed* error page (`schedules.png`), a development-version
  infrastructure page (`admin/infrastructure.png`), a duplicate
  (`release-new.png`/`schedule-new.png` were the same frame), and a
  `login.png` that showed the unsupported-version notice (the
  seeded licence did not verify; a valid documentation licence now
  seeds the instance, and `login-unsupported.png` is a genuine
  no-licence capture). `execution-rlabs.png` shows the generated
  report file itself — the portal serves reports sandboxed, so the
  frame is the report document, not the portal chrome.
- **Environment:** isolated documentation installs
- **Data notes:** project "Katalon-cert Demo" is a real Katalon
  project with **genuine Katalon 11.7.0 report output** (imported);
  the live run used a clearly-labelled **fixture** KRE stand-in.
  All users, credentials, and values are demonstration-only — no
  real secrets appear in any frame.

## user/ — application usage

| File | Shows |
|---|---|
| `login.png` | Sign-in page |
| `dashboard.png` | Dashboard: live tiles, project summary, outcome/duration charts |
| `projects.png` | Projects list |
| `project-detail.png` | Project dashboard tab: executions stats, inventory state (94 cases · 14 suites · 3 collections), synced SHA |
| `project-dashboard.png` | Project overview (tabs: Dashboard, Releases, Test, Schedules-Executions, Inventory, Git bindings) |
| `import-new.png` | Historical-result import form (binding, revision, result directory) |
| `import-preview-duplicates.png` | Import preview: resolved commit, `duplicate` decisions with matched executions, collection-grouping warning |
| `discovered-suite-run.png` | Suite item (`smoke.robot`): Run form — profile, release, worker, runtime picker, browser, Robot/pytest option fields (2.6.0) |
| `project-inventory.png` | Project Inventory tab: discovered suite items across frameworks (2.6.0) |
| `discovered-collection.png` | Test-suite collection item |
| `execution-history.png` | Executions list with full filter bar (imported + live origins, outcomes) |
| `execution-detail-imported.png` | Imported execution: provenance (importer, repo, commit, source path, parser), 4 results incl. supplemented suite |
| `execution-detail-failed.png` | Imported rerun with one failed case (`<failure>` message) |
| `execution-detail-live.png` | Live worker run (fixture KRE): worker, run id, runtime, results |
| `execution-rlabs.png` | reportingLabs generated report document (3 passed, environment card) — generated live on the 2.6.0 doc instance |
| `suite-new.png` | New suite form: name, description, source binding, two-panel case selector (6 selected) |
| `suite-detail.png` | Suite detail: ordered entries, version/hash, run controls |
| `release-new.png` | New release form: name, description, start/target dates |
| `release-detail.png` | Release detail: scope table (suite + collection items) (2.6.0) |
| `release-list.png` | Project Releases tab: release list + Create release disclosure (2.6.0) |
| `schedule-new.png` | New schedule form: target selector, kind, UTC first run, interval, profile/browser/runner/runtime/overlap |
| `schedules.png` | Schedules list: next run, enabled toggle, run-now, edit |
| `about.png` | Historical About page; superseded as current chrome by canonical Administration → About with module naming explanations and enabled/disabled module states |

## admin/ — system pages

| File | Shows |
|---|---|
| `settings.png` | Historical settings landing: task-oriented configuration areas; superseded as current chrome by the grouped General/Drumlin/Firn settings frame `shots/ad29-settings-groups.png` |
| `health.png` | Health & services status |
| `network.png` | Network & certificates configuration |
| `users.png` | User administration: roles, temp-password reset, deactivate, create |
| `infrastructure.png` | Execution targets table (local / Buildbot worker / Agentless SSH incl. pinned host-key fingerprint) + test-runtime groups per target (2.6.0) |
| `secrets.png` | Credentials: named secret references, system-managed coordinator credential — values never shown |
| `integrations.png` | Integrations configuration |
| `logs.png` | Historical operational logs frame; superseded for the 2.9.0 integrity, retention and export controls by `shots/ad29-operational-logs.png` |
| `audit.png` | Historical audit-events frame; 2.9.0 audit-chain verification, export and review controls are documented in the current manual text rather than represented as current chrome |
| `changelog.png` | Changelog view |
| `runner-new.png` | Add execution target form: name, type radios (This host / Buildbot worker / Agentless Linux SSH), OS/arch (2.6.0) |
| `runner-new-ssh.png` | Add-target form with *Agentless Linux SSH* selected — SSH host/port/user/workdir/secret fields revealed (2.6.0; previously dead under CSP) |
| `runner-new-worker.png` | Add-target form with *Buildbot worker* selected — name, OS/arch, workspace, slots, allowed projects (2.6.0) |
| `worker-installers.png` | Remote worker installers card — Windows .exe + Linux bundle rows with SHA-256 + corresponding source (2.6.0) |
| `worker-issue-password.png` | Legacy 2.6.0 flash-banner capture of the generated one-time Buildbot worker password; superseded in 2.9.0 by the dedicated one-time credential page |
| `worker-install-help.png` | Terminal render — real `install_linux_worker.sh --help` output: usage, flags, uninstall |
| `runtime-new.png` | Register-a-test-runtime form: Runner type dropdown (KRE / Playwright / Cypress / Robot / pytest), name, execution location (2.6.0) |
| `runtime-new-remote.png` | Same form with *On another machine* — remote-runner picker, executable/workspace paths, credential fields (2.6.0) |
| `user-new.png` | Create user form: username, display name, role radios, temporary password |
| `licence.png` | Licence administration: status, activated-licence table, add-code field — informational status display; demonstration licence only |
| `login-unsupported.png` | Login page with no valid application licence — exact notice *"This version is not supported"*, form fully usable |
| `install-transcript.png` | Terminal render of real 2.6.0 package output — checksum OK + `--dry-run` enumeration (payload/data/config paths, units, readiness) |
| `install-bootstrap.png` | First sign-in — forced bootstrap-password replacement ("Set your password") |
| `install-dashboard.png` | Fresh install — dashboard at first login, no data yet |
| `install-users.png` | Fresh install — user list containing only the bootstrap Admin |
| `install-infrastructure.png` | Fresh install — empty workers/KRE tables; **Remote worker installers** table (Windows `.exe` + Linux bundle, pinned 4.3.0 + SHA-256) |
| `install-health.png` | Fresh install — Health & services at first boot |
| `reporting.png` | Reporting settings: reportingLabs toggle, log retention bounds, git evidence-export fields |
| `storage-layout.png` | Real `du`/`ls` of the instance data dir — per-directory footprint for capacity planning |
| `evidence-prune.png` | `toctl evidence-prune` dry-run output — the supported orphan-evidence cleanup |
| `dr-restored-executions.png` | DR restore proof — execution history intact on a restored copy of the instance |
| `dr-restored-release.png` | DR restore proof — release + scope intact on the restored instance |
| `dataflow-diagram.png` | Rendered data-flow diagram for §1 — **generated asset, not a UI capture**; source `dataflow-diagram.mmd` (also embedded as a mermaid block in the manual) |
| `audit-integrity-flow.png` | Rendered audit-chain formation, sealing, verification and archive-control diagram for §1 — **generated asset, not a UI capture**; source `audit-integrity-flow.mmd` (also embedded as a mermaid block in the manual) |
| `signature-flow.png` | Rendered electronic-signature ceremony and atomic evidence-transaction diagram for §1 — **generated asset, not a UI capture**; source `signature-flow.mmd` (also embedded as a mermaid block in the manual) |
| `result-intake-flow.png` | Rendered automated result-intake, projection and precedence diagram for §1 — **generated asset, not a UI capture**; source `result-intake-flow.mmd` (also embedded as a mermaid block in the manual) |
| `report-export-flow.png` | Rendered report/export generation, background-job, storage and safe-download diagram for §1 — **generated asset, not a UI capture**; source `report-export-flow.mmd` (also embedded as a mermaid block in the manual) |
| `architecture-diagram.png` | Rendered component/deployment diagram for §1 — **generated asset, not a UI capture**; source `architecture-diagram.mmd` |

**Not captured:** destructive-action
confirmations (deletion/cancel dialogs were exercised via code paths,
not staged for capture).
