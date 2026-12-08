# Universal Test Tab — design with open decisions

Status: **design for owner review — no implementation before decisions.**
Owner scope decision 2026-11-30: the Universal Test Tab ships in 2.8.0.

## 1. What already shipped in 2.8.0 (inventory)

Backlog items 48–51 are **already done** in the frozen line:

- Read-only inventory tree (collection → suite → cases) with per-level
  counts, repo badges, per-framework granularity labels, keyboard/ARIA
  treeview, escaped content, single rollup query.
- Stale-member badges (render-time, warn-only, never auto-drop) — item 49.
- Last-result badges from the rollup — item 50.
- Schedule picker fed from the same inventory rows with consistent
  selectability semantics — item 51.

So the Universal Test Tab is **not** greenfield. What remains is the
interaction layer: today the tree is *read-only inventory* — you cannot
do anything with a node except view it. Scheduling exists, but there is
no direct execution, no selection composition, and the tree does not yet
consume the framework-neutral references the collections track creates.

## 2. Remaining scope proposal (the decisions)

### U1. Run-from-tree: which nodes get a run action?

Options:
- (a) Suite-level and collection-level nodes only — mirrors today's
  run-form targets exactly. Smallest, zero new semantics.
- (b) Any node, including single test cases — requires per-framework
  single-case selection support (Katalon can run one case, pytest one
  node id; Cypress file-granularity only — cannot go below spec level).
- (c) Suite/collection + multi-select of cases within one suite.

Recommendation: **(a) for the first slice** — it makes the tree the
single operational entry point without inventing new execution semantics.
(b) is a later slice because the per-framework capability matrix is
genuinely irregular (Cypress cannot select below file level).
Blocks first slice: yes — defines it.

**OWNER DECISION (2026-11-30): (a).**

### U2. Does the tree consume collections-track objects?

Once product-defined collections exist (collections C1), the tree has
two grouping layers that look similar but are different objects: repo
`.tsc` collections (Katalon-file-defined) and product collections.
Options:
- (a) One tree, both kinds present, clearly badged — product collections
  appear as first-class nodes, repo `.tsc` items keep their repo badge.
- (b) Product collections stay out of the tree (they live on project
  pages only).

Recommendation: **(a) with the distinct badges** — the entire point of
the tab is one operational inventory; hiding half the runnable objects
defeats it. The honesty-pattern labeling already exists for app-side
suites. Depends on collections C1 schema, not on C4/C5.
Blocks first slice: no — can land as a follow-up once C1 merges.

**OWNER DECISION (2026-11-30): (a).**

### U3. Multi-framework mixed execution: selection composition

The deeper vision: select arbitrary nodes across frameworks and run them
as one logical operation. Options:
- (a) Never — composition happens only through collections/plans (the
  objects designed for it). The tree stays a browser/launcher.
- (b) Ad-hoc multi-select creating an ephemeral unit run.
- (c) Ad-hoc multi-select that must be saved as a collection first
  (no ephemeral semantics).

Recommendation: **(a)**, consistent with the A2 mixed-framework
rejection rationale — collections are the composition point; ephemeral
multi-framework execution has no coherent runtime or audit story. (c) is
a reasonable middle ground if users ask for it; (b) is not recommended.
Blocks first slice: yes, by exclusion — it keeps the first slice small.

**OWNER DECISION (2026-11-30): (a).**

### U4. Tree performance contract at scale

The rollup query is already single-query. Open question: lazy expansion
(server round-trip per node) vs single payload. For very large repos
(thousands of cases) a single payload may be megabytes. Options:
- (a) Keep single payload, measure, optimize only if evidence demands.
- (b) Design lazy-loading now (complexity: keyboard navigation and aria
  semantics across lazy boundaries).

Recommendation: **(a)** — measure with the largest available real repo;
premature lazy-loading is the accessibility and correctness risk.
Blocks first slice: no — but the measurement belongs in acceptance.

**OWNER DECISION (2026-11-30): (a) — measurement is an acceptance item.**

### U5. Interaction with suite generalization (C4)

When suites become framework-neutral, the tree's suite nodes can contain
non-Katalon members. Display decision: per-member framework badge vs
suite-level framework label. Since mixed-framework suites are rejected
(A2), suite-level labeling is coherent. **No real decision needed —
suite-level framework label, per A2.** Recorded for completeness.

**OWNER CONFIRMED (2026-11-30): no decision needed.**

## 3. Proposed first slice

"Run-from-tree for suite-level and collection-level nodes (U1a), landed
on top of the already-shipped tree, with the action surfacing through
the existing run pipeline (same validations as the run form — the tree
is a launcher, not a new execution path)." Testable with sqlite-only
tests plus one browser test for keyboard interaction and one for the
run action wiring. No schema changes. Explicitly excluded: case-level
runs, multi-select, lazy loading, product-collection nodes (lands after
collections C1 merges).

## 4. Acceptance requirements carried from the backlog

Escape all discovered content; accessible keyboard tree; one rollup
query, no N+1; repo badge honesty; one installed-package live UI cell
in final evidence.
