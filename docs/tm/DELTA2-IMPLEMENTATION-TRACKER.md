# Delta 2 implementation tracker

Spec: `docs/tm/TestManagement_Specification_Delta_2.md` — version integrity,
result logic and remaining functions. Every requirement is Must. Rows are
executed through `.devin/TestOrchestrator-Task.md` (T28-T43) after the Delta-1
acceptance, rename and static-analysis rows.

| Item | Scope | Task row | Status |
|---|---|---|---|
| VER-01..06 | Version integrity core: locking, copy-on-edit, change notes, deletion rules, requirement locking | T28 | done |
| RES-01..06 | One result definition: sequence numbers, shared semantics, labelling, recount acceptance | T29 | done |
| BLD-01..05 | Build semantics refinements (flags, latest-build definition, explanations) | T30 | done |
| WFL-01..06 | Review workflow completion (transition table, author-approval option, obsolete-revive as new version) | T30 | done |
| VER-10..14 | Version comparison (word-level diffs, step matching, requirements, plan-entry reach) | T31 | done |
| VER-20..27 | Plan version adoption (indicators, preview-confirm, closed-build freeze, re-test flags, auto-adopt) | T32 | done |
| KWV-01..05 | Keywords per version incl. no-change migration | T33 | done |
| REL-01..10 | Test case relations (types, cycle rejection, enforcement, plan-add offers) | T34 | done |
| MON-01..06 | In-app watching of changes | T35 | done |
| TPL-01..06 | Text templates | T36 | done |
| ITG-01..07 | Native issue tracker adapters (Jira, GitHub, GitLab, Redmine, Mantis, Bugzilla, YouTrack) | T37 | done |
| CTR-01..06 | Code repository links | T38 | done |
| ERS-01..06 | External requirement sources | T39 | done |
| BSL-01..07 | Baselines | T40 | done |
| XCH-01..09 | XML exchange | T41 | done |
| PLG-01..08 | Extensions (plugins) | T42 | done |
| §17 + UI-01..06 + G-01..07 | Delta-2 acceptance pass, manuals, changelog | T43 | done |

## Dependency notes

- VER core (T28) precedes comparison (T31), adoption (T32), keywords per
  version (T33), script links (T38) and baselines (T40): all of them depend
  on the locking/version-copy semantics.
- RES (T29) precedes adoption reporting (T32) and baseline result summaries
  (T40): the shared result definitions must exist before new counters are
  added.
- XCH (T41) must come after KWV (T33), REL (T34) and CTR (T38) because the
  XML formats carry per-version keywords, relations and script links.
- ITG (T37) builds on the T16 generic adapter infrastructure; ERS (T39)
  reuses ITG connection/credential handling; CTR (T38) follows ITG-06 rules.
  The vendor adapters are implemented against documented REST shapes and
  exercised with in-process HTTP fakes; no live third-party tracker or
  requirement-source integration existed in the development environment and
  none is claimed.
- PLG (T42) is independent but deliberately late: extension points for
  report kinds, tracker adapters, requirement sources and import/export
  formats are most useful once those surfaces exist. The spec itself flags
  PLG as the riskiest item (in-process trust).
- Out of scope per spec §0: user groups, outbound notifications, custom
  roles/permission editor, direct-database tracker adapters — do not build,
  do not leave stubs.

## Upgrade-safety notes (G-05)

- Existing behaviour must be preserved until a rule is deliberately used:
  version locking only affects edits after upgrade; KWV migration copies
  case-level keywords onto every version so no report changes; RES sequence
  numbers backfill in the closest recoverable recorded-time order, with
  historical `executed_at` values used as the ingestion-time proxy because
  true pre-upgrade ingestion times were never stored. This preserves the
  pre-upgrade latest-result tie order for existing rows; it cannot reconstruct
  the real ingestion order where it differed from source execution time.
  New imported/intake rows keep their source execution timestamp but are
  ordered by their actual ingestion time and sequence.
- RES convergence is deliberately not a promise that every legacy aggregate
  was already correct: screens that previously counted cases rather than the
  required per-platform execution units can show different totals after
  upgrade. The migration itself does not reorder existing rows beyond the
  documented proxy tie-breaks, and current-in-build selection still honours
  the existing manual/automated/worst precedence configuration before the
  recorded-time-plus-sequence ordering rule.
- TM enum storage normalization is representation-only: migration
  `d4f6a8b0c2e1` canonicalizes mixed legacy uppercase, lowercase and
  display-format values to the lowercase enum values used by the schema,
  browser, XML and REST contracts, and applies the same case normalization
  to requirement priorities. It covers every enum-backed TM column, does not
  delete rows, and deliberately leaves unrecognized values untouched rather
  than reclassifying them.
