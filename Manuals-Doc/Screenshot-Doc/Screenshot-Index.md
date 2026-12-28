# Screenshot Index — Arktos Cryosphere 2.9.0

## Complete 2.9.0 manual overhaul provenance

Every image embedded in `User-Manual.md` and `Admin-Manual.md` is listed
below. The complete set was recaptured or regenerated for the 2.9.0
complete manual overhaul on **2026-12-27**; no pre-overhaul UI frame is
embedded in either manual. Scoped refreshes after that overhaul are
listed in the manifest refresh history, while unaffected frames retain
their overhaul capture evidence. Browser frames came from disposable seeded
documentation instances of the current codebase through
`Manuals-Doc/capture/capture_manual_overhaul.py`, using Chromium/
Playwright at 1366×850 in the light theme. Terminal and report frames
and explanatory illustrations are explicit synthetic renders produced by
the same pipeline; they contain no customer output. Fixture users, projects, licence,
credentials, repositories, workers and object-storage values are all
demonstration-only.

Capture manifest: `shots/t124-manual-overhaul-manifest.json`
(112 unique embedded assets). Recorded git
provenance: `7b346eeea66bd395cc122d83e86a45fa9d86dd79`
(dirty working tree).
Latest capture-pipeline run: `2026-12-28T23:07:32Z`
(`auth-layout-refresh`).

The scripted completeness check in `tests/test_tm_manual_docs.py` reads
the same manifest, resolves every Markdown image reference in both
manuals, verifies that each file exists, and compares each file's
current SHA-256 with the manifest row. A frame cannot therefore drift
back to an old capture without failing the check.

A manual sampling pass on 2026-12-27 inspected the rendered licensed
and unlicensed sign-in frames, populated Workers & Test Framework
Runtimes frame, Firn project-dashboard frame, execution evidence list,
create-user disclosure, and object-storage form against the live seeded
application pages. The sample confirmed the current split-panel sign-in
presentation and licence-notice difference, current settings
breadcrumb/sidebar/workspace switcher, runtime/worker terminology,
project tabs, Drumlin link card, dashboard counters, Evidence table,
current user-creation controls, and current storage-provider controls.
The scripted hash check remains the exhaustive control; the sampling
pass is a human visual check, not a substitute for it.
A follow-up geometry pass on 2026-12-28 found the authentication inputs
visually colliding with the curved branding boundary. The shared
authentication layout was corrected, the affected frames refreshed, and
the browser regression suite now measures that boundary directly.

Unembedded historical image files, if still present in the repository,
are retired documentation artifacts. They are not provenance for the
2.9.0 manuals and must not be re-embedded without a fresh capture and
a new manifest row.

The architecture and flow PNGs are generated explanatory assets, not
application UI captures. They remain tied to their committed `.mmd`
sources and were re-verified during the overhaul. They are rendered
with the Mermaid 10.9.5 browser bundle and headless Chromium/
Playwright.

### Scoped refresh history

- `2026-12-28T23:07:32Z` `2026-12-28-auth-layout-refresh`: refreshed 5 frame(s) — split-panel authentication layout correction.

| File | Shows | Capture type | SHA-256 |
|---|---|---|---|
| `architecture-diagram.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/architecture-diagram.png`; source `architecture-diagram.mmd` | generated asset verified against committed Mermaid source | `817ca54f0ca36e0833c825ba405b91936ecf633b86922dfefae92ea505ea4860` |
| `audit-integrity-flow.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/audit-integrity-flow.png`; source `audit-integrity-flow.mmd` | generated asset verified against committed Mermaid source | `d69dd81882dff4082c8d1667383add1dcafb079565a762015c8bc9fac855fefa` |
| `dataflow-diagram.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/dataflow-diagram.png`; source `dataflow-diagram.mmd` | generated asset verified against committed Mermaid source | `d048de21457e233bd1cb59abf4c36613b9866578fd50469c77acf55b0bcf7d2b` |
| `Screenshot-Doc/admin/dr-restored-executions.png` | Execution history representing the restored disaster-recovery state | current-build browser capture | `706d9e570c1869185ac71e347994aefb3633e40e135eb0308c9263b9771ec3a9` |
| `Screenshot-Doc/admin/dr-restored-release.png` | Release detail representing restored release scope and progress | current-build browser capture | `d63a9b69145ec9b3d8ca2017c18944ae66b416ad7db3fc7e2100b452afb785ed` |
| `Screenshot-Doc/admin/evidence-prune.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `8d26baa719bcf8c982117dd09e7fc2f12755ecd71165f1685aba878fff69956b` |
| `Screenshot-Doc/admin/health.png` | System health page for a populated installation | current-build browser capture | `8c27f9750a7665b634231e1bf79f8432bba7a6961a2247d519fa3cc8fee7c146` |
| `Screenshot-Doc/admin/infrastructure.png` | Populated Workers & Test Framework Runtimes page with local, Buildbot, and SSH targets plus readiness states | current-build browser capture | `6a58b8acf47b019d747e07ba658eb865a91253facfa0938b31acb6c9da131567` |
| `Screenshot-Doc/admin/install-bootstrap.png` | Fresh-install bootstrap account forced to replace its temporary password in the shared split-panel authentication layout | current-build browser capture | `2c92ed66a8cd6f16e488a4c75f3074a20dee67ad1a7fc71607fe5a91fa3f23fb` |
| `Screenshot-Doc/admin/install-dashboard.png` | Fresh installation dashboard immediately after bootstrap sign-in | current-build browser capture | `b0f2138a7adef43ded64d2389e57f4d991e44c33fc1debdb571c80f9320270e0` |
| `Screenshot-Doc/admin/install-health.png` | Fresh installation system-health page | current-build browser capture | `70ca307d2ab94317492ad9271fb6f30420e485f8de9c409b8f01f99dcd2967b9` |
| `Screenshot-Doc/admin/install-infrastructure.png` | Fresh installation Workers & Test Framework Runtimes page before targets are added | current-build browser capture | `4ff428260640917f4cd0d015bc127ac17cee84a3724227ab15a931378ff7f084` |
| `Screenshot-Doc/admin/install-transcript.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `6775b6a06f5f962a0538e5b7e01e6fe115198eefe87ff858f2a54cd356316f01` |
| `Screenshot-Doc/admin/install-users.png` | Fresh installation user administration containing only the bootstrap administrator | current-build browser capture | `ec2599cd27c4a6f104890d263c58756de773d1f4ddc9a2a65cbb31cc75177d3a` |
| `Screenshot-Doc/admin/licence.png` | Licence administration with the synthetic documentation licence active | current-build browser capture | `ae09168bcaf43f87a9a4b7974eef8b9c9e84a95b68f52ccd76b7f2e5ba6c8e48` |
| `Screenshot-Doc/admin/network.png` | Network and certificate settings | current-build browser capture | `9baf98ac9a8ed24fcc1cd92598940132de83dd1f231c5cd09cea292f43e7cd09` |
| `report-export-flow.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/report-export-flow.png`; source `report-export-flow.mmd` | generated asset verified against committed Mermaid source | `36d773845459b100be987333ebf63cd267a4def0fe8fc726acd24853419d19ff` |
| `result-intake-flow.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/result-intake-flow.png`; source `result-intake-flow.mmd` | generated asset verified against committed Mermaid source | `fb4c370bc5531605479f77dfe0356df001553a59a033bd9ac258cea870a13945` |
| `Screenshot-Doc/admin/runner-new-ssh.png` | Add execution target form with Agentless SSH selected | current-build browser capture | `cbb3c80a5a7599e88cb28c706fdd659e24736a8e36faf5c51f9aeffae3581204` |
| `Screenshot-Doc/admin/runner-new-worker.png` | Add execution target form with Buildbot worker selected | current-build browser capture | `0836441d7f970c674f27b8545dd0373b24eccdc7231380d6e13712c6a587d2df` |
| `Screenshot-Doc/admin/runtime-new-remote.png` | Runtime registration wizard with a remote Buildbot worker selected | current-build browser capture | `077c058d2c01d3690f4bf1d7d8545e8a5e20e9619464ad1ecbf0adf20bfd03e1` |
| `Screenshot-Doc/admin/secrets.png` | Secret reference administration; values are never displayed | current-build browser capture | `d6ff6854c36ea41ae36027b44bebbf52b3706c19eadee4c730476f89e243ee2f` |
| `signature-flow.png` | generated explanatory asset re-verified against current source; not application chrome — generated asset, not a UI capture; full path `Screenshot-Doc/admin/signature-flow.png`; source `signature-flow.mmd` | generated asset verified against committed Mermaid source | `e0232a734d8651cb45962bbbaa760eda2f9a40cbf71e3641625748084899fec6` |
| `Screenshot-Doc/admin/storage-layout.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `2a6e37c43945e0956c401aa741c0c551b662ff0d32a49efc1e443e643f7af409` |
| `Screenshot-Doc/admin/user-new.png` | User administration with the create-user disclosure open and a synthetic example username | current-build browser capture | `bf4164313634cf8f7e649410f3c8ab5c4b2fba9edec5bb3d4c79562ebd90460b` |
| `Screenshot-Doc/admin/users.png` | User administration with roles, access flags, project access, and account-state controls | current-build browser capture | `41efe4ac8b7ee401190459f29ee37a821edb90ab450300492a0c855a414eb4be` |
| `Screenshot-Doc/admin/worker-install-help.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `07cc0f4524907132b80db3ef3de746e2d62303491b65fef034186a2614a5fb4d` |
| `Screenshot-Doc/admin/worker-installers.png` | Infrastructure page scrolled to the remote worker installer section; the source-tree instance honestly shows the missing release-artifact warning | current-build browser capture | `dbcaf09fb4b2cb0fea9a180b7823893cc3f512d8068601ebbd846b0494d8b825` |
| `Screenshot-Doc/user/dashboard.png` | Arktos Firn dashboard with live tiles, project health, outcome counts, schedules, and charts | current-build browser capture | `0638fab2d021497eef09b8783bc7e3dde603e72707c8993d3fa1a00a59c1f6c7` |
| `Screenshot-Doc/user/discovered-suite-run.png` | Discovered source-item detail and complete Run form, including worker/runtime, browser, parallelism, retry, and timeout controls | current-build browser capture | `65cf59aa47798f1dc765d65f0f52e5f9924a3370aba98d8d6a27da3784e771a5` |
| `Screenshot-Doc/user/execution-detail-failed.png` | Failed execution detail with a genuine test failure and failure evidence | current-build browser capture | `37adf8f15d06b54c180716ad4839a4b0c453d4fcad025bd530a6c9079a574c41` |
| `Screenshot-Doc/user/execution-detail-imported.png` | Imported execution detail showing parser/source provenance, results, artifacts, and state | current-build browser capture | `538f65dde14befb1e2d551597ea8f2a9f2b2455b2d725fc3824cb816e9bbd5d5` |
| `Screenshot-Doc/user/execution-history.png` | Global execution history with filters, origin, state, outcome, and provenance columns | current-build browser capture | `326d1364a8acace8923b2159553812a02f31c9c7c963b55c9c9121b27e5b7d49` |
| `Screenshot-Doc/user/execution-rlabs.png` | Synthetic rendering of a reportingLabs execution report document, not portal chrome | generated report evidence render | `b4d116642c3582c4df17a6e82fd7bd1e18d67969f2f6d81b5230fd6f9a417df2` |
| `Screenshot-Doc/user/import-new.png` | Historical-result import start form | current-build browser capture | `b84200d41d37e28e49b5dc8f02b51a51683041b33a6718ede5bc40f9ab3e72dd` |
| `Screenshot-Doc/user/import-preview-duplicates.png` | Import preview with new, duplicate, and ambiguous candidate decisions before confirmation | current-build browser capture | `e3fc5ef88079d0a95f9b432e23aacfc2a440546ab46b4a851fa317f83ceb2d9a` |
| `Screenshot-Doc/user/login-unsupported.png` | Current sign-in page with no application licence; the unsupported-version notice is informational and the form remains usable | current-build browser capture | `fc292820183220625bd36ead752a02766859b5f3fcbea065d6b20f4d8d2d3a7c` |
| `Screenshot-Doc/user/login.png` | Current split-panel sign-in page with a valid synthetic documentation licence | current-build browser capture | `04ad40acc8f8f8a9a0c6b721a9ca69504b7bf5a4823feeb773b9a32af6524b54` |
| `Screenshot-Doc/user/project-detail.png` | Project dashboard tab with the Arktos Drumlin link card, project navigation tabs, execution metrics, and trend chart | current-build browser capture | `a30bdf9e2315d92b4cacbcb316fb8c6ae23ee254bd81a4555030b3a9b5dea808` |
| `Screenshot-Doc/user/project-inventory.png` | Project inventory tab with framework-aware discovered suites, collections, paths, and item metadata | current-build browser capture | `d2946adc687746715ab5af7102541d28ae466e69dd939e0f1b46a7093eea6cf6` |
| `Screenshot-Doc/user/projects.png` | Project list as a Test Manager, including search, project cards, activity, and creation/edit controls | current-build browser capture | `54b62715fffa38061c4cc7f896e913dbbcc926af18a1d9f35055ed33d0a71e34` |
| `Screenshot-Doc/user/release-detail.png` | Release detail with scope, state, run history, and progress | current-build browser capture | `6be2b6f85458c7680f97e15ba7b5ed2de3b76cc581e64f25cbcf293a1d5eb978` |
| `Screenshot-Doc/user/release-new.png` | Releases tab with the Create release disclosure open | current-build browser capture | `8d39eaf63bba25bbff62fff27288a75eee641fcfe81918f6e8113a30d6983ac7` |
| `Screenshot-Doc/user/schedule-new.png` | Schedules-Executions project tab at the schedule creation controls | current-build browser capture | `15ecee6db47e97ddd88e175024dc2ef26b2a1bfa10ecd4f2c7ad3bf037c8d5d8` |
| `Screenshot-Doc/user/schedules.png` | Schedules-Executions project tab with schedule state and recent executions | current-build browser capture | `ab72048e636aa41bbea54bb7b2e2a3876ebe07e21bdaf7d0d9890f3c34b36c7b` |
| `Screenshot-Doc/user/suite-detail.png` | Native suite detail with immutable launch context, source pin, entries, and run controls | current-build browser capture | `f3f36d4e448f1463e787e9e0f3f6e0760faaf1cf711f563cf8b92d00f7fc6190` |
| `Screenshot-Doc/user/suite-new.png` | Native suite editor with name, description, source binding, and two-panel case selector | current-build browser capture | `637eabe4a289eeb54f949a7d0f2e52c3e4e613c7f1ced7d153aa6b3773623feb` |
| `shots/ad-status-infra-offline.png` | offline infrastructure target | current-build browser capture | `fe654dcfffadbed99dc6a615f1e26f9d066f950ab100fa7ae9a09b82ec14a687` |
| `shots/ad-status-infra-ok.png` | healthy target and runtimes | current-build browser capture | `6a58b8acf47b019d747e07ba658eb865a91253facfa0938b31acb6c9da131567` |
| `shots/ad-status-runtime-missing.png` | missing-dependency runtime state | current-build browser capture | `b62199d94a2b4c51f3d5d9af0f2243fd20bdaf41cf3af014fee019dd8ad055cd` |
| `shots/ad-status-runtime-ready.png` | ready runtime state | current-build browser capture | `dbcaf09fb4b2cb0fea9a180b7823893cc3f512d8068601ebbd846b0494d8b825` |
| `shots/ad-status-systemd-ok.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `9aa2a1c424db60955dd65f6c74a0d1ed7f3e4e9aed3812a498629224d5cc84fc` |
| `shots/ad-status-winsvc-ok.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `a69851019cd3edbf543e6f164df9f7cbc0e42f45803d7234ee036a17b3113d9e` |
| `shots/ad-status-worker-offline.png` | offline worker/target | current-build browser capture | `fe654dcfffadbed99dc6a615f1e26f9d066f950ab100fa7ae9a09b82ec14a687` |
| `shots/ad-status-worker-online.png` | online worker | current-build browser capture | `44d2c3063e2e48ab29928a5d429c43e89a787d203d05949028c0de21fc28c6a4` |
| `shots/ad-upgrade-01-backup.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `2d99640bced52cd58dcb703826f6a34ab700c73a442667b63a23119452164355` |
| `shots/ad-upgrade-02-install.png` | synthetic terminal/report render inside the capture pipeline | generated terminal evidence render | `f5d8b84461d40d818d8101848434ff87ae6d52c8caef6fb92dfdce88032e4716` |
| `shots/ad-upgrade-03-portal.png` | portal after upgrade with existing project | current-build browser capture | `e97dd6d12c185179c67ebc04d2405944a6be22cb039aa850c511b92f3d44c213` |
| `shots/ad28-database.png` | database administration | current-build browser capture | `64c29f97f02d5a8e9468696dec5df081a0b2b4e9431288c617bec29062de2b38` |
| `shots/ad28-infrastructure-capacity.png` | runner capacity controls | current-build browser capture | `ff8be1e3d349229665208678f75c32f31efa61c0b23406264b588e02fc5db5aa` |
| `shots/ad28-sso-providers.png` | SSO provider administration | current-build browser capture | `ef905b59af8dd6eb19753bbc3449be89259dbb752e594f8727bd56dfea052bec` |
| `shots/ad28-storage-s3-advanced.png` | credential reference, path-style addressing, custom CA, scope, and test controls | current-build browser capture | `b0fa52cf9d098b2901af2c037f7824e5e7ad79a6606f3a528420ccdaf3c6fc86` |
| `shots/ad28-storage-s3-form.png` | manual S3-compatible object-storage form filled with synthetic example values | current-build browser capture | `e55725e704c4e30eca970a4ff41c43e78ac42a7107c703409fcc0be9ee208021` |
| `shots/ad28-storage-s3-saved.png` | saved object-storage destination | current-build browser capture | `c2d021f42814591a8d530d76c796cbe5e30e78765ecd499cb53eae9bf31a31e3` |
| `shots/ad28-storage-s3-secret.png` | secret-store row for the synthetic object-storage credential reference | current-build browser capture | `34e7a6df88615966c4a5643591be0cf6159e225889726ded9a6b7d58197a8225` |
| `shots/ad28-storage-s3-test.png` | object-storage validation state | current-build browser capture | `de5e19e3013525690a9d2081fa12c8a9b05f39112cd7c177f0b09296721a7f64` |
| `shots/ad29-operational-logs.png` | seeded Drumlin/current-settings capture | current-build browser capture | `538cb72ecb6deef7ffcca4add6394e95b380f5b1af908549dd9542d61da6f8e3` |
| `shots/ad29-settings-groups.png` | seeded Drumlin/current-settings capture | current-build browser capture | `9e8e5012eae1036faa9a901c8e537b8cd29c856189acaed8f4f884ceebece0f9` |
| `shots/ad29-tm-audit-review-settings.png` | seeded Drumlin/current-settings capture | current-build browser capture | `7b07fba97e2298faa5795014f33afde63e592223838d02443353647ba70461dd` |
| `shots/ad29-tm-module-settings.png` | seeded Drumlin/current-settings capture | current-build browser capture | `2bda943d637988dcfda31fc8656db3830ee9a4e478a2f24cdc04bd46497f2059` |
| `shots/ad29-tm-storage-settings.png` | seeded Drumlin/current-settings capture | current-build browser capture | `01d62ec17f25371f49a3d44e4693579b89a259267aea05bba5818857f1edb6fa` |
| `shots/ad29-validation.png` | seeded Drumlin/current-settings capture | current-build browser capture | `409178e52c1f3001519d5619c04ef895f3009e3ab07d507bcdaced0f2e5294c1` |
| `shots/um-behave-01.png` | discovered Behave inventory | current-build browser capture | `27d217932c1bb08094a6478ddd8b5c9529f437b8a6920a88e1005e536b208dcf` |
| `shots/um-bruno-01.png` | discovered Bruno inventory | current-build browser capture | `e8678c9040a3efd4b5050694a0a53e1791a3b7ea8237f539a13d3d0f6db57d57` |
| `shots/um-first-run-01.png` | browser chrome illustration; no product data | generated visual illustration | `5b9c8168b84073c42f2136aff0b375e013155121257b4a87783eb8b300d72e4e` |
| `shots/um-first-run-02.png` | numbered sign-in step: empty form | current-build browser capture | `04ad40acc8f8f8a9a0c6b721a9ca69504b7bf5a4823feeb773b9a32af6524b54` |
| `shots/um-first-run-03.png` | numbered sign-in step: example username filled | current-build browser capture | `1b331d57de030ba821a524ba2b05ad47ba239d0ed4b1e16cb1143b142034b455` |
| `shots/um-first-run-04.png` | fresh empty disposable installation | current-build browser capture | `b460cd20eddb3dd5a1adee27b84533b5b48c15170fe9c14a8269fc97ef2bb75d` |
| `shots/um-first-run-05.png` | fresh empty disposable installation | current-build browser capture | `b460cd20eddb3dd5a1adee27b84533b5b48c15170fe9c14a8269fc97ef2bb75d` |
| `shots/um-first-run-06.png` | new-project disclosure open with example name | current-build browser capture | `c9cf03e5fcf910d356ee9827c1b2f9c0072ca5e1f6567a3fb0b4790dbf9a3e19` |
| `shots/um-first-run-07.png` | repository binding area | current-build browser capture | `80ae6d865a8b5e1b1223f5e172bbc649665c668e1ab70424d9ebcc603465321a` |
| `shots/um-first-run-08.png` | framework-project form with Jest selected and example root | current-build browser capture | `df3160badfec893693630b319e08836ada1d17c0e07332dd45bbcce73cbc7b09` |
| `shots/um-first-run-09.png` | ready runtime shown during first-run setup | current-build browser capture | `dbcaf09fb4b2cb0fea9a180b7823893cc3f512d8068601ebbd846b0494d8b825` |
| `shots/um-first-run-10.png` | discovered-item run form | current-build browser capture | `65cf59aa47798f1dc765d65f0f52e5f9924a3370aba98d8d6a27da3784e771a5` |
| `shots/um-first-run-11.png` | passed execution detail | current-build browser capture | `9f3ff3f952e51c447b46ad0e1d327f302abd75bdfb33c618171e48213e635868` |
| `shots/um-first-run-12.png` | execution evidence and artifact list | current-build browser capture | `f16f0d02fc5e3ef933a28943bcf87e9e4825bfa3dc557109b6aff591afd78bf6` |
| `shots/um-jest-01.png` | filled Jest framework-project form | current-build browser capture | `09a7fba30a7059ffc6964d5859929e2981936d3b13a6590f4c52f386ec2bc4c1` |
| `shots/um-jest-02.png` | discovered Jest inventory | current-build browser capture | `44cf4b6a98f9bf0469fda0357ae92d1cc258ac07c2e05b848f2065f845455a9d` |
| `shots/um-jest-03.png` | completed Jest execution | current-build browser capture | `1ad6778566ca2578f246e01b6c75ce0eaf40bd9ba78e766b791507b596d9e446` |
| `shots/um-postman-01.png` | discovered Postman inventory | current-build browser capture | `49f7a2c1b4b734c5e66f9d97b270640dc82f908bd670764cbb1beea7df7af5ef` |
| `shots/um-postman-02.png` | completed Postman execution | current-build browser capture | `e3277522680ed4af1ad8eed1ae1cdedab13b2964ad1dbd99e5c7aa9bad6d1c1c` |
| `shots/um-pytest-01.png` | discovered pytest inventory | current-build browser capture | `7c9ef1399aa2f4a5cb0287e5cc3600b18893ad2e4e625e6ad4445d4361177bd6` |
| `shots/um-robot-01.png` | discovered Robot Framework inventory | current-build browser capture | `48d5cf66929b4495bdae039b4b5bd4324bbfe3ed9fd0ecee63e09314a77b72f8` |
| `shots/um28-collection-detail.png` | product collection detail | current-build browser capture | `d87007295842cc042a5950843e7511e5293c510745fc1a6926509d736d4c7d9a` |
| `shots/um28-report-export.png` | report export controls | current-build browser capture | `4d142fe9c5fa661ef6a0015de06ff4172db2efab350396d0834df5d80f0af548` |
| `shots/um28-reports.png` | Firn Reports workspace | current-build browser capture | `3f7c7e68f9a1b66c903409b4237991dff003461b9b70e2ca896fbb225caa7058` |
| `shots/um28-test-tab.png` | unified Test tab | current-build browser capture | `34b4ee90c44f6e16da018ac0920c490af2c39d724c1712cc60c0f0a2bafe11e2` |
| `shots/um29-tm-audit-reviews.png` | seeded Drumlin/current-settings capture | current-build browser capture | `89a54144d9d6a476031f18323dbf559eb9f92ef1caed332e1d299d1a66a56f49` |
| `shots/um29-tm-automation-link.png` | seeded Drumlin/current-settings capture | current-build browser capture | `2dffde331fd04c86a22a2445dc3b6ba2c9f97f041850d12ad0fa05fb9cc3954a` |
| `shots/um29-tm-baselines.png` | seeded Drumlin/current-settings capture | current-build browser capture | `2358c1e25c677d575f26f16bc341735cc7981a9e547767993be3b1b4fb56776f` |
| `shots/um29-tm-execution.png` | seeded Drumlin/current-settings capture | current-build browser capture | `232ee0b14d9059b5b930c1c52acf78d8054191ec1b99c2d6c75c1db4f9e74a29` |
| `shots/um29-tm-home.png` | seeded Drumlin/current-settings capture | current-build browser capture | `2d5e5a412f35d9730348040515617ea3a40588f7af0c4377cdcfecf342285f1d` |
| `shots/um29-tm-plan-add-cases.png` | seeded Drumlin/current-settings capture | current-build browser capture | `388654472e5ba73e72e369774dd9705e0f88108702c6c795834c55c13b740fda` |
| `shots/um29-tm-plan-detail.png` | seeded Drumlin/current-settings capture | current-build browser capture | `d2c86bda1ca0a50fbf7bf9c4c9c625e170696921000dd45400fbb608fe3441b0` |
| `shots/um29-tm-project-overview.png` | seeded Drumlin/current-settings capture | current-build browser capture | `951a95582d40c76ed30d35dfac297f013537e87cd980e1a324bfd9dca3be1150` |
| `shots/um29-tm-project-reports.png` | seeded Drumlin/current-settings capture | current-build browser capture | `24382f8f06c1cb792c8bb04e8739bdf9af9a104ff5b4b0d67293704b575755f9` |
| `shots/um29-tm-projects.png` | seeded Drumlin/current-settings capture | current-build browser capture | `bd75f332ab51d39b53efedcb0221e34d390756c355d4f0478048f5bd89c41277` |
| `shots/um29-tm-requirements.png` | seeded Drumlin/current-settings capture | current-build browser capture | `1a6e05a49bd4a94d71db29bceead280f743265cd28882817ab607cbdd3967758` |
| `shots/um29-tm-settings-signatures.png` | seeded Drumlin/current-settings capture | current-build browser capture | `5aa17188817c35027d2144b6b3c9e977a3a6e4ef39c67b7816c2b3179ade55de` |
| `shots/um29-tm-specification.png` | seeded Drumlin/current-settings capture | current-build browser capture | `43438b92eb3aefa86b32de403de4d313b45ffd39e5085e84e05f94b52035ddcb` |
| `shots/um29-tm-workspace-reports.png` | seeded Drumlin/current-settings capture | current-build browser capture | `edbaefa743605c9c67bafe04fd2f68da63cab7e9e6c38897561dffe714b3d476` |
| `shots/um29-tm-xml-exchange.png` | seeded Drumlin/current-settings capture | current-build browser capture | `13c9ad1beb2b9826de00ad51040a621585c6edbf920f6e426db52ab3b93ce56a` |

**Not captured:** destructive production actions, real customer data,
real secrets, or licensed third-party execution. Confirmation-step
reason controls and destructive dialogs are represented in the current
UI captures where they are part of ordinary pages; no procedure in the
manual depends on a stale screenshot of a destructive action.
