# Report chart export verification — bd110d89

## Exact artifact

- Source commit: `bd110d89932e8efdc997d8a6f84cc724ae4595ab`
- Branch: `feature/2.8.0-backlog`
- Artifact: `dist/testorchestrator-2.8.0rc1-linux-x86_64-frozen-bd110d89.tar.gz`
- Artifact SHA-256: `e0bd08d2cd397d76244705642d7d14dba5bba3a39f62b4a4032547e8fc718817`
- Artifact size: `247492241` bytes
- Build log: `/tmp/bundle-bd110d89.log` (transient host log)
- Verification install: `/home/szefi/to-chart-verify-bd1`
- Install mode: non-root manual verification install; systemd units were staged but not started by systemd. The web and worker processes were started directly with `toctl web` and `toctl worker`.
- HTTPS port: 8445; loopback Waitress port: 18080
- Demo dataset: 221 executions, 1,224 test results, 4 users

## Integration provenance boundary

- Pushed integration head recording this evidence: `4555819d5006a38e78b9e9036d29b8f577ceb07a`
- Verified product-artifact source remains `bd110d89932e8efdc997d8a6f84cc724ae4595ab`.
- These commits are intentionally distinct. No frozen artifact was built from or installed-tested at `4555819d5006a38e78b9e9036d29b8f577ceb07a`; that commit must not be described as artifact-verified by this run.

Commits between the artifact source and the integration head:

| commit | product runtime code | packaging logic/configuration | automated product tests | documentation/evidence | classification |
|---|---:|---:|---:|---:|---|
| `4555819d5006a38e78b9e9036d29b8f577ceb07a` — Document verified report chart export artifact | no | no packaging logic/configuration change; documentation files that would be bundled by a later build did change | no | yes — this metadata, rendering contract, verification ledger, verification scripts/logs/output files | documentation/evidence-only integration commit |

Because packaged documentation content can differ in a future build even when runtime code does not, exact-artifact provenance remains tied to `bd110d89932e8efdc997d8a6f84cc724ae4595ab` and its recorded SHA-256. Final release acceptance still requires rebuilding from the exact final integration commit.

## Dependency/runtime boundary

The artifact inventory contains no Kaleido, no Playwright browser-automation driver, no Playwright browser cache, no Chrome/Chromium browser binary, and no runtime browser download requirement for report export rendering. The only remaining paths with the word `playwright` are product framework/discovery support and the vendored reporting-labs integration module, not export-rendering dependencies.

The frozen controller excludes the optional Python Playwright automation driver explicitly in `packaging/pyinstaller/app.spec`. This reduced the frozen payload from the earlier accidental inclusion of the approximately 135 MiB extracted driver tree.

Packaged font evidence:

- `DejaVuSans.ttf` SHA-256 before sabotage: `7da195a74c55bef988d0d48f9508bd5d849425c1770dba5d7bfc6ce9ed848954`
- Restored SHA-256: identical; see `font-before.sha256` and `font-restored.sha256`
- `DejaVuSans-Bold.ttf` SHA-256: `e6476c1b80502924294eed40894c5b18e06c181444ca953e5334262df9c27724`
- DejaVu license ships beside the fonts.

## Development-tree tests at this commit

- `tests/test_chart_render_hardening.py` + `tests/test_reports_menu.py` + `tests/test_report_export_packaging.py`: **125 passed** in 45.28s
- `tests/test_report_retention.py`: **13 passed** in 5.38s

These are development-test results and are intentionally separate from installed-build results below.

## Installed-build positive results

Immediate exports, using the authenticated frozen HTTPS service:

- Seven populated report types exported successfully: trends, failure-analysis, framework-comparison, utilization, schedule-reliability, failures, audit-compliance.
- PDF/DOCX/XLSX were produced for each type.
- PDF and DOCX chart images decoded as PNG images at 1200×675.
- XLSX contained the expected native BarChart/LineChart representations with no incorrect PNG duplication.
- Machine output: `immediate-run.log` and `immediate/summary.json`; result: 7 reports, 0 failures.
- After the font-restoration restart, the same immediate verification was rerun: `immediate-restored-run.log`; result: 7 reports, 0 failures.

Empty-scope behavior:

- Empty-scope XLSX returned HTTP 200.
- 0 native charts and 3 embedded no-data images, each 1200×675.
- System health returned HTTP 200.
- The obsolete “Scheduled report chart rendering” settings section was absent.
- No Kaleido text was present.
- Machine output: `empty-health-run.log`; result: 0 failures.

Scheduled reports:

- A custom saved report definition with 8 chart sections was created through the UI/API path.
- PDF, DOCX and XLSX schedules were created through the UI/API path.
- The real frozen `toctl worker` generated all three runs with status `complete`.
- PDF contained 8 decoded chart images.
- DOCX contained 8 media images.
- XLSX contained 8 native charts and 0 embedded images (correct because all 8 custom sections were natively representable).
- All three files downloaded through the authenticated endpoint and exactly matched the bytes on disk.
- Machine outputs: `scheduled-analysis-run.log`, `scheduled/summary.json`, `download-run.log`, `scheduled/download-summary.json`; result: 0 failures.
- `scheduled/contact-sheet.png` is a contact sheet of the 8 decoded PDF chart images. Visual inspection found the charts readable and semantically consistent with the report data: stacked outcome bars, pass-rate line, duration line, horizontal failure bars, failure-kind bars, schedule-reliability bars, utilization bar, and framework-comparison stacked bars. Synthetic repeated names in the seeded data explain repeated category labels; they are not renderer duplication.

## Installed-build failure results

The packaged `DejaVuSans.ttf` was moved away deliberately, both web and worker were restarted, and immediate/scheduled behavior was verified.

Immediate charted export (`trends` PDF):

- HTTP 500, plaintext, not generic Flask HTML.
- No PDF bytes returned.
- Body contained `Report chart rendering failed`, `Cause:`, and the missing packaged-font cause.

Immediate chartless resource export (`execution-summary` PDF):

- HTTP 500, plaintext, not generic Flask HTML.
- No PDF bytes returned.
- Body contained `Report export generation failed`, `Cause:`, and the missing packaged-PDF-font cause.

Scheduled reports:

- Three new runs were generated by the real worker and all ended `failed`.
- All three durable error rows contained the missing packaged-font cause.
- None retained a partial file path or file on disk.

Machine output: `failure-run.log` and `failure/failure-summary.json`; result: 0 verification failures.

The exact font was then restored, its SHA-256 matched the pre-sabotage value, web/worker were restarted, and immediate export verification passed again.

## Supported rendering forms and limitations

Supported forms are documented in `docs/reports-export-chart-rendering.md` and `docs/reports-export-dependency-proposal.md`: vertical/horizontal bars, grouped/stacked bars, negative values, per-point colors, line/scatter charts with markers/gaps/dashes, heatmaps including missing cells and Plotly-compatible category orientation, box plots with quartiles/whiskers/outliers, wrapped long labels, bounded output, and distinct no-data images.

This is not a general Plotly replacement. Unsupported or mixed chart types, subplots, secondary axes, pie/histogram and other unsupported product-nonexistent forms fail explicitly rather than being simplified or omitted.

## Remaining release gates

This evidence closes the installed-build verification slice for the report chart export implementation at this artifact. It does **not** release-accept the whole Reporting track or 2.8.0. Remaining gates include the report-filter mismatch, collection/evidence failures, Chromium/Firefox installed-package verification, integration of the remaining 2.8.0 tracks, and final exact-integration-commit artifact acceptance.
