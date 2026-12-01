# Reports export dependency and chart-rendering record (2.8.0)

Date: 2026-12-01
Status: **current implementation record — supersedes the earlier proposal and
the optional Kaleido/Chrome evaluation**

## Owner constraint and final approach

The production export path must include charts out of the box without an
administrator-installed Kaleido, Chrome, Chromium, Playwright browser, or any
runtime browser download. TestOrchestrator therefore keeps the existing Plotly
chart definitions and splits rendering by environment:

- **Interactive UI:** the browser renders the canonical Plotly figure JSON with
  the vendored `plotly.min.js` bundle. This path was already working and is
  unchanged.
- **PDF/DOCX export:** the server rasterizes the same canonical Plotly figure
  JSON with the built-in Pillow-based renderer in
  `testorchestrator/reporting/chart_render.py` and the vendored DejaVu fonts.
  No browser process is launched.
- **XLSX export:** bar and line/scatter figures are recreated as native Excel
  charts from worksheet data where representable. Chart types without a native
  Excel equivalent use the same server-rendered PNG as a fallback.
- **CSV export:** remains data-only by design.

This does not introduce a parallel chart-definition system. The figure JSON is
still produced by `testorchestrator/charts.py` / the report builder from the
same filtered rows used for the tables and CSV. The Pillow renderer is only a
rasterization backend for export.

## Dependency inventory

No dependency was added for chart rasterization. The implementation reuses the
already approved export dependency set:

| Component | Version | Purpose | License/notice handling |
|---|---:|---|---|
| Pillow | 13.0.0 | PNG rasterization and validation/re-encoding | license ships in `3rdparty/licenses/` |
| fpdf2 | 2.9.0 | PDF writer | LGPL-3.0 license and exact corresponding source ship in the installer |
| fonttools | 4.68.0 | fpdf2 font support | license ships |
| python-docx | 1.2.0 | DOCX writer | license ships |
| lxml | 6.1.3 | DOCX XML implementation dependency | licenses ship |
| openpyxl | 3.1.5 | XLSX writer/native charts | license ships |
| et-xmlfile | 2.0.0 | openpyxl XML dependency | license ships |
| DejaVu Sans / Bold | 2.37 | embedded report font | Bitstream Vera license ships |

Plotly remains an existing approved product dependency (`plotly==7.1.0`) and
the browser bundle remains vendored. Kaleido is **not** a required or optional
production dependency. The optional Kaleido wheel payload, installer helper,
and installation guidance were removed because the browser-based rendering
path is no longer part of the supported design.

## Correctness contract

1. `_compute_report` / `figure_json_for_report` produce the same figure
   definitions used by the Reports UI, after applying the selected filters and
   project scope.
2. Immediate PDF/DOCX export calls `render_plotly_pngs` and embeds every
   expected chart. Browser-supplied chart images are ignored and are not part
   of the trust path.
3. Scheduled PDF/DOCX export uses the same renderer in the worker tick; no
   interactive browser exists or is needed.
4. Immediate and scheduled XLSX exports create native workbook charts where
   representable and use keyed server-rendered PNG fallbacks otherwise.
5. If a figure is malformed, unsupported, too large, or cannot be rendered,
   export generation raises an explicit error. Immediate export fails rather
   than returning a chartless file; a scheduled run is marked `failed` with a
   durable error. A chartless fallback does not satisfy acceptance.
6. If the selected scope genuinely has no chartable data, the report contains
   a distinct no-data statement while the canonical table remains
   authoritative.

## Renderer security and robustness properties

- Pure server-side rasterization with Pillow; no HTML renderer, JavaScript
  execution, browser process, network access, CDN, or browser patch surface.
- Bounded input: maximum trace count and points per trace are enforced.
- Text is drawn as pixels, never interpreted as HTML. The figure-sanitization
  helpers remain defense-in-depth for the browser-side Plotly path.
- Output is deterministic for identical figure JSON and bounded in size.
- PNGs are validated as single-frame PNG data, dimension-bounded, decoded and
  re-encoded before embedding in PDF/DOCX/XLSX.
- Supported trace classes are the product's report forms: vertical and
  horizontal bar (including stacked/grouped forms), scatter/line with gaps,
  heatmap, and box plots. Unsupported types fail explicitly rather than being
  silently omitted.
- The renderer is not a pixel-identical clone of plotly.js. It preserves the
  chart type, series values, categories, colors, titles, legends, axes, and
  no-data state needed for report interpretation. Exact browser-pixel parity
  is not the contract; filtered-data correctness is.

## Verification evidence

Focused regression coverage verifies:

- valid deterministic PNG output and semantic series colors;
- horizontal bar, stacked bar, line/scatter gaps, heatmap, box plot, malformed
  input, mixed/unsupported types, and explicit no-data rendering;
- immediate PDF contains three embedded images for the three-chart trends
  report and its audit count matches the canonical scoped CSV rows;
- immediate DOCX/XLSX content, macro-free packaging, native XLSX chart counts,
  heatmap PNG fallback, and canonical row equality across CSV/PDF/DOCX/XLSX;
- scheduled PDF/DOCX complete successfully with embedded chart media;
- a simulated renderer failure marks the scheduled run `failed` and produces
  no partial file;
- System health no longer contains the removed optional chart-rendering
  section;
- Kaleido wheels/installer are absent from both Linux and Windows build
  contracts.

The current focused result is `133 passed` across
`tests/test_report_retention.py`, `tests/test_reports_menu.py`,
`tests/test_report_export_packaging.py`, and
`tests/test_chart_render_hardening.py` on the working tree. Final release
acceptance still requires rerunning these suites against the exact final frozen
artifact.
