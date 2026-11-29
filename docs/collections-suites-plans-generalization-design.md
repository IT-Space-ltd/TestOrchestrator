# Design: product-defined collections, suite generalization, plan polymorphism

Status: **design for owner review — no code or schema changes yet.**
Covers backlog items 1–4 (the deferred Unified-Test-tab epic family).
Implementation must not start before owner review; schema changes beyond
what is proposed here require explicit approval.

## 1. Current state (as built)

### 1.1 Repository collections (Katalon `.tsc` files)

A Katalon test suite collection is discovered from the repository as a
`DiscoveredItem` with `kind="collection"`, `members_json` listing member
suite paths, and a `runmode:SEQUENTIAL|PARALLEL` tag. Execution today is a
**single KRE invocation** — Katalon Runtime Engine itself interprets the
collection file and runs member suites inside one execution process.
Consequences:

- The product sees one execution, one result stream, one capacity slot.
- Parallelism inside the collection is Katalon's business; the product's
  capacity model (`license_slots`, runtime parallel caps, runner ceilings)
  cannot see or limit it.
- Non-Katalon frameworks have no equivalent at all.

### 1.2 App-side suites (`Suite`/`SuiteEntry`)

Portal-authored suites are Katalon-shaped: `SuiteEntry.case_ref` is a
repo-relative path string with no framework identity. They are versioned
(`version`, `content_hash`), can be imported/read-only, and are valid
schedule/plan targets. Nothing ties them to a framework, so they cannot
reference Cypress specs, pytest node ids, or any non-Katalon discovery.

### 1.3 Plans (`Plan`/`PlanEntry`)

`PlanEntry.suite_id` references app-side suites only — therefore
Katalon-only. `Plan.parallelism` exists (default 1 = sequential), and
`queue_plan_executions` creates one execution per entry under a shared
`plan_run_id`. All entries are queued at once; actual concurrency is
whatever the capacity pipeline admits, so `parallelism` is not a hard
sequencing/parallelism control today. Releases can bind a plan
(`Release.plan_id`).

### 1.4 Dispatch units machinery

`create_unit_run` already implements the fan-out pattern this epic needs:
one durable parent execution plus N unit children, each dispatching
independently through the normal capacity pipeline, with parent-side
aggregation (`aggregate_parent_runs`) and cancellation propagation.
The partitioned-run use case (Cypress shards, Playwright shards) proves
the machinery end-to-end.

## 2. Design goals and non-goals

Goals:

1. Product-defined collections as first-class, framework-neutral targets
   with explicit per-member capacity semantics.
2. App-side suites generalized so entries can reference discovered items
   of any framework without breaking existing Katalon suites.
3. Plan entries polymorphic over suites **and** collections.
4. One documented winner for parallelism semantics (`Plan.parallelism`
   vs collection run mode) — no silent contradiction.

Non-goals (explicitly out of scope):

- Changing how repo-discovered Katalon `.tsc` executions work. They stay
  single-KRE-invocation; a repo collection is not the same object as a
  product-defined collection. The UI must never conflate them.
- Cross-project collections/suites. Membership stays project-scoped.
- Nested collections (collections containing collections) — explicitly
  rejected in v1 to keep fan-out depth 1 and capacity math auditable.

## 3. Product-defined collections (item 1)

### 3.1 Schema (proposed, additive)

```
collections
  id, project_id (FK), name, description,
  run_mode  TEXT NOT NULL DEFAULT 'sequential'   -- sequential|parallel
  version   INTEGER NOT NULL DEFAULT 1           -- same versioning model as Suite
  content_hash TEXT NOT NULL DEFAULT ''
  created_at, created_by

collection_entries
  id, collection_id (FK), order,
  target_kind  TEXT NOT NULL          -- 'suite' | 'repo_item'
  suite_id     TEXT NULL FK suites.id          -- when target_kind='suite'
  repo_item_id TEXT NULL FK discovered_items.id -- when target_kind='repo_item'
  config_json  TEXT NOT NULL DEFAULT '{}'      -- per-member overrides (profile, browser…)
  enabled      BOOLEAN NOT NULL DEFAULT TRUE
```

Constraints/invariants:

- Exactly one of `suite_id`/`repo_item_id` is set per entry — enforced in
  application validation and documented; a CHECK constraint is portable
  across SQLite/PostgreSQL and should be included in the migration.
- `repo_item` members must be `kind IN ('suite')` and selectable at
  validation time; staleness afterwards is warn-only, never auto-dropped
  (consistent with item 49 / backlog item 5 pending policy).
- Repo items belonging to a different project are rejected at save time.
- Versioning mirrors `Suite`: edits create a new version row so in-flight
  executions referencing a version stay reproducible. **Open question for
  owner:** reuse the exact suite versioning pattern (version rows in the
  same table) or a simpler snapshot-at-dispatch-only model — see §7.

### 3.2 Execution semantics

A collection run is a **unit run**: one parent execution, one child per
enabled member, built by reusing `create_unit_run` — not a new parallel
machinery.

- **Sequential mode:** children are created in order but the pipeline is
  the scheduler's; sequential semantics are enforced by a dependency rule,
  not by queue timing: child *i+1* is created/placed only after child *i*
  reaches a terminal state. Implementation options: (a) the parent
  execution's collector tick creates the next child (simplest, uses the
  existing worker tick); (b) a `depends_on` field consumed by the
  dispatcher. Option (a) is recommended — no dispatcher hot-path change.
- **Parallel mode:** all children are created at once and dispatch
  independently — identical to today's partitioned runs.
- **Capacity semantics:** each member child consumes capacity exactly like
  a standalone run of that target (license slot, runner ceiling, runtime
  parallel cap). **Partial start (backlog requirement):** children the
  capacity pipeline cannot place remain QUEUED — the run is never failed
  for lack of capacity. When capacity exhaustion persists past a
  configurable bound, exactly one operational-log/audit message is emitted
  on the parent execution ("capacity exhausted — N of M members still
  queued"), not one per tick.
- **Timeout wording:** the collection timeout applies to the parent wall
  clock; member timeouts are per-child and configured per entry or
  inherited from the collection default. Manual wording must be explicit
  that the parent timeout can cancel still-queued members.
- **Overlap:** overlap policy applies to the collection as a whole (a
  second collection run does not start while the parent's previous run is
  active), never per member.
- **Aggregation:** parent outcome = existing `aggregate_parent_runs`
  rules. Cancellation propagates to children as in partitioned runs.
- **Failure policy:** per-collection `stop_on_failure` flag (sequential
  mode only): a failed member skips not-yet-started members, which are
  recorded as skipped, never silently dropped.

### 3.3 UI/manual surface

- Collections live on the project page next to suites: list, create,
  edit, duplicate, delete, run-now, and the same picker widget already
  used by suites/schedules.
- The picker offers repo suites (any framework, see §4) and app-side
  suites — never collections (no nesting).
- The Test tab tree is unchanged: repo `.tsc` collections remain
  repository items. Product-defined collections appear in a separate
  "product" group in pickers, clearly labeled — same honesty pattern as
  "app-side suite" labels today.

## 4. Suite generalization (item 2)

### 4.1 Schema (proposed, additive with backfill)

```
suites.framework            TEXT NOT NULL DEFAULT 'katalon'   -- backfill existing rows
suites.framework_project_id TEXT NULL FK framework_projects.id
suite_entries.item_id       TEXT NULL FK discovered_items.id  -- new reference style
```

Migration correctness requirements (backlog item 2 risk note):

- Every existing suite backfills to `framework='katalon'`,
  `framework_project_id=NULL`; every existing entry keeps `case_ref` as
  the authoritative reference. Zero behavior change for existing rows.
- Upgrade test on a copy of a real-shape database: every existing
  schedule/plan resolves identically post-migration — same audit pattern
  as ISS-025. This must be demonstrated, not asserted.
- Downgrade drops the new columns; rows created post-upgrade with
  non-Katalon members are documented as lost on downgrade (same honest
  downgrade wording as report definitions).

### 4.2 Reference semantics

- An entry has either `case_ref` (legacy Katalon path) or `item_id`
  (framework-neutral discovered item) — never both; same CHECK-constraint
  pattern as collection entries.
- `item_id` references must satisfy at save time: item belongs to the
  suite's project, `kind` compatible with the framework's selectable
  granularity, `selectable` true. Post-save staleness is warn-only.
- Mixed-framework suites are **rejected**: `Suite.framework` is single,
  all members must belong to that framework's inventory. Rationale:
  one suite executes under one runtime kind; a mixed suite has no
  coherent runtime answer. This is a product decision point — flagged
  for owner confirmation because it constrains future use cases.
- Execution: a generalized suite run resolves member items at snapshot
  time into the framework's native selection format (pytest node ids,
  Cypress spec paths, …) using the same per-framework selection snapshot
  shape already used by direct discovered-item runs. Katalon suites keep
  the existing path-based behavior exactly.

## 5. Plan polymorphism (item 3)

```
plan_entries.collection_id  TEXT NULL FK collections.id   -- additive
```

- Exactly one of `suite_id`/`collection_id` per entry (CHECK).
- A collection member of a plan fans out as in §3 — meaning a plan run
  can produce a tree two levels deep (plan entry → collection parent →
  member children). Aggregation rolls up bottom-up: collection parent
  outcome first, then plan-level aggregation over entry outcomes. The
  reporting layer's plan/suite/collection target report already separates
  these identities and must not conflate them.
- `plan_run_id` grouping already handles arbitrary entry counts; no
  change needed there.
- Depth is bounded: collections cannot contain collections, so plan fan-out
  depth is capped at 2. This is the main reason nesting is rejected in v1.

## 6. Single source of truth for parallelism (item 4)

Contradiction today: `Plan.parallelism` vs a member collection's run mode.

**Proposed rule (owner decision required):**

- The **collection's own run mode always wins inside the collection.**
  `Plan.parallelism` governs only the ordering of plan *entries* relative
  to each other, never the internal fan-out of any entry.
- Consequently `Plan.parallelism` needs real semantics (it is currently
  cosmetic — everything is queued at once): sequential plans start entry
  *i+1* only after entry *i* is terminal; parallel plans queue everything
  immediately. Same implementation pattern as sequential collections.
- Migration/validation pass: existing plans keep running — entries were
  already all-queued, so making `parallelism=1` (the default) actually
  sequential **changes run semantics for existing plans**. Owner-facing
  wording and an explicit migration decision are required: either
  backfill existing plans to `parallelism=0`/"parallel" (preserving
  current behavior, recommended) or accept the semantic change with
  release-note disclosure. This is the riskiest product decision in the
  epic and is called out separately for that reason.

## 7. Open questions for the owner

1. Collection versioning: full suite-style version rows, or
   snapshot-at-dispatch only? (Suite-style is consistent but heavier;
   snapshot-only is simpler and still reproducible because dispatch
   already freezes member resolution into the execution snapshot.)
2. Mixed-framework suites: rejected as proposed, or allowed with
   per-member runtime resolution? Rejection is strongly recommended.
3. `Plan.parallelism` migration: backfill existing plans to parallel
   (behavior-preserving) vs keep value 1 and disclose the semantic change.
4. Capacity-exhaustion message bound: what duration of unplaceable
   members triggers the single warning (proposal: one member-timeout
   period, default 1 hour)?
5. Should product-defined collections be valid schedule targets in the
   first slice, or run-now only until semantics settle? (Recommendation:
   yes to schedules — the machinery is identical — but the UI must label
   them distinctly from repo `.tsc` collections.)

## 8. Test/verification plan (for the implementation phase)

- Migration upgrade/downgrade on SQLite with pre-existing suites/plans/
  schedules — resolution identity proof per ISS-025 pattern.
- Sequential collection: ordering proof, stop-on-failure skipping,
  parent timeout canceling queued members.
- Parallel collection: capacity ceiling proof — members queue instead of
  overcommitting license slots/runtime caps; single exhaustion message.
- Cross-framework suite: pytest-node-id and Cypress-spec member suites
  execute through the native selection path; mixed-framework rejection.
- Plan polymorphism: two-level fan-out aggregation; cancellation
  propagation through both levels; reporting target identity unchanged.
- PostgreSQL: CHECK constraints and FK behavior verified in the live
  PostgreSQL verification environment when it exists (blocked separately).
- No live-cell claims without the acceptance matrix pass the backlog
  requires for dispatch-hot-path changes.
