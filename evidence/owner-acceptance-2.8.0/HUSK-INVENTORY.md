# Owner-instance inventory: seeded husks + verification records (2026-12-01)

Owner batch item 6. Nothing deleted; repair requires owner approval.

## Seeded husks — 9 records

Pre-materialization-fix seeding artifacts (imported 2026-12-01 06:52–06:53
during the original dummy-data seeding, before ingestion materialized parsed
results). All are QUEUED/NONE, no finished_at, zero parsed cases:

| id prefix | job | build | state | outcome |
|---|---|---|---|---|
| abbb3a47 | nightly-ui | 1 | QUEUED | NONE |
| 38add381 | nightly-ui | 2 | QUEUED | NONE |
| e7a6289c | nightly-ui | 3 | QUEUED | NONE |
| c372ff2b | contract-tests | 1 | QUEUED | NONE |
| 62f3dd27 | contract-tests | 2 | QUEUED | NONE |
| 8be7a774 | contract-tests | 3 | QUEUED | NONE |
| ade14a40 | device-farm | 1 | QUEUED | NONE |
| e985bc41 | device-farm | 2 | QUEUED | NONE |
| cc3e50a7 | device-farm | 3 | QUEUED | NONE |

**Report impact: none.** Trend/rollup sources are terminal logical-role
executions; QUEUED is non-terminal, so the husks never enter report rows,
charts or rollups (verified: rollup table contains only the 11 materialized
executions). They are cosmetic noise in the executions list only.

### Repair proposal (owner decision required — no deletion without approval)
1. **Recommended: delete the 9 husk rows.** They carry no parsed data, no
   evidence files, and no user value; they exist only because the seeding
   predated the materialization fix. Deletion is a targeted 9-row removal
   (plus any evidence-less child rows), not a reset or reseed.
2. Alternative: leave them — they are report-inert and visibly marked
   QUEUED/NONE, an honest artifact of the defect that was fixed.
3. Not recommended: re-push repair. Same-identity re-push with real content
   is correctly refused as ambiguous (409) — the identity guard is doing
   its job; overriding it would weaken ingestion integrity semantics.

## Verification records added to the owner instance

| record | origin | purpose |
|---|---|---|
| execution 70c51bc0 (known-input build 1) | known-input validation | report-table↔chart chain check |
| execution 96798650 (backfill-test build 1) | watermark backfill proof | end-to-end rewind verification |
| 9 materialized executions builds 4–6 (nightly-ui/contract-tests/device-farm) | post-fix re-seeding | owner-visible report content |
| ingest token "demo-ingest" | original seeding | lab ingestion |
| rollup watermark rewind + rebuild | repair of the backfill-loss defect | data correctness (no rows deleted) |

## Security note
The demo-ingest token (`to_demoingest01`, ingest scope) and admin credential
are lab-grade on a scratch dev instance; the admin password was rotated
privately and is not in this repository.
