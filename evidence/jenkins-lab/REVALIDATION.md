# Jenkins post-materialization revalidation (2026-12-01)

Owner batch item 1/5: revalidate ingestion end-to-end after the
materialization fix, on the owner instance — transport-only evidence
explicitly insufficient.

## Setup
- Jenkins VM `to-jenkins` (10.97.0.172), same pinned LTS 2.528.3 + plugins as
  the original evidence (hashes in plugin-hashes-sha256.txt)
- jobs evidence-pass/evidence-fail retargeted to the owner instance
  (http://10.97.0.1:8090, project demo-webapp) — configs preserved as
  reval-*-config.xml; current client zipapp re-transferred (14,082 bytes)
- incident honest record: after the VM restart Jenkins would not boot —
  home dir was root-owned because the original lab ran Jenkins as root;
  relaunched the same way. Documented here, not hidden.

## Results — all server-side verified in the owner instance database

| leg | build | verdict | execution state | outcome | parsed cases |
|---|---|---|---|---|---|
| passing build | evidence-pass #4 | "new" | COMPLETED | PASSED | 2 passed (exact junit match) |
| deliberately failing build | evidence-fail #2 | "new" + status-only "recorded" | COMPLETED | FAILED | 1 passed + 1 failed (exact match) |
| duplicate re-push of identical bytes+identity (from the Jenkins workspace) | — | "duplicate", SAME execution id 11d6c8a4 | — | — | no new row |

Key post-materialization facts: executions are COMPLETED with finished_at
from junit timestamps and exact parsed case rows — not QUEUED/NONE husks.
The failing build still pushed in post/always.

## Report rows and chart values (owner instance, days=1, UTC)

Database truth for 2026-12-01: 13 logical runs, 24 passed / 11 failed /
1 skipped cases, pass rate 24/35 = 68.6%.

Rendered-verification chain (Playwright, real browser, admin login):
- report table row: `2026-12-01  13  2  11  0  0  68.6  0.0` — exact match
  (2 passed-outcome runs, 11 failed-outcome runs, 13 total)
- plotly figure JSON (the chart's actual input): pass_rate y=[68.571…]=68.6;
  outcome traces passed=2 failed=11 (total 13)
- rendered SVG: present in all three charts with plotted points/bars/lines;
  zero chart-loading residue; zero JS errors
- screenshot: ../owner-acceptance-2.8.0/chart-verify-trends.png

The duplicate re-push is implicitly proven by the arithmetic itself:
13 runs, not 14.

## Lab teardown
Jenkins VM stopped after evidence preservation. The temporary host-side
ingestion target was terminated in the previous round (confirmed distinct
from the owner instance). The owner instance keeps running per owner order.
