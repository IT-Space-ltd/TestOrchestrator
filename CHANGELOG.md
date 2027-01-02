# Changelog

## [2.9.0] — unreleased

### Added
- **Arktos Drumlin test-management module.** Manual and hybrid test
  management is a second product module with its own workspace, switching
  through a persistent workspace switch.
  - **Projects, specification and requirement data.**
    - Projects with membership, visibility, lifecycle, immutable short codes
      and a fixed role/permission matrix (Test Manager, Test Designer, Tester,
      Viewer). Per-project feature switches (requirements, prioritization,
      automation support, platforms, custom fields, assignments, issue
      tracker, inventory) hide areas without deleting data.
    - Specification: nestable suite tree with unlimited depth; test cases
      with immutable identifiers, ordered steps, preconditions/postconditions
      and immutable versioning; a configurable review workflow (Draft →
      review → Approved/Rework, with obsolete-guarded planning); bulk
      operations on selected cases; portable-Markdown rich text with
      server-side sanitised rendering.
    - Requirements organized in document-like requirement specifications
      with nested groups, typed relations and revisioned coverage links.
    - Keywords with rename/merge, platforms with execution-unit semantics,
      custom fields in ten types with validation and visibility rules
      (including execution-time editing), and a test-environment inventory.
  - **Planning and manual execution.**
    - Planning: test plans with lifecycle; builds with open/closed state, an
      independent active flag and result carry-forward; milestones with
      computed reached/on-track/at-risk/missed states; importance×urgency
      prioritization with configurable class limits; per-plan access
      restriction and role overrides.
    - Manual execution: build/platform-scoped execution view with suite
      rollups and counter bars, a keyboard-operable run panel with rich
      actual-result editing and direct multi-file execution or step evidence
      upload, immutable result records with corrections and
      grace periods, bulk result entry, and assignments with due dates and
      workload overview.
    - Execution progress summaries use server-rendered proportional status
      charts with complete color, count and percentage legends on plan,
      execution and report pages, remaining accessible and print-safe
      without client-side charting.
  - **Reports, content exchange and programmatic access.**
    - Reports: the built-in report set (plan status, case overview, requirements
      coverage, traceability matrix, time summary, milestones, grouped and
      configurable query metrics with saved filter sets, automation coverage,
      release readiness, issue links) with CSV export and print support; a
      charts report with server-rendered PNG downloads; optional Home-page
      tester and plan widgets.
    - Copying: a copy engine for cases, suites, requirements and plans within
      and across projects — mandatory dry-run preview, origin references,
      dependency matching, three plan-content modes, background jobs with
      cancellation, copy reports and searchable copy history.
    - Attachments on suites, cases, steps, requirements, plans, builds and
      executions with type/size validation and evidence retention; storage on
      local, mounted or S3-compatible destinations with resumable
      checksum-verified migration, outage-safe deletion and health-panel
      visibility.
    - Document generation: specification documents and branded report
      exports in the full output formats (browser, Office, PDF, mailable),
      with worker-backed generation of large artifacts.
    - Import/export: CSV round-trip with preview-confirm and atomic apply,
      doubling as the downloadable spreadsheet template.
    - Search: global case search with the full combinable criterion set —
      text, status, importance, type, owner, keywords, requirement, relations,
      custom-field values and copy origin — plus personal and project-shared
      saved filters.
    - REST API with self-service expiring tokens, stable external result
      intake, generated OpenAPI documentation and mandatory-dry-run copying.

- **Cross-project Arktos Drumlin reports.** The Drumlin sidebar now has a
  project-independent **Reports** entry. Its cross-project overview combines
  only projects and plans visible to the signed-in user, with search,
  lifecycle and archived-project filters, portfolio content and execution
  activity, a print-safe result-distribution chart, and direct links into
  each project's reports. The same permission-scoped rows can be printed or
  exported through the document formats used by project reports, and exports
  are audited.

- **Rich test-management authoring.** Requirement, test-case and execution text entry
  uses one portable-Markdown editing system.
  - **Rich requirement authoring:** requirement and requirement-specification
    forms now use aligned sectioned layouts and a vendored offline rich Markdown
    editor with formatting, lists, tables, links, compact template insertion and
    permission-checked attached-image embedding. Markdown remains the portable
    stored format and is sanitised during server-side rendering; the plain
    textarea remains available without JavaScript. Requirement specifications
    also gain optional acceptance criteria shown in detail, tree and printable
    document views and carried through the REST API, copying, baselines, XML
    exchange and requirement-copy filtering. External requirement-source forms
    use the same aligned form layout.
  - **Rich test-case authoring:** test-case create/edit forms now use a wide
    grouped layout with browser-based rich editors for the objective,
    preconditions, postconditions and every step, storing portable Markdown
    with formatting, links, tables and attached images. Step action and
    expected-result editors sit side by side with add, remove, reorder and
    duplicate controls, while bulk paste remains available in a separate
    collapsible panel. Validation errors preserve submitted content, reordered
    draft steps keep their attachment ownership, and step attachments embedded
    in copied immutable versions are duplicated onto the new steps so executed
    history remains unchanged.
  - **Unified rich editing across test management:** execution-step actual
    results, project and plan descriptions, suite details, build and milestone
    descriptions, quick case creation and reusable text templates now use the
    same offline rich editor as case and requirement authoring. Existing
    Markdown content needs no migration; execution screenshots chosen in the
    editor are attached as step evidence and embedded through permission-checked
    attachment references, while multi-file evidence upload remains available.
    The last-result CSV now preserves per-step actual results in portable
    Markdown.

- **Versioned test content and lifecycle control.** Version integrity, workflow,
  comparison, adoption and keyword semantics are consistent across browser and API
  surfaces.
  - **Version integrity hardening:** executed test-case versions and exactly
    coverage-linked requirement versions are content-locked. Editing locked
    content creates an audited copy version with a mandatory change note,
    version numbers are never reused, and eligible newest versions can be
    deleted in the browser UI or REST API. Keywords, attachments, custom-field
    values, review comments and workflow status remain independently editable
    and audited.
  - **Review workflow completion:** test-case workflow transitions
    now follow the documented workflow state/actor table in browser, bulk and REST API
    paths. Projects can require review before planning and can prevent authors
    from approving their own version; approved-version edits then copy to a
    new Draft even without results. Transitions carry optional version-attached
    comments and audit entries, Obsolete cases revive as new Draft versions,
    and plan addition/API result intake enforce the same state eligibility.
  - **Version comparison:** case and requirement history pages provide
    read-only comparisons for any two versions with word-level inline
    highlights. Case comparisons cover the versioned fields, keywords,
    visible custom-field values and change notes, and match steps as added,
    removed, changed or moved; requirement comparisons cover their versioned
    fields. The two-column view switches to a unified view in one click, plan
    entries link pinned versions to the newest version, and the same comparison
    is exposed through the REST API and OpenAPI document.
  - **Plan version adoption:** plans, plan lists and execution screens
    now flag entries whose pinned case version has a newer eligible successor,
    including a per-plan count and a plan-health list for obsolete pins. Users
    with the new adoption permission can update one entry, a selection, a suite
    or all outdated entries through a mandatory preview that links every
    old/new version comparison before confirmation. Adoption preserves
    assignments and immutable results, keeps closed builds frozen, marks
    open-build results recorded against earlier pins as needing re-test in
    release-readiness figures, and writes one audited operation per run. The
    audit operation references a durable adoption-run record that lists every
    changed entry regardless of plan size. Plans can also opt into automatic
    adoption of newly approved versions, off by default; the same indicators,
    preview/confirm adoption operation and plan option are exposed through the
    REST API and OpenAPI document.
  - **Keywords per version:** test-case keywords now belong to the
    exact case version. New versions inherit their source version's keywords,
    upgrades copy every existing case-level assignment onto every existing
    version so keyword reports do not change, and specification/search,
    plan/execution filters, reports, document exports, version comparison,
    CSV round-trips, copying and the REST API all use the pinned or newest
    version appropriate to the surface. Keyword retagging remains allowed on
    content-locked versions and is audited; the REST API also exposes exact
    version keyword replacement.

- **Execution and build semantics.** Result ordering and build activity have one
  documented meaning across execution, planning and reporting surfaces.
  - **One shared execution-result definition:** execution records carry an
    immutable ingestion timestamp and strictly increasing sequence number.
    Current, latest-overall and history semantics now use the same recorded-
    time-then-sequence ordering across execution screens, plans, dashboards,
    reports, exports, the REST API and Link Bridge figures. Reports label the
    counting definition they use, imported results retain their source
    execution timestamp without jumping ahead of later-ingested records, and
    administrator-only result deletion is audited and immediately recalculates
    all figures.
  - **Build semantics:** reports include inactive builds unless the
    new filter-out control is selected, execution pickers hide inactive
    builds, and automated-intake target pickers offer only active open builds.
    “Latest build” consistently means the most recently created active build
    across plans, dashboards, widgets, milestones, requirement coverage and
    reports. Plan build tables explain Open/Closed separately from
    Active/Inactive, and browser or REST flag changes are audited with
    before/after values.

- **Test case relations:** cases can be linked in either direction
  as related-to, depends-on/required-by, blocks/blocked-by or
  duplicate-of/has-duplicate, with same-project, duplicate and dependency
  cycle validation. Case pages show both directions with obsolete markers,
  execution screens show dependency results by build and platform, and a
  project option can enforce Passed dependencies with an audited manager
  override comment. Plan addition offers dependencies for individual
  selection; copying, CSV import/export, search and the REST API carry or
  filter the relation graph, and deleting a case removes its relations.

- **Watching and reusable text templates.** Users can follow object changes and reuse
  governed rich-text content.
  - **In-app watching:** users with view rights can watch test cases,
    requirements and requirement specifications from their detail pages.
    New versions, workflow/status changes, traceability link and coverage
    changes, review comments, case relations and removals produce a personal
    in-app feed — never outbound mail — with newest-first filtering, unread
    counts in navigation and on the Arktos Drumlin home page, and individual/bulk
    read marks. An off-by-default account preference automatically watches created
    or owned objects; feed visibility follows current project rights, entries
    have configurable 90-day default retention cleaned by the worker, each
    user is capped at 1,000 watches, and the watch/feed/preference/retention
    surface is available through the REST API and OpenAPI document.
  - **Text templates:** reusable rich-text templates cover the nine
    case, step, requirement, plan, build and execution-note target fields in
    global, project and personal scopes. One default per field and scope owner
    is enforced, personal defaults override project defaults and project
    defaults override global defaults; new-object fields are pre-filled and
    editors gain a keyboard-operable insert-at-cursor or confirmed-replace
    control. Project code, date, user and existing-object identifier
    placeholders resolve server-side on insertion, content is sanitised like
    other rich text, later template edits never rewrite inserted text, project
    templates can be copied with copy preview/report reuse semantics, and the
    scoped template surface is available through the REST API and OpenAPI
    document.

- **Automation and external integrations.** Drumlin connects manual and automated
  execution with external issue, repository and requirement systems.
  - **Drumlin-triggered automated runs.** When explicitly enabled on a project
    link, a linked Drumlin test plan can start its linked Firn test plan through
    the unchanged orchestration queue. The action requires execution permission
    on both sides, records cross-module provenance and audit/link history, and
    automated results return through the configured result-intake path.
    Permanent integration coverage now exercises Drumlin manual evidence,
    controller-local and SSH-mediated Firn execution, and the cross-module
    trigger/result round trip.
  - **Link Bridge:** reversible links between Arktos Drumlin and Arktos
    Firn projects with typed object links, permission-aware panels,
    link health, automated result intake with precedence rules and evidence
    provenance, and automation coverage plus release readiness
    reporting.
  - **Issue tracker integration:** administrator-managed reusable tracker
    connections for link-only/generic REST trackers and native Jira Cloud/Data
    Center, GitHub Issues, GitLab Issues, Redmine, MantisBT, Bugzilla and
    YouTrack adapters. Adapter capabilities are disclosed and unsupported
    operations degrade to link-only behavior. Projects can map tracker project,
    issue type and custom fields with a pre-save test call; issue creation from
    failed/blocked executions pre-fills execution evidence, status
    synchronization uses the worker scheduler with caching, backoff and
    rate-limit handling, and outbound calls use credential-store references,
    TLS verification, timeouts and private-target refusal by default.
  - **Code repository links:** administrators define reusable GitHub,
    GitLab, Bitbucket and generic Git-web repository connections that can
    reuse existing Arktos Firn repository bindings and their credential-store
    references without ever exposing secret material; test managers bind
    connections to projects. Test-case versions carry script links
    (connection, path, branch/tag/commit) that are rendered as repository
    file URLs on the case page, support an on-demand existence check using
    the shared credential, TLS and private-target rules, and automated cases can
    reference Firn-discovered items through the link layer. Script links are
    copied to new versions — including locked-version copy-on-edit with
    change notes — carried through CSV import/export, project copying with
    automation-link reconnection, and the REST API and OpenAPI document.
  - **External requirement sources:** administrators define reusable
    Jira, GitHub Issues, GitLab Issues, Redmine and generic HTTP/JSON
    requirement-source connections using credential-store references and
    the shared TLS and private-target rules; test managers bind them to requirement
    specifications with queries and field mappings. One-way synchronization
    starts with a mandatory preview/confirm step before unattended operation,
    logs per-item create/change/obsolete/unchanged/error outcomes, applies
    confirmed changes atomically, invalidates stale previews after
    source-configuration changes, fails oversize truncated result sets safely
    and can run through the worker scheduler. Changed remote items create
    requirement versions with automatic change notes while links, keywords,
    custom fields and ownership stay local; closed or removed items become
    Obsolete and are never deleted. Imported requirements are
    source-mastered: local content edits and deletion are blocked, external
    source links are visible in the UI and API, and operations are audited.

- **Immutable baselines:** specification and test-plan snapshots
  capture the complete frozen state (case/requirement versions with steps
  and links, plan entries with pinned versions, platforms, builds, results,
  assignments and coverage) as compressed canonical JSON with SHA-256
  checksums that are verified on every read. Baselines can be compared
  against each other or the current project state with field-level change
  rows, version-transition details and added/removed-object detection;
  comparisons export through the existing HTML, PDF-print, CSV, XLSX,
  DOCX and mailable-HTML document builders. Case and requirement versions
  referenced by a baseline are locked against deletion, and automatic plan
  baselines can be captured on build close and plan completion through a
  per-project option. Baseline payloads use the configurable storage
  backends (database or object destinations, migration included), while
  baseline management and structured comparisons are available through
  the REST API with OpenAPI documentation.

- **XML exchange:** projects can be exported as schema-versioned
  XML for specification, requirements, plans, results or complete project
  content, including versions, per-version keywords, relations, script
  links, assignments and results. Attachments can be embedded as base64,
  packed into a zip archive with checksums, or omitted. Imports use a
  mandatory two-phase preview/confirmation flow with atomic application,
  regenerated identifiers, conflict policies, result matching and detailed
  reports. Project-scoped mapping profiles transform restricted foreign
  case, requirement and result XML shapes without executing arbitrary
  XPath. XML parsing is schema-validated and hardened against document
  type definitions, entity expansion, excessive size/depth/element counts
  and unsafe zip members; browser and token REST surfaces expose exports,
  import sessions, the published XSD and mapping profiles with OpenAPI
  documentation.

- **Extensions:** server-installed Python extension packages can
  contribute report kinds, issue tracker and requirement-source adapters,
  import/export formats, read-only case/requirement/plan/execution panels
  and after-save/after-result observers through the documented service
  interface. Administrators manage compatibility, restartless enablement,
  settings and credential references in an audited Extensions settings page;
  extension faults are isolated, shown in the entry and automatically disable
  the package at a configurable threshold. Extension reports participate in
  generated-document exports, persisted extension tracker types degrade to
  unavailable instead of breaking existing pages when a package is disabled,
  extension assets are served from the package at the product origin without
  inline script, unsigned packages are labelled, and a minimal installable
  example ships under `examples/`.

- **Structured audit and operational evidence.** Audit and operational records are
  structured, tamper-evident, retained under explicit policy and written in plain
  language.
  - **Structured installation audit records.** Audit entries now carry a
    gap-free sequence number, stable actor identity snapshot, fixed event
    catalogue code, object/project correlation, outcome, source and request,
    session or API-token identifiers. Changed-field old/new values are retained
    without truncation, with oversize values linked by hash and secret-shaped
    values redacted. Object mutations made through older audit entry points are
    correlated with their stable object identity, project lineage and scalar
    old/new changes from the same database transaction; compare-and-set
    execution/schedule transitions and composite case, requirement, membership,
    report, ingestion, runtime-credential, cancellation, execution-queueing,
    network-configuration, database-target and storage/evidence-cleanup writes
    keep their audit rows atomic with the business change. Deletions,
    corrections, workflow transitions, membership, module and configuration
    changes, local-account creation and administrator password resets,
    API-token creation/revocation, webhook creation, enablement and
    deletion, credential-scope updates and deletion, controlled service-restart
    requests, per-user workspace-access settings, retention actions,
    baseline deletion and administrator overrides now require a reason of at
    least ten characters. Administrators can extend but never reduce that
    mandatory list in Audit settings. User creation and password-reset forms
    use the shared audited confirmation step. Pre-upgrade entries remain
    unchanged and are visibly marked "legacy, pre-chain" in the audit page
    and exports. Administrator audit reads, the event catalogue, reason
    policies and lawful-erasure pseudonymisation are also available through
    the REST API and OpenAPI document. Legacy automation API and ingestion
    audit rows record the token id and, for user-owned tokens, the owning
    individual; the administrator manual documents the stable catalogue codes
    and fixed reason baseline.
  - **Tamper-evident audit integrity chain.** Every new audit record is
    hash-chained with SHA-256 over its canonical content plus the previous
    record's hash, starting from a documented chain-start record that seals
    the complete pre-upgrade legacy range with its own content hash. Seals
    capturing the last chained sequence, hash, timestamp and record count are
    written daily and on demand into the database and, when an administrator
    configures one, an external file anchor; the health page honestly reports
    when external anchoring is not configured. Database triggers reject updates
    and direct deletion of audit rows on both SQLite and PostgreSQL; the sole
    removal route is the verified archive retention procedure. A
    verification engine recomputes the chain and checks seals on a daily
    schedule, on demand, and automatically after every restore or upgrade —
    always in the background without blocking the interface — and reports
    either a verified chain or the exact first failing sequence with the
    failure nature, raising a critical operational-log alarm on failure.
    Restores continue the chain with a restore event followed by automatic
    verification, the audit clock never moves backwards (anomalies are
    recorded as audit events), and every audit export records its own file
    hash plus the current integrity status in the trail. Administrators can
    configure anchoring, trigger seals and verifications, and inspect chain
    health from Audit settings and the health page; identical integrity
    status, seal and verification endpoints with the same permissions are
    exposed through the REST API and OpenAPI document.
  - **Tamper-evident operational evidence log.** Operational entries now carry
    stable sequence-backed event ids, product instance/version identity, fixed
    event codes, outcome, actor and request correlation, and bounded messages
    with truncation markers and full-text hashes. Authentication, configuration,
    storage, audit-system and critical entries form per-category SHA-256 chains
    beginning with documented starting records that seal pre-upgrade legacy rows.
    Background verification reconstructs live and verified archived rows, rejects
    undocumented zero-linked heads, validates seals and external anchors, and
    reports the exact first failing sequence; equivalent administrator UI,
    REST API and OpenAPI surfaces are available.
  - **Operational and audit retention, archives, legal hold and delivery buffering.**
    New installations default operational retention to 365 days, security
    categories enforce audited floors, upgrades require administrator review,
    and the audit trail remains indefinite unless explicitly configured. Removal
    is archive-first into open JSON-lines files with manifests and checksums,
    legal hold blocks removal, and failures preserve the original rows. Optional
    JSON/stdout forwarding carries sequence numbers through a database-backed
    store-and-forward buffer with at-least-once delivery and health visibility.
  - **Plain-English audit trail details:** newly recorded audit events now
    store sentence-form details — administration page views, user and project
    membership changes, and test-management object actions name the actor and
    meaningful object instead of exposing raw routes or terse machine fragments.
    The machine event key remains available for filtering, CSV export carries
    the same plain-English detail. This is a record-time behavior change only:
    no database migration or backfill is required, and historical audit rows
    are intentionally not rewritten.

- **Electronic signatures.** Test-case and requirement approval, plan
  activation and completion, build closure, baseline creation and result
  recording or correction can require fresh re-authentication through
  per-project options. A dedicated project settings page presents one clearly
  labelled switch per signable action, requires an audited reason for every
  change and has equivalent project-settings REST/OpenAPI coverage. Password
  and directory accounts re-enter their current
  secret; browser SSO signing uses a forced fresh identity-provider login with
  five-minute proof, and actions are refused unsigned when that proof is
  unavailable. Immutable signer, UTC time, meaning, comment and content-hash
  evidence is bound to the exact record version, shown on records, version and
  execution histories, printouts, exports and the REST API, and protected
  against direct database alteration. Failed ceremonies are audited with the
  attempted object context and count toward login lockout. Signed plan and
  build content is immutable outside lifecycle transitions, signed objects cannot be hard-deleted, and
  automatic baselines are signed atomically with the completion or closure
  that creates them. XML result imports and interactive automated-result
  publication use the same ceremony; signature-required automatic projection
  without a user ceremony is refused. Signed results cannot be edited or
  deleted, so corrections and changed automated republications create
  successor records while the original and its signature remain visible.

- **Audit review, history and governed exports.** Periodic review, exception handling,
  object history, search, export and scale evidence share one audit-governance surface.
  - **Periodic audit review with signed completion.** Test managers and
    administrators can define audit reviews over a date range optionally
    narrowed by project, plan, build, event category or a configurable
    critical-events filter. Reviewers work through the in-scope entries,
    flag exceptions with mandatory comments and complete the review with a
    three-valued outcome signed by electronic signature; completed reviews
    are immutable. Entries the reviewer wrote themselves stay open for
    another reviewer. A coverage page shows unreviewed periods and scopes
    with the age of the oldest unreviewed entry, feeding the existing
    installation alarm when the configurable limit (35 days by default) is
    exceeded. Review settings — procedure reference, alarm limit and saved
    critical filters — are audited with a mandatory reason. Plans and
    builds display their unreviewed-entry counts using the same object
    graph as review scopes and record history, including linked evidence,
    and an off-by-default project option can require completed review
    coverage before a build may be closed.
  - **Audit exceptions register.** Flagged exceptions form a register with
    status, owner and resolution workflow; resolution requires a comment
    and is signed and audited.
  - **History of this record.** Test cases, requirements, plans, builds
    and results now link to a unified history view showing the object's own
    audit entries plus its children's entries in time order with filters,
    visible to project members with view rights. History matching follows
    stable object identity, so canonical and legacy object-type spellings
    cannot hide entries that plan or build badges count.
  - **Audit search and export formats.** The audit trail page gains
    sorting and filtering across actor, event, object, project, outcome,
    source, request id and date. Audit exports are available as CSV, JSON or
    PDF through the existing background export mechanism; JSON and PDF carry
    metadata describing filter criteria, generation time and row count,
    and the PDF includes a canonical SHA-256 file-hash footer for offline
    integrity verification. Operational-log exports are available as CSV or
    open JSON Lines with the same bounded snapshot, owner-scoped background
    jobs and loud row-cap failures. Administrators and Test Managers can run
    audit and operational-log integrity verification and use the governed
    export panels from the audit-review workspace without opening the
    administrator-only live-log screens. Equivalent review, exception,
    coverage, settings, record-history, export and verification endpoints are
    exposed through the REST API and OpenAPI document.
  - **Audit scale hardening and release evidence.** Filtered audit searches
    use covering indexes so large installations avoid whole-table page scans,
    including searches over pre-upgrade actor identities. Installation and
    upgrade paths warn administrators to plan the evidence-chain migration as
    a maintenance window before schema migration begins. The validation pack
    now includes a final acceptance matrix and machine-readable performance
    evidence for million-row chain verification, five-million-row audit
    search and a complete five-million-row pre-upgrade migration rehearsal.

- **Clock discipline and installation alarms.** Time-source monitoring and
  evidence-backed alarms make integrity-impacting conditions visible to administrators.
  - **UTC clock discipline and drift monitoring.** Event timestamps remain
    stored in UTC from the server clock; result intake exposes the immutable
    server-assigned ingestion time separately from any preserved source
    execution timestamp. Screens and printouts now pair local time, numeric
    offset and zone name with the same instant in UTC, while CSV/JSON log,
    report and generated-document exports carry canonical UTC plus localized
    time-zone fields. The health page can compare the server clock with an
    administrator-configured NTP source using an adjustable threshold
    (5 seconds by default), honestly reports “time not monitored” when no
    source exists, supports periodic and on-demand checks, and raises a
    critical operational-log entry when drift first crosses the threshold.
    Equivalent status, history, configuration and check-now endpoints are
    exposed through the REST API and OpenAPI document.
  - **System alarm centre.** Audit-write, integrity, seal and external-anchor
    failures, clock drift or anomalies, nearly full log storage, failing external
    log output, archive/retention failures and aging unreviewed audit entries now
    raise installation alarms. Administrators see them on the health page and in
    a product-wide banner; raises write critical operational-log entries and can
    be delivered through configured webhooks. Acknowledgement requires an
    audited comment, and persistent conditions re-raise after a configurable
    acknowledgement period. Equivalent alarm state, acknowledgement, settings
    and evaluation endpoints are available through the REST API and OpenAPI
    document.

- **Validation and installation evidence.** The release includes validation
  documentation, installation verification and configuration review evidence.
  - **Validation support package.** A documentation validation pack ships
    with the release covering intended use, a pre-filled risk assessment
    for the audit, signature and log functions, operational verification
    procedures with expected results, a requirements traceability matrix,
    release-notes impact classification, known issues, third-party
    components, a supplier statement and a one-page ALCOA+ data-integrity
    mapping. The pack is downloadable as a zip archive from the system
    validation area together with the generated audit event catalogue and
    the automated test traceability listing.
  - **System information and installation verification.** A system
    information page records the application version and build, database
    type and version, runtime version, enabled modules and a hash of the
    configuration baseline. Release bundles now carry an
    installation manifest with per-file SHA-256 checksums. The supported
    Linux installers and the Windows controller installer copy the
    complete manifest-covered payload — including validation documents,
    manuals, packaging download assets and automated validation regression
    evidence — so installed-system verification and the downloadable
    validation pack operate on the same file set.
    Administrators can verify the installed files against the manifest at
    any time; every verification run with its pass/fail outcome is written
    to the audit trail and kept as immutable evidence.
  - **Release artifact completeness.** Release packaging verification now
    covers Linux and Windows inclusion and exclusion policy, payload manifests
    and hashes, corresponding-source archives, documented examples, worker
    downloads and packaged validation evidence against real wheel layouts and
    namespace-package naming. Standard offline archives require the embedded
    Python runtime, preventing silently invalid offline installation packages.
  - **Configuration baselines and periodic review reports.**
    Administrators can export a configuration baseline snapshot and
    compare it against the current configuration — for example after an
    upgrade — with every difference listed and the comparison audited.
    A printable periodic review report summarises users, roles and their
    changes, configuration changes, backup and restore activity,
    signature counts, audit-review coverage, audit and operational-log
    integrity history, alarms with acknowledgement/resolution detail and
    open exceptions for a chosen period. Its evidence lists are not
    silently truncated, and the report can be completed with an electronic
    signature using the same fresh password, directory or browser
    identity-provider ceremony as controlled test-management actions.
    Restore operations now
    produce a restore evidence report capturing the backup identity,
    restored sections and the post-restore verification outcome, which is
    attached automatically when the background integrity verification
    runs. Validation evidence is protected against direct database
    alteration: restore facts are fixed when created while only the
    automatic verification state may complete asynchronously. Equivalent
    endpoints are exposed through the REST API with OpenAPI documentation.

- **Backup coverage for test management.** System backup archives now use
  format v2 and include the complete Arktos Drumlin database table set —
  module settings, projects, specification and requirement versions, plans,
  builds, executions, attachments metadata, copy/link/intake history and
  related state — with exact object identities and execution sequence values
  preserved. Live attachments, generated documents and object-stored
  baselines on the default local product-data destination are embedded with
  checksum verification; files on separately configured storage destinations
  remain explicitly warned as infrastructure-backup responsibility. Restore
  uses foreign-key-safe ordering, rejects incomplete Test Management
  payloads, and continues to accept pre-coverage backups without silently
  deleting existing Drumlin data. Administrator backup download, validated
  restore, corrupted-archive refusal and restore rollback behavior are now
  covered by focused regression and behavioral tests.

- **Operational, service, document and reporting regression coverage.** Offline
  update bundle verification, staging, activation, checkpoint resume and
  backup recovery now have behavior-focused regression coverage, as do
  downgrade assessment, renamed install/data path migration, PostgreSQL target
  setup, copy verification, interruption recovery, explicit
  activation/abandonment and administrator migration routes. A behavioral
  operator journey covers unassisted reprovisioning after the product-rename
  Buildbot data-tree move. Service-manager state detection, restart invocation
  identity, Cheroot host gating and redirects, hot certificate reload,
  listener fallback and shutdown, TLS abort resilience and production
  backend-failure handling are covered by unit and operator-facing regression
  tests. Network address and port changes, certificate generation/import,
  certificate-chain validation, rollback recovery, public CA export, deployed
  revision metadata and product naming now have the same behavior-focused
  administrator and unit regression coverage. Printable manual generation is
  covered for UTF-8 punctuation and emoji under a forced non-UTF-8 process
  locale, locale-independent release metadata, print HTML write failures,
  PDF outline success and failure, and missing browser/PDF-inspection tool
  failure behavior. Custom report builder composition now has behavior-focused
  regression coverage for section normalization, administrator-only audit-section
  visibility, source caching, chart reconstruction, bounded previews, dropped
  invalid or disallowed sections, CSV formula escaping and timestamp/filter
  metadata. Server-side report chart rasterization is covered for figure
  sanitization, labels and axes, signed or missing values across supported chart
  types, heatmap scales, box statistics, pie slices, empty-data images,
  malformed-input and resource-limit refusal, packaged-font failures and
  deterministic PNG output. Local evidence-report assessment and artifact
  collection are covered for component-wise path containment, missing, ready
  and partial status decisions, failure-state persistence, idempotent evidence
  rescans, KRE log registration and nested report bundle roots. Report export
  construction is covered for canonical CSV consistency, bounded PNG validation
  and re-encoding, packaged-font failures, PDF and Word table/chart behavior,
  spreadsheet formula escaping, native Excel chart conversion, PNG fallbacks
  and explicit incomplete-chart refusal. Report query construction is covered
  for viewer-local custom windows, durable repository collection keys, legacy
  framework attribution, immutable identity filters, grouped failure rows,
  permission-scoped release traceability ordering, dual-zone generation
  timestamps, rollup-filter compatibility and window-clipped resource
  utilization; malformed execution-resource project scopes now fail closed
  rather than being treated as wildcard access. Report-run rollup maintenance
  is covered for retry-chain resolution, stale derived-row removal,
  same-project partition aggregation, watermark rewinding, same-timestamp
  batch boundaries, corrupt-watermark recovery and bounded catch-up failure
  behavior. Scheduled report generation helpers are covered for retention-setting
  decoding and clamping, generated-file disk accounting with transient I/O
  failure tolerance, saved-report configuration parsing, comparison, custom and
  standard report dispatch, generated-download path containment and
  once-per-transition disk-cap warnings. Test Management chart figure
  construction is covered for fixed status ordering and colours, zero-data
  null figures, grouped stacked bars, burn-up scope lines and milestone
  goal/completion pairs. Project report computation is covered for
  feature-gated report availability, configurable query metrics and matching
  CSV exports, issue visibility and fallback rows, platform matrices,
  execution-history presentation, remaining assigned time, saved filter
  validation, export delivery and chart downloads. Specification copy
  reports now distinguish missing stored attachment objects from invalid
  file references, and specification copy-engine behavior is covered for
  dry-run conflict and reuse outcomes, dependency portability, template
  copying, automation and coverage-link reconnection, atomic cancellation
  and cleanup. Background copy-job execution is covered for durable queued
  selections, permission re-checks, malformed-job refusal, progress and
  cancellation sidecars, worker claiming and atomic failure handling.
  Browser copy routes are covered for push/pull wizard entry, mandatory
  preview fingerprints, target rights and lifecycle checks, validation and
  atomic-failure feedback, queued-copy handoff, administrator copy defaults,
  report visibility, spreadsheet formula escaping and cancellation states.
  Generated document content assembly is covered for suite selection and
  unsuited cases, optional text, steps, attachments and custom fields,
  copy provenance, revisioned requirement traceability, typed relations,
  electronic signatures and report filter metadata.
  Generated document output formatting is covered for content-option
  normalization, spreadsheet formula neutralization, plain-text Excel
  sections, numeric export cells, branded metadata, PDF text fitting and
  explicit missing-dependency or packaged-font failure behavior. Generated
  document jobs and metadata are covered for safe background-threshold
  settings, artifact-path containment, permission revalidation, worker claim
  races, failure logging and cleanup, storage-outage handling and real
  generated-byte retrieval. Generated document browser routes are covered for
  administrator branding settings, malformed generation requests,
  plan-restricted document visibility, safe downloads, storage outages and
  one-shot artifact cleanup. CSV case import/export is covered for explicit
  preview-confirm behavior, duplicate policies, atomic failure rollback,
  keyword, relation and script-link round trips, extension format validation
  and fault isolation, permission and private-project visibility negatives.
  CSV case exports now enforce the fixed import/export permission and write
  export audit evidence.

- **Test coverage extension plan.** Release engineering documentation now
  includes a point-in-time coverage baseline inventory and a prioritized plan
  for expanding behavioral and unit testing, putting regression-proven defect
  areas first and defining the pytest-bdd and coverage measurement conventions
  used by the follow-up work.

- **Behavioral test scaffolding and licence regression coverage.** The
  development test suite now includes pinned coverage and pytest-bdd support
  with a feature-file layout for server-rendered behavioral flows. The first
  licence-administration flow covers valid, expired, future and tampered
  activation outcomes, restart persistence and audit-failure rollback.

- **Full-suite coverage baseline tooling.** Release verification can now run a
  repeatable branch-coverage baseline across the declared first-party Python scopes,
  including cooperating Python subprocesses. The measurement produces refreshed
  machine-readable module and function inventories and reconciles sample-only
  coverage candidates against full-suite evidence while retaining defect- and
  behavior-driven test rows. Inventory generation is anchored to editable
  sources, excludes generated installer payload copies and validates complete
  first-party file coverage.

- **Audit regression coverage.** Security-sensitive execution-target
  administration now has behavioral coverage for worker password reissue and SSH
  host-key approval, including refusal without a reason and persisted audit reasons.
  Focused regression coverage also pins legacy embedded reasons, audit-write
  rollback/alarm fallback, monotonic audit-clock handling, audit change
  serialization, sequence-counter recovery, request/session/token correlation,
  object/project inference and legacy actor-footprint behavior. Operational
  alarm, clock-monitoring, module-toggle, controlled service-restart and
  per-user workspace-preference mutations now have behavioral coverage for
  reason refusal, audited persistence and rollback. Missing sequence-counter
  recovery also uses the active database connection's dialect so
  SQLite/PostgreSQL bootstrap inserts remain atomic.

### Changed
- **Arktos Cryosphere product rename.** The suite, modules, services, install locations,
  backup downloads, release artifacts, installers and documentation use the new product
  identity while stable internal identifiers remain deliberately unchanged.
  - **User-visible display names.** The product now
    presents the suite/application as **Arktos Cryosphere**, the test
    management module as **Arktos Drumlin**, and the automation module as
    **Arktos Firn** across page titles, navigation, administration screens,
    flash/API messages and report covers. Internal module keys (`tm`/`to`),
    the legacy licence product identifier, the Test Manager role label,
    Python package, URL paths and export file names remain unchanged.
  - **Licence/display product-name separation.** User-visible suite branding
    is centralized separately from licence verification across pages and
    generated report, CI, backup and document text. Existing
    `TestOrchestrator`-signed TO1 licences remain valid, a transition alias
    for the renamed Arktos Cryosphere identity is also accepted, and
    unrelated product payloads remain rejected.
  - **Services, install paths, and backup names.**
    Linux services, the service account, default install/data/config paths,
    and Windows scheduled tasks now use Arktos Cryosphere names. Upgrades
    stop and unregister legacy services, move the default Linux directories
    with compatibility links, and register the renamed services. Backup
    downloads use the new file prefix while restore continues to accept
    legacy filenames; `TO_*` environment variables remain stable, and the
    internal `testorchestrator.db` filename is kept to avoid moving the live
    database outside the already-migrated instance directory and to preserve
    downgrade/recovery tooling.
  - **Installers, packaging, and documentation.**
    Release artifacts and installer identities carry the Arktos Cryosphere
    name: `arktos-cryosphere-<ver>-linux-x86_64.tar.gz`/`.run`,
    `arktos-cryosphere-<ver>-windows-amd64-setup-UNSIGNED.exe`,
    `Arktos-Cryosphere-Buildbot-Worker-Setup-<ver>-UNSIGNED.exe`,
    `Arktos-Cryosphere-Buildbot-Worker-<ver>-linux-x86_64.tar.gz` and
    `Arktos-Cryosphere-Buildbot-Sources-<ver>.tar.gz`. The Windows installers
    use `Arktos Cryosphere` install and `%ProgramData%` directories, register
    `ArktosCryosphere*` uninstall keys, shortcuts and firewall rules, and
    upgrades clear the legacy `TestOrchestrator` shortcuts, registry keys,
    scheduled tasks and payload directories. The Python package, licence
    identity, database filename, `TO_*` environment variables and git
    evidence-export roots intentionally remain unchanged. README, the
    build/packaging documentation and the user/administrator manuals now use
    the new artifact, service and path names; dated acceptance records keep
    their historical names. Release-time rebuild requirement: the 2.9.0
    packages must be produced end-to-end with the updated pipelines
    (`build-scripts/build_linux.py`, `build-scripts/build_windows.py`) so the
    restaged payloads inside the installers carry the renamed worker setup —
    the NSIS scripts were compile-verified but no full package rebuild was
    run in the development environment.
  - **User access workspace naming:** the suite-wide workspace access and
    defaults section on the user-access page is labeled Arktos Cryosphere,
    while its individual access and role controls continue to distinguish
    Arktos Drumlin from Arktos Firn.
  - **Automated evidence actor naming.** Newly projected automated evidence uses
    the current **Arktos Firn** product name as its system actor/uploader rather
    than the pre-rename legacy label; historical records are not rewritten.

- **User workspace access upgrade.** Users gain Arktos Drumlin access and
  role fields; existing administrators and Test Managers map to the Drumlin
  Test Manager role, Arktos Firn access defaults to enabled for existing users, and both can
  be managed per user in administration.

- **Drumlin workspace and project-interface overhaul.** Project navigation, trees,
  dashboards, forms, lists and search use the shared design system consistently.
  - **Project settings navigation.** Project-scoped pages now expose a
    permission-aware **Settings** tab in both the project header tab bar and
    the nested sidebar project navigation. The entry opens the project
    settings overview and remains active across settings sub-pages.
  - **Integration binding empty states:** project issue-tracker mapping,
    external requirement-source binding and repository binding pages now
    distinguish missing reusable connections from inactive or already-bound
    connections. Instead of dead required selectors, they explain the next
    step; administrators receive direct links to the relevant Drumlin
    administration page, while other project managers are told to ask an
    administrator. XML exchange continues to offer canonical imports without
    requiring a foreign mapping profile.
  - **Aligned project create/edit forms:** Drumlin project creation and
    editing now use a wide grouped form with clear identity, description,
    scheduling, integration and project-option sections. Validation errors
    preserve the submitted values and appear beside the affected fields with
    theme-aware contrast, while visibility and tracker controls have
    deliberate widths instead of clipping long choices.
  - **UI overhaul:** wide two-pane test-case and requirements trees
    (verified against 5,000-case projects), unified project navigation with
    compact single-row project tab bars (horizontal scrolling on narrow
    widths) reduced to Overview, Requirements, Test Plans and Test Cases;
    Keywords, Platforms, Inventory and Members live in project settings
    without breaking their deep links. The module home is a wide dashboard
    composing member-project health, assignments, plan progress, watched
    changes, recent executions and uncovered-requirement highlights within
    the existing project/plan visibility rules. User-facing wording
    consistently labels former specification artifacts as test cases while
    preserving existing URLs and API identifiers. Wide project-area list
    and report pages plus a sidebar project group, project dashboards,
    keyboard-operable execution with logically grouped and aligned filter
    controls plus visually separated print/export actions,
    keyboard-accessible Actions dropdowns consolidating secondary
    test-case and plan operations, sectioned two-column create/edit
    test-plan forms with full-width Markdown
    descriptions and grouped platform/options controls, matching sectioned
    issue-tracker connection and project-mapping forms with deliberate
    identity, credential, URL-pattern and field-mapping groups, a responsive
    side-by-side action/expected-result step layout, semantic
    execution-result actions and status chips combining
    text, symbols and contrast-checked colour in light/dark themes, and a
    template conformance lint enforcing the design system in regression
    tests.
  - **Consistent full-width working pages:** Drumlin list, tree, detail,
    report, execution, settings and object create/edit pages now use the
    uncapped content width, including requirement and test-plan forms. Firn
    list, table, detail and complex editor pages use the same layout, small
    handoff/status screens remain deliberately narrow, and document-generation
    options use a two-column layout instead of stretching into one long column.
  - **Workspace sidebar project context:** Drumlin and Firn module labels use
    readable sidebar theme tokens in light, dark and system themes. Project-scoped
    pages in both workspaces show the current project directly beneath the
    module name in the sidebar header, linked to the project overview. In
    Drumlin, the collapsible project navigation group is nested directly under
    the working Projects link and is labeled by the project name and code rather
    than a generic caption. Its project areas keep their order and active-state
    behavior, no empty project artifact appears outside project pages, and the
    primary module entries keep fixed content and order across workspace,
    project and settings pages.
  - **Project settings layout:** Drumlin project settings now use the wide
    workspace layout with grouped Areas and integrations and Administration
    sections. Destination and lifecycle actions render as uniform responsive
    card grids with concise descriptions and permission/lifecycle-aware
    visibility instead of wrapping button rows.
  - **Search page redesign:** global test-case search now uses the wide
    workspace layout with grouped, responsive criteria sections and aligned
    controls. Keyword text and match-mode controls stay paired, concise help
    text is consistently placed, saved filters use full-width rows with a
    clear empty state, and results render in a wide table with a case type
    chip and token-based light/dark styling.
  - **Test environment inventory redesign:** inventory items now use dedicated
    sectioned create/edit pages, a wide fixed-column table with state badges,
    concise notes previews and token-based empty states. Item detail pages
    preserve full multiline notes and show permission-filtered execution
    references with result, case, plan, build, executor and time while the
    existing deactivate/delete rules remain unchanged.
  - **Projects directory redesign:** the Drumlin projects list now uses the
    wide layout with one quick search covering project names and short codes,
    lifecycle and archived filters, design-system badges, sortable columns and
    server-side pagination. Rows include member, test-case, requirement,
    visible active-plan and latest-execution facts without weakening project
    or plan visibility rules, and empty states keep the prominent New project
    action. The directory table uses balanced fixed columns that fit the
    desktop workspace, compact centered counts with correct singular/plural
    labels, inline lifecycle/visibility badges and controlled timestamp lines.
  - **Plain-English Drumlin copy without specification IDs:** internal
    requirement identifiers no longer appear in test-management administration
    and help text, validation and flash/error messages, report names and
    exports, or generated REST API operation summaries. The affected wording
    now explains the behavior directly, and regression linting rejects those
    identifiers in rendered templates and user-facing Python strings.

- **Workflow interaction improvements.** Tree movement, scrolling, plan building,
  execution links, confirmations and version history are easier to operate.
  - **Specification tree drag-and-drop moves:** test cases, including a
    checkbox-selected group, can be dragged by the tree row between suites or
    back to the specification root, and suites can be dragged by their rows to
    reparent their whole subtree with server-side cycle protection and audited
    move history. The separate arrow drag handle is gone; the row remains the
    drag source even when the gesture starts over link text, while ordinary
    clicks on links, checkboxes and expand buttons keep their normal behavior.
    While dragging, an accent-coloured insertion line marks the real landing
    position, with distinct styling for invalid targets. Dropping above or
    below a case or suite reorders it at that position; dropping on a suite
    container or the specification root appends at the honest end position
    for that object type. Dropping onto an existing case or empty row space
    inside an expanded suite targets that containing suite rather than
    silently doing nothing. Keyboard-accessible move dialogs provide the
    same operations without a mouse, failures are surfaced in the tree panel,
    and the create-suite action now sits directly beneath the tree filter
    guidance.
  - **Tree selection keeps its scroll position.** Selecting a suite, test
    case, requirement group or requirement in the two-pane trees restores the
    window and tree-pane scroll position after the server-rendered navigation
    instead of returning to the top. The enhancement is scoped to those tree
    selection links and leaves direct navigation, printing and no-JavaScript
    behavior unchanged.
  - **Sidebar navigation keeps its scroll position.** On desktop widths the
    application sidebar remains viewport-height while long navigation menus
    scroll independently, and that position is restored after server-rendered
    navigation. Main-content scrolling, fragment navigation, print output and
    no-JavaScript behavior remain unchanged.
  - **Add-cases-to-plan picker feedback:** the plan-building page now puts
    case results first, explains distinctly when filters match nothing and
    when every matching case is already in the plan, offers filter clearing,
    and annotates suites with remaining addable and already-planned counts
    while disabling suites with nothing left to add. The filter form has
    explicit GET submission so Enter in the search box applies it.
  - **Execution links in dashboard summaries:** latest/recent execution
    tables on the project dashboard and Arktos Drumlin home link the case
    title to the execution view in its exact plan, build, platform and case
    context, with visible design-system link and keyboard-focus styling.
  - **Audited-reason confirmation step.** Actions that require a mandatory
    audited reason or action-specific comment — deletions, corrections, workflow
    transitions, membership, acknowledgement and configuration changes across
    the suite — no longer show bare inputs crammed next to their buttons.
    Instead each action opens a shared confirmation step explaining the
    consequences and collecting the reason or comment plus any signature and
    action-specific confirmation fields in one accessible dialog with keyboard
    focus handling and Escape-to-cancel. The dialog is a progressive
    enhancement: without JavaScript a no-script inline form of the same fields remains
    available, and server-side validation remains authoritative either way.
    The same confirmation step now covers SSH host-key approval, worker
    password issuance, database migration controls, release status changes,
    storage and capture policy forms, custom-field retirement and shared
    report-filter deletion. A product-wide sweep keeps every mandatory-reason
    browser mutation paired with a reason input.
  - **Version-history presentation.** Test-case and requirement version
    histories now use wide, clearly aligned tables with compact state badges,
    keyword or title context, single-column timestamps, readable change
    notes and explanatory action labels. Users in a UTC-equivalent timezone no
    longer see the same instant duplicated; other users continue to see
    one local time and one UTC time.

- **Administration and settings interface overhaul.** System and Drumlin administration
  destinations share grouped wide layouts, consistent tables and clearer
  product-information navigation.
  - **Settings hub redesign:** System settings are grouped into General,
    Arktos Drumlin and Arktos Firn sections on the same wide layout as the
    other system pages. Suite-wide controls include modules, network/security,
    database, backup, licence, users, SSO, credentials and health; Drumlin
    administration destinations are proper settings cards rather than a bare
    link list, and Firn automation runtime, integration and reporting settings
    are grouped separately. Module sections disappear while the corresponding
    module is switched off, and the Drumlin home dashboard no longer duplicates
    the administration link list.
  - **Drumlin administration form redesign:** the fifteen Arktos Drumlin
    administration destinations now use the same wide settings layout as the
    system settings hub. Attachment, storage, workflow, project-option, copy,
    document, home-widget, watching, custom-field, tracker, repository,
    requirement-source, template, API and extension forms use grouped
    two-column design-system grids with full-width editors and one action row;
    repeated connection/template/field editors open in full-width table rows
    instead of compressed action-cell panels.
  - **Modules settings design conformance:** System → Modules now uses the
    wide branded system header, standard data-table semantics and the shared
    design-system buttons and state badges, including the confirmation-dialog
    controls.
  - **Grouped administration settings.** The settings overview and the
    Administration → Settings sidebar now use one shared inventory grouped as
    General, Arktos Drumlin and Arktos Firn. The sidebar presents the same
    scope grouping in persisted nested disclosures, module sections disappear
    while the corresponding module is switched off, and settings pages show
    their group in a breadcrumb. The inventory includes audit, alarm,
    operational-log retention, audit-review and reconciliation configuration
    alongside the existing suite and module destinations.
  - **Administration About entry.** The Administration sidebar now includes
    About directly after Licence, opening product and release information in
    a full page. `/about` remains directly available to every signed-in role.
  - **About naming explanations.** The shared About page now explains the
    Arktos Cryosphere suite name and the meaning of the Drumlin and Firn
    module names. Drumlin is identified as the manual and
    hybrid test-management module and Firn as the automated test-orchestration
    module, with the current module on/off state shown so disabled
    functionality is not presented as active. The naming copy is centralized
    with the product branding.
  - **System user directory redesign.** Administration → Users now uses the
    full-width design-system layout with one consolidated user-administration
    toolbar. The directory table has balanced fixed columns for identity,
    role, status, time zone, project access and actions; password reset opens
    in an aligned row panel, while destructive account actions are grouped in
    a compact Manage disclosure and continue to use the shared audited
    confirmation step.

- **Resource lifecycle hardening.** Large result reports now parse in
  isolated memory-limited helper processes, evidence downloads stream
  through bounded temporary files, and report hashing is streamed.
  Structured-log retry buffering has a visible configurable cap.
  Background maintenance, retention sweeps, duplicate detection,
  scheduler backlogs, and storage migration/integrity work now use
  bounded batches, indexed hot queues, and streamed queries, preventing
  transient control data and in-process registries from growing or being
  rescanned indefinitely.

- **Static-analysis release control.** Python production and regression-test source is
  kept clean by a versioned batch-analysis gate.
  - **Static-analysis release gate:** Python source and regression tests are
    covered by a versioned SonarLint language-server batch scan in external
    task verification. New Major-or-higher diagnostics in changed Python files
    fail the gate; only explicitly justified minor/low findings may be recorded
    in the versioned baseline.
  - **Whole-codebase static-analysis cleanup:** the Python production and
    regression-test tree now analyzes cleanly under the standing SonarLint
    gate. Remaining minor maintainability findings in audit retention, audit
    review, system administration, REST API and validation reporting were
    removed through behavior-preserving exception-handling and comprehension
    cleanup; the justified-finding baseline remains empty.
  - **Final post-remediation static-analysis sweep:** the defect-fix and
    documentation batch was re-evaluated across the application and test
    Python tree. Remaining maintainability diagnostics in rate-limit and
    background-registry pruning were fixed, and the SSH credential regression
    no longer embeds private-key material; the justified-finding baseline
    remains empty.

- **Documentation and release evidence.** Manuals, diagrams and acceptance evidence are
  refreshed for the 2.9.0 product surface.
  - **User and Administrator Manuals.** The manuals are now 2.9.0 editions covering the
    Arktos Drumlin workspace, rollout order, permission boundaries, copy
    jobs, storage migration, REST API tokens, tracker and requirement-source
    integrations, baselines, XML exchange, watching, templates and extensions. Their
    embedded Drumlin and administration frames were refreshed from a seeded
    documentation instance and the printable manual editions regenerated.
  - **Complete manual overhaul.** Every image embedded in the User and
    Administrator Manuals is recaptured or regenerated from the current 2.9.0
    product surface, with manifest-backed hashes and capture provenance in the
    screenshot index. Stale workflow and version descriptions were rewritten,
    including evidence handling, object storage, runtime/worker operations and
    the current grouped settings navigation; printable editions are regenerated
    from the same sources.
  - **Administrator data-flow diagrams.** The Administrator Manual's data-flow
    diagrams now cover Drumlin manual execution, linked Firn
    triggering, cross-module result intake, audit-chain and signature
    evidence, and report/export generation. The editable Mermaid sources, rendered
    PNG assets and provenance index are versioned together.
  - **Acceptance evidence.** Release-review evidence (role/theme screenshot set,
    large-tree timing measurement, acceptance matrices) is versioned under
    `evidence/acceptance-2.9.0/` and `docs/tm/`; the acceptance matrix traces
    every acceptance, cross-cutting and interface rule to its release
    evidence.

### Removed
- **Assignment e-mail notifications removed.** Arktos Drumlin assignment
  preferences no longer offer an e-mail choice: these notifications are
  in-app only, and legacy stored in-app-plus-e-mail preferences are presented as in-app until saved.

- **Duplicate user-menu About entry removed.** The canonical About page
  remains available through Administration and `/about` remains directly
  available to every signed-in role.

- **Duplicate Settings About destination removed.** Settings → General no
  longer offers a second About entry. The legacy `/system/about` address
  redirects administrators to the canonical shared About page instead of
  exposing a separate broken settings page.

### Fixed
- **Licence stored-state validation.** Structurally corrupt licence settings
  no longer pass through as activation rows; only list-shaped dictionary rows
  are read, so malformed local state cannot distort activation/status handling.

- **Git repository synchronization portability and failure honesty.**
  Repository bindings, discovery, export and queued synchronization are
  corrected together so mixed-operating-system installations behave
  consistently.
  - Repository-relative test case, suite, collection, framework-inventory,
    authoring, release and imported-report paths are now stored and matched
    with forward slashes on every operating system. Windows-style backslash
    spellings in existing rows and posted selections remain readable and are
    reconciled to the same logical object, so Windows-synced bindings can be
    consumed by Linux controllers without duplicate or missing targets.
    Normalized framework roots remain containment-checked inside the
    repository checkout.
  - Failed Katalon inventory discovery now records the actionable failed
    state and preserves the prior inventory instead of crashing inside its
    error handler. Fetching or cloning a source binding remains separate
    from inventory validation. The neighboring static-discovery sweep also
    corrected Behave feature files without an explicit title so they
    inventory by filename instead of failing discovery.
  - The credential-store reference configured for the definition/evidence
    export remote is now actually resolved when pushing; previously the
    configured reference was read from the wrong settings key and never
    applied, so pushes to authenticated remotes could not use it. Queued
    repository synchronization requests now also write structured
    object-correlated audit records with their project lineage, consistent
    with other audited mutations.
- **Licence activation persistence.** Cryptographically valid licences added
  through Admin → Licence are now committed atomically with their audit record
  before success is shown; audit failure refuses the activation instead of
  silently losing it. Installer-seeded licence imports are committed as well,
  and the licence page renders activation outcome messages.
- **Manual print editions are locale-independent.** The printable manual
  builder now reads UTF-8 manuals and release metadata and writes print HTML
  explicitly as UTF-8, including the PDF-inspection text decode, so manual
  print generation no longer fails on Windows installs whose default encoding
  is cp1252.
- **Windows HTTPS service resilience.** Aborted TLS clients can no
  longer terminate the web tier when Windows rejects connection
  shutdown with WinError 10022. The close is logged as connection
  cleanup, the socket is closed, and the listener continues serving.
- **SQLite migration rollback reliability.** The affected database downgrades
  now use constraint-aware table rebuilds where SQLite cannot drop a
  foreign-key-bearing column directly. Operational-log rollback preserves
  pre-existing rows and unrelated indexes, and neighboring audit and
  framework-discovery rollback paths no longer interrupt recovery with raw
  constraint errors.
- **Authentication layout alignment.** The forced bootstrap and normal
  change-password screens now use the same branded split-panel layout as
  sign-in, with a natural title/explanation/form/requirements order and
  aligned fields, validation errors and actions. Sign-in inputs no longer
  collide with the curved branding panel, and the affected manual captures
  and printable editions were refreshed.
- **Packaged-install version identity.** `/api/v1/ping` and the `flask diag`
  deployed-revision diagnostic now report the version and build stamped into
  the packaged payload's release metadata on both operating systems, consistent
  with `/healthz` and the About page, instead of an empty version on exactly
  the installs whose identity matters. Installers now treat the stamped release
  metadata as a required payload file.
- **Network certificate naming and rollback recovery.** The
  locally generated certificate authority and leaf are issued as "Arktos
  Cryosphere Local CA" / "Arktos Cryosphere", and the HTTPS listener identifies
  itself as Arktos Cryosphere. Existing installations keep their already-issued
  certificates — they remain valid, and the identity rolls over the next time
  the certificate is deliberately regenerated or replaced (documented in the
  Administrator Manual).
  Saving the first changed network configuration now snapshots the pre-change
  listener and certificate settings for rollback instead of the just-saved
  candidate, so rollback can restore the previous configuration. Network
  apply and rollback actions also validate the request and mandatory audit
  reason before changing settings.
- **Windows worker tray status dot.** The tray status refresh no longer exits
  during the startup window before the icon becomes visible, which froze the
  dot red while the worker was running; the controller now polls through the
  pre-visible phase and still stops cleanly on Quit. Worker state is read from
  the installation's own process evidence rather than depending on the
  interactive session having permission to query the boot-time Scheduled Task,
  so an ordinary logon session correctly tracks the SYSTEM worker running in
  session 0. The windowless tray also detaches subprocess input so scheduler
  control and fallback queries no longer fail on invalid standard handles.
- **Documented extension example ships in the payload.** The installable
  example extension referenced by the extension interface documentation is now
  part of the packaged payload on both operating systems, enforced by the same
  build-time payload-contract gates as every other installed root.
- **Packaged validation tests follow mandatory audit reasoning.** The shipped
  project-access, credential-scope and retention acceptance tests now submit
  required audit reasons with mutation requests, so packaged validation agrees
  with the product's correct HTTP 400 enforcement instead of failing its own
  protocol.
- **Portable object storage keys.** Drumlin attachments, generated documents
  and baselines on filesystem destinations now use forward-slash logical
  object keys on every operating system. Legacy Windows backslash keys remain
  readable after moving or restoring data, orphan inventory compares canonical
  keys, backup restore normalizes them, and path traversal containment
  recognizes both separator spellings.
- **Audit clock-tick anomaly correction.** Equal server-clock ticks on
  coarse-grained platforms no longer create false backwards-clock audit
  anomalies or consume extra chain sequence numbers. Equal timestamps remain
  contemporaneous audit evidence ordered by the gap-free chain sequence,
  while strictly earlier server clocks still create chained anomaly records
  and critical alarms.
- **Network address settings save.** Saving an external/LAN address no
  longer fails with HTTP 500; manual addresses and detected server-address
  choices validate correctly, and invalid input leaves the existing settings
  unchanged.
- **Windows installer payload validation.** Dotted Python distribution names
  such as jaraco.functools are now matched to their normalised wheel metadata,
  so the Windows controller build no longer rejects a complete payload.
- **Project directory count alignment.** Mixed-size project counts and labels
  now share a stable line box, keeping them aligned consistently across
  Chromium rendering versions.

- **Deterministic browser regression execution.** Browser-based interface
  regression tests now use the Chromium revision managed by the installed
  Playwright release instead of whichever system or cached browser appeared
  newest, with an explicit executable override retained for controlled
  cross-version validation.

- **Assigned-only execution project option.** Project creation now applies
  the selected “Testers see only executions assigned to them” project option
  instead of silently discarding it.

- **Workspace-neutral administration pages no longer lose the Arktos
  Drumlin context.** Settings and other platform pages remain neutral while
  preserving the last accessible workspace as the shell return target
  instead of falling back to Arktos Firn. Deep links still open in their
  owning workspace, and stale selections are ignored when module access or
  workspace rights no longer allow them.

- **Settings pages no longer hide workspace navigation.** The settings hub,
  module settings and system settings keep the same primary Drumlin or Firn
  sidebar entries the user had before entering Settings, with access-aware
  workspace continuity and disabled-module entries still hidden.

- **Migrated Arktos Drumlin requirement trees and coverage pages no longer
  fail on legacy enum storage.** Existing databases normalize mixed
  uppercase, lowercase and display-format enum values across projects,
  specification cases and versions, plans, builds, requirements, relations
  and execution results, plus requirement priorities, to the lowercase values
  used by the schema, browser, XML and REST contracts. Unknown values remain
  untouched for operator review.

- **Version-scoped keyword data hardening.** Obsolete case-level keyword
  assignments left by pre-versioned data or external seed scripts are copied
  onto each case's current version during upgrade, after which their invisible
  legacy storage is retired. Global case search is audited end to end across
  text, metadata, keyword match modes, requirements, relations, custom fields
  and copy origins, including saved-filter round-trips; choosing a custom
  field without a value no longer masquerades as an active unfiltered search.

- **Upgrades no longer leave Buildbot pointed at removed legacy install
  paths.** Moving a pre-rename installation to the Arktos Cryosphere layout
  now also rewrites the persisted path references that survived inside
  database settings, Buildbot master and worker configurations, target
  routing state, per-run dispatcher state and operator-preserved environment
  entries — including escaped Windows path spellings — so the master and its
  local workers start against the renamed data tree on both Windows and Linux
  instead of relying on Linux compatibility links or failing silently on
  Windows. Filesystem links and junctions carried across the move are
  retargeted, and the master's generated configuration entry is recreated at
  the canonical location with its no-privilege compatibility shim when needed,
  so an unassisted upgrade no longer stops on a dangling absolute link.
  Installers now verify that the Buildbot master actually opened its listener
  ports after the services start — the Windows installer aborts with an
  explicit error and the Linux readiness check reports the failure — and the
  worker setup recreates a worker configuration whose embedded directory
  drifted across the rename.

### Security
- **Application security review hardening.** Git evidence checkouts reject
  malicious tree-entry paths, Buildbot artifact copying refuses symlinks
  escaping the artifact root, LDAP sign-in is rate-limited like local
  sign-in, newly created API/CI/Buildbot credentials are shown once without
  passing through browser session storage, case-selection output is HTML
  encoded, and spreadsheet-formula cells are neutralised in case CSV
  exports. The review record and dependency-scan outcome are documented in
  `docs/security-review-2.9.0.md`.

- **Python dependency security maintenance.** Exact-pinned runtime wheels
  were refreshed for urllib3 security fixes and compatible AWS/S3, IDNA and
  date-parsing bug fixes, together with the worker-bootstrap pip patch.
  The complete runtime dependency closure is now pinned explicitly, the
  unused six compatibility package is no longer bundled, and offline wheel,
  licence and audit evidence was refreshed.

## [2.8.2] — 2026-12-11

### Changed
- Opened the 2.8.2 maintenance line and updated packaged release
  metadata so regression artifacts identify themselves as 2.8.2 rather
  than the published 2.8.1 release.
- Administration navigation restructured: the former flat settings
  entries (Health & services, Network & certificates, Database, Users,
  SSO & authentication, Workers & runtimes, Infrastructure, Credentials,
  Reconciliation, Backup & restore) are now a nested Settings submenu
  under Administration with cookie-based open-state persistence, matching
  the task-oriented Settings hub.
- Settings hub gained Database and SSO & authentication cards so every
  2.8.x feature area is reachable from the hub; the KRE card and page
  were renamed to "Workers & Test Framework Runtimes" reflecting the
  multi-framework runtime support.
- Project CI Integrations moved from a standalone page into a proper
  in-page project tab, consistent with the other project tabs; the
  standalone URL still works as a deep link and all management actions
  return to the project tab.
- Save-report form restyled to the design system: single aligned row
  with grid layout, consistent control sizing, and the visibility choice
  reduced to Private/Public labels.

### Fixed
- Malformed markup in the navigation template that broke the Settings
  submenu expansion in browsers (unclosed tags inside the workers menu
  entry corrupted the DOM around the submenu).
- Dashboard live updates and charts were broken since 2.8.1: the
  SonarLint refactor renamed the snapshot keys to series/duration_series
  while the route and the live-poll client still read the old names, so
  first-paint charts rendered empty and every poll threw internally,
  pinning the "stale — reconnecting" badge — regression test added.
- The infrastructure page introduction still described KRE-only
  registration; it now reflects the multi-framework runtimes the page
  manages, consistent with the rename.
- Project tab bar could wrap CI Integrations onto a broken-looking
  second row at common widths; tab padding tightened so all ten tabs
  fit in one row.
- Dashboard period selector rendered as a native unstyled control —
  now uses the same border/radius/padding/focus treatment as every
  other dropdown in the app.
- Settings submenu arrow never changed direction: the open-state rotation
  selector used a descendant combinator, so the outer Administration
  open-state forced the nested arrow rotated regardless of its own state;
  now scoped to each submenu's own summary.

## [2.8.1] — 2026-12-10

### Changed
- Opened the 2.8.1 maintenance line and updated packaged release
  metadata so regression artifacts identify themselves as 2.8.1 rather
  than the published 2.8.0 release.
- Restyled the login page as a modern split-panel layout in IT-Space
  colours: the enlarged form sits in a focused left panel with shorter,
  more legible username/password inputs and a larger sign-in action, while
  the right panel presents the TestOrchestrator name above the IT-Space
  logo rather than the banner artwork. Large Full HD viewports use a
  proportionally larger card, typography, controls, and logo rather than
  leaving a small fixed-size dialog in the centre. The existing mosaic
  background, enterprise SSO entries, and unsupported-version notice remain
  intact. The login page now uses the same versioned stylesheet URL as the
  authenticated shell so the redesign is not hidden by a stale cache. No
  third-party social-buttons, signup copy, or password-recovery copy were
  introduced.
- Documentation maintenance pass: the User Manual gained a full
  "Pushing test results from CI systems" section (the eight supported CI
  systems, one-time token disclosure, the zero-dependency ingestion
  client, idempotent push semantics, rotation, and the rejection table),
  the Admin Manual gained the matching "CI result-ingestion operations"
  section (endpoint exposure, token lifecycle, server-side guardrails,
  audit monitoring, network/certificate requirements), the runtime-wizard
  reference now documents the KRE licensing fields including the Katalon
  organization ID, and the object-storage chapter records the 2.8.1
  MinIO end-to-end validation. The login-page screenshots were
  re-captured from the live final build so the manuals show the 2.8.1
  split-panel design rather than the pre-redesign centered card.
- Refreshed pinned Linux runtime wheels after the dependency review:
  SQLAlchemy 2.1.10, cryptography 51.0.1, idna 3.21, packaging 26.4,
  boto3/botocore 1.44.21, narwhals 2.31.0, psycopg/psycopg-binary 3.3.10,
  paramiko 5.1.0, bcrypt 5.1.0, invoke 3.0.3, and PyNaCl 1.6.2. The offline
  worker pip bootstrap wheel was advanced to pip 26.3. python-dateutil 4.0.0
  was reviewed but cannot be advanced with the current AWS stack because
  botocore 1.44.21 still declares `python-dateutil<3.0.0`; it remains pinned
  at 2.9.0.post0 to keep the dependency closure resolvable.
- Updated the vendored reporting-labs package from 0.1.14 to the upstream
  0.1.17 wheel. The update carries the upstream report-comparison fixes and
  Behave support while preserving the offline vendoring model and verbatim
  MIT licence; installer payload validation, packaging references, and
  version assertions now require 0.1.17.
- SonarLint maintainability cleanup across production and test code:
  duplicated exception classes and redundant branches removed, modern
  type-annotation/container constructs used where equivalent, unused
  locals/imports/assignments removed, non-idiomatic parameter names
  corrected, route HTTP methods made explicit,
  nested conditionals replaced with explicit control flow, repeated string
  literals consolidated into named constants, cognitively complex
  orchestration/parsing/reporting functions decomposed into focused helpers,
  and repeated manual global-state restoration in tests replaced with
  pytest-managed patching.
- Continued cognitive-complexity remediation in the execution and reporting
  core: webhook delivery now isolates deadline/redirect/socket handling in a
  dedicated finite-state helper, evidence collection separates log mirroring,
  native inventory ingestion, manifest insertion, conflict handling, durable
  storage, and report refresh, schedule firing separates atomic claiming,
  misfire/overlap policy, and target dispatch, and plan stop-on-failure
  enforcement separates run grouping, latest-entry selection, and sibling
  cancellation. Application bootstrap, project dashboard analytics,
  traceability reporting, discovery inventory scanning, and execution
  launch preparation were likewise split into focused verification,
  preparation, invocation, and persistence helpers. Project detail and
  execution-history aggregation were separated into test-inventory,
  release-progress, dashboard-summary, schedule-choice, and filter-cohort
  helpers; schedule creation now separates target validation, framework
  compatibility, foreign-field rejection, run-config construction, and
  persistence. Artifact download was separated into local/durable
  resolution, bounded mounted-store verification, checksum enforcement, and
  response selection; artifact-store form parsing was separated by local,
  Amazon S3, Azure Blob, Google Cloud Storage interoperability, and manual
  S3-compatible provider. Native inventory reconciliation now separates
  trust validation, path rebasing, row merging, and retirement; Debian git
  dependency closure resolution separates architecture-aware alternative
  selection from recursive dependency walking; main-dashboard analytics
  separates project outcome, timing, and activity-matrix aggregation. The
  SSH execution dispatcher now separates workdir preparation, free-space
  validation, input/license
  staging, credential wrapping, run-script rendering, reconnect handling,
  cancellation, and terminal exit interpretation.
  Frozen-package installation now separates port/service preflight,
  payload copying, environment persistence, migration execution, unit
  staging/enablement, and install-specific readiness verification.
  Execution-list filtering now separates search, enum, scalar, role/origin,
  and activity-bucket filtering; schedule target/reference validation and
  framework-specific run-config construction are likewise isolated.
  Application startup now isolates legacy-schema guarding, restore-token/
  maintenance cleanup, licence routes, and session-versioned user loading.
- Continued the second-phase SonarLint decomposition: Linux installer
  orchestration now separates argument parsing, downgrade guarding,
  licence seeding, payload staging, Buildbot provisioning, service-unit
  staging, migration, and readiness reporting; operational CLI
  registration separates seed-user, Buildbot-configuration, diagnostic,
  rollback, bootstrap-password, and git-restore implementations from
  Click wiring. The local execution state machine now isolates dispatch
  prechecks, workspace preparation, KRE option gating, license staging,
  invocation, and terminal classification; evidence collection isolates
  log mirroring, native-ingest, per-artifact insertion, conflict
  reporting, durable storage, and report refresh; result normalization
  isolates report parsing/deduplication, result insertion, outcome
  derivation, termination/unparsable-evidence handling, and content
  fingerprinting. Dependency-preparation contract tests were retargeted
  from the former submission monolith to the extracted Node dependency
  validation/audit helpers without weakening the asserted behavior.
- Completed the Buildbot execution-path cognitive-complexity decomposition:
  framework submission is separated into framework validation, native script
  collection, Node/Python-family/gTest/Postman/Bruno/KRE execution-spec
  construction, SSH versus Buildbot-worker credential staging, live
  buildrequest adoption, and final submission. Buildbot collection is
  separated into buildrequest lookup, live build reconciliation, evidence
  ingestion, retry/re-drive recovery, finalize/log interpretation, native
  report ingestion, and retention cleanup while preserving reconcile-before-
  submit, monorepo path rebasing, credential secrecy, and idempotency
  semantics.

### Fixed
- Corrected KRE online/private licensing for organization-assigned
  licenses: runtime connections now carry an optional numeric Katalon
  organization ID and dispatch emits the documented `-orgID=<id>`
  argument. Katalon requires this value for organization-assigned
  licenses; without it, real KRE activations could fail with
  "Failed to activate with API key" / "Failed to get organization or
  project info" even when the API key itself was valid. The value is
  validated as numeric configuration (not a secret), editable in the
  runtime UI, covered by a database migration, and empty by default so
  existing user-assigned licenses keep the previous invocation.
- Corrected Katalon suite and suite-collection selector serialization for
  Windows-controller-to-POSIX-SSH execution. Inventory discovered on Windows
  naturally stores backslash-separated paths, but the agentless SSH runtime
  untars and executes the project on a POSIX filesystem; dispatch now
  normalizes only the KRE selector to forward slashes for SSH while leaving
  Windows worker invocation unchanged. Previously KRE started and activated
  correctly on the remote host but aborted before execution with
  `InvalidConsoleArgumentException: Test suite 'Test Suites\\TS1' not found`.
- Corrected result normalization for Katalon test-suite collections.
  KRE writes the same member-suite execution both into the collection
  aggregate JUnit report and into the member-suite detail report; those
  files are separate artifacts but not separate test executions. Live
  ingestion now parses suite identity metadata and removes only exact
  aggregate/detail duplicates when suite id/name, timestamp, host, test
  occurrence, status, duration, and message all match. Timestamp-less
  shard/unit reports remain distinct, and divergent rows are preserved
  rather than allowing deduplication to hide a failure. This prevents
  collection executions and reporting metrics from double-counting
  Katalon test cases while retaining complete evidence artifacts.
- Made the release build hermetic against upstream pip bootstrap
  republication: `bootstrap.pypa.io/get-pip.py` is a moving target that
  PyPA regenerates on every pip release, so the pinned download in
  `assets.json` began failing checksum verification the moment pip 26.3.1
  was published upstream. The pinned bootstrap (sha256 unchanged,
  verified byte-identical against the original pin) is now vendored at
  `3rdparty/get-pip.py` and every build consumer stages the vendored copy
  with pin verification instead of fetching the moving URL.
- Corrected execution producer-framework attribution: executions created
  for framework-project items and native collection operations now record
  their actual framework (pytest, robot, cypress, and so on) in the
  execution `framework` column instead of the legacy static `katalon`
  default. The column feeds webhook `framework` payload fields, the
  execution-history framework filter and filter choices, and the gate
  that restricts Katalon premature-termination log scanning to genuine
  KRE runs — all of which misattributed non-KRE executions before.
  KRE suite and repository-targeted executions are unchanged, and
  regression coverage now pins suite/item/collection attribution.
- Corrected Windows GoogleTest execution in monorepo framework projects:
  the staged Python run driver is now referenced relative to the framework
  project working directory instead of being invoked as if it were inside
  that directory. Previously a Windows worker running a project such as
  `gtest/` failed before the test binary started with
  `.to_gtest_run.py` not found; regression coverage now pins the
  `../.to_gtest_run.py` source-root reference.
- Corrected cross-platform Node toolchain path derivation for agentless
  SSH: the configured `npx` sibling `node`/`npm` paths now use the target
  platform's path syntax rather than the controller's. Previously a Windows
  controller dispatching to a POSIX SSH runner rewrote
  `/home/.../bin/npm` with backslashes, so Playwright/Cypress/Jest dependency
  preparation never started remotely; regression coverage pins both POSIX
  and Windows target shapes.
- Corrected the KRE browser token for Chromium Edge: selecting Edge now
  emits KRE's documented current-browser value `Edge Chromium` instead of
  the legacy `Edge` token, which current KRE rejects before execution. The
  legacy identifier remains explicitly Windows-only, and regression coverage
  pins the emitted command-line token.
- Corrected native framework collection across monorepo and agentless-SSH
  layouts: Node native collection now executes the collector with the node
  binary sibling of the configured npx (while dependency preparation uses
  the sibling npm), SSH node collection passes that node executable to the
  remote dispatcher instead of invoking the collector through npx, and
  gTest native collection now runs from the framework project root on both
  worker and SSH transports so project-relative executable globs resolve.
- Corrected native-collection report ingestion for agentless SSH evidence:
  collect.json is now accepted both at the worker artifact root and in the
  preserved remote `proj/src/<framework>/Reports` layout instead of being
  reported missing solely because of transport-specific artifact paths.
- Corrected Behave native collection parsing for current Behave output:
  the collector accepts the runner banner before the JSON document and the
  top-level feature-array schema, so valid collections are authoritative
  instead of empty untrusted inventory.
- Corrected Robot native collection path identity: Robot's absolute source
  paths are normalized to framework-project-relative portable paths before
  inventory reconciliation, preventing duplicate native rows that could not
  match statically discovered tests.
- Corrected native-collection outcome honesty: a collect.json lacking
  authoritative completion evidence still preserves inventory but now marks
  the collection operation incomplete with an explicit untrusted-result
  reason instead of presenting the partial collection as passed.
- Corrected framework monorepo execution during installed acceptance:
  Node framework dispatch now honors the documented FrameworkProject
  `project_root` when selecting the npm-ci/working directory (while keeping
  the legacy first-test-root fallback), Cypress `force sequential` is treated
  as serial rather than rejected as parallelism, and gTest local/SSH/Windows
  execution now runs from the framework project root so executables in
  `project_root/build` are found instead of being sought at the checkout root.
- Corrected Linux installer in-place upgrade/re-run ordering: managed
  testorchestrator services are stopped before the HTTPS-port preflight, so
  the service belonging to the installation being upgraded no longer makes
  every rerun fail as a port conflict. Unrelated port occupants still cause
  the installer to refuse the installation.
- Restored the execution-summary report query accidentally dropped during
  reporting cleanup. The Reports menu, comparison rows, CSV/export generation,
  saved reports, scheduled reports, sharing, and report browser routes now
  resolve the execution-summary contract again; the full reports-menu and
  comparison-filter regression files pass.
- Updated the Windows packaging pin assertion for the reviewed narwhals
  2.31.0 wheel so dependency packaging evidence matches the actual pinned
  offline dependency closure.
- Updated SSH key-loading compatibility for paramiko 5.x by removing use of
  the removed legacy DSA/DSS key class; supported Ed25519/RSA/ECDSA keys
  continue to load, and the live in-process SSH dispatch/check regression
  suite passes against paramiko 5.1.0.
- Corrected SSH dispatcher shell rendering to stringify environment,
  dependency-step, and executable argument values before `shlex.quote`; numeric
  or boolean values in a valid JSON run specification no longer raise `TypeError`
  or prevent remote run staging.
- Corrected PostgreSQL fresh/pre-migration login recovery: missing-table probes
  now recognize PostgreSQL SQLSTATE 42P01 precisely, roll back the invalidated
  transaction before subsequent recovery-path queries, and do not mask partial-
  schema column errors as missing tables. `/login` remains usable as the recovery
  path on an unmigrated PostgreSQL instance instead of failing with
  `InFailedSqlTransaction`.
- Hardened the self-extracting Linux installer against an interruption race:
  cleanup/trap handling is now armed before payload extraction and installer
  child startup, and tolerates a signal arriving before the child PID exists.
  A Ctrl-C/TERM landing in that narrow startup window can no longer leave the
  wrapper waiting for the full installer lifetime without cleanup.
- Corrected the SAML flow verification data to use the product's canonical
  32-character hexadecimal provider IDs; PostgreSQL's enforcing `varchar(32)`
  contract exposed that the tests were creating non-canonical hyphenated UUID
  strings even though SQLite accepted them.
- Corrected schedule target choices to use the same lowercase `repo:`/`plan:`
  prefixes accepted by the schedule target parser; mixed-case choice values
  could otherwise make valid repository or plan targets fail form validation.
- Corrected static-analysis correctness findings in execution, import,
  discovery, reporting, SSO, migration, installer, and packaging paths:
  invariant conditions, identical branches, dead assignments, imprecise
  exception handling, incorrect type annotations, accidental tuple
  unpacking in loops, redundant exception classes, and ambiguous regular
  expressions.
- Hardened service/install readiness: the HTTPS probe now verifies the
  endpoint through the generated local CA when present (or normal system
  trust otherwise) instead of disabling certificate and hostname
  validation. An incomplete installer payload that cannot create the
  application virtual environment now fails instead of continuing with a
  warning.
- Replaced insecure/plaintext or weak defaults identified by the scan:
  the Ubuntu git package mirror uses HTTPS, seeded runner workspaces no
  longer default to world-writable `/tmp`, and browser automation uses an
  explicit secure headless default.
- PostgreSQL migration/import internals: restored required source-URI
  binding in the copy path, removed false unused-code findings without
  changing migration semantics, simplified bounded revision parsing, and
  retained content-integrity checking behavior.
- Import/discovery robustness: import failure naming no longer shadows
  Python's built-in `ImportError`, Bruno metadata parsing avoids
  backtracking-prone regular expressions, and framework discovery source
  attribution is explicit rather than nested conditional expressions.
- Test-suite reliability: composite assertions were split so failures
  identify the actual mismatch; exception assertions now contain only the
  invocation expected to raise; monkeypatch/scoped patching is used for
  environment, module, class, and path mutation; and installer/discovery/
  reporting regressions introduced during cleanup were corrected.

## [2.8.0] — 2026-12-08

Note: early 2.8.0 development commits accidentally used `(2.0)` in their
commit-message prefixes. History is not rewritten; `feat(2.8.0)` /
`fix(2.8.0)` are used from the correction point forward. Branch, docs, and
release references were checked for the wrong `2.0-backlog`/`2.0` naming and
no such release-specific references remained in the tree.

### Added
- Fixed native-framework inventory reconciliation gap (defect #12): rows validated by native collection whose backing test disappears now become non-selectable with a removal annotation instead of staying apparently executable indefinitely; returning tests resurrect. Static preview candidates remain untouched. Regression-covered on SQLite and PostgreSQL.
- SAML 2.0 service-provider login (S4 agreed design, epic item 17):
  production wiring of the previously shipped validation module —
  provider configuration (IdP SSO URL, SP entity id, IdP signing
  certificate), SP-initiated AuthnRequest generation (HTTP-Redirect
  binding, unsigned per v1 decision), assertion consumer service
  consuming responses exclusively through the signxml validation core
  with InResponseTo enforcement, SP metadata endpoint, admin UI.
  IdP-initiated unsolicited responses are structurally rejected;
  first-login provisioning is least-privilege (tester) with linkage
  through the existing external-identity architecture.

- Collection execution selection + result navigation (U1 agreed
  design): running a product collection creates ONE logical run — a
  durable aggregator parent plus one unit child per member, fanned out
  through the existing unit-run machinery in a single atomic
  transaction. Sequential ordering is a hard guarantee via the parent
  collector tick: members beyond the first are held (seq_hold) and
  released exactly when all lower-order members are terminal —
  ordering, not fail-stop; member failure surfaces in the parent
  outcome rollup. Cancellation propagates parent-to-children through
  the existing machinery; held children are invisible to dispatch and
  redrive until released. Each execution links to its collection; the
  collection detail page lists member executions linking to standard
  execution detail views.


- Unified Test Tab: product collections are first-class tree citizens.
  Collections render as distinct tree nodes (separate from repo-sourced
  `.tsc` items), with portal CRUD over `collections_svc` — create,
  detail, membership add/remove, neighbor-swap reorder, delete — all
  project-scoped with server-side role enforcement (read-only roles
  denied at the POST boundary, not just in rendered UI). Run actions
  on suite/collection tree nodes post through the standard
  `run_discovered` pipeline — the tree is a launcher, not a second
  execution path.
- **Run-from-tree on the unified Test Tab (U1a).** Suite-level and
  collection-level nodes in the repository inventory tree now expose a
  Run action that posts through the standard discovered-item execution
  pipeline — identical validation, permissions and dispatch path as the
  run form. Non-selectable candidate suites never offer the action, and
  roles without launch permission never see it. The tree remains a
  launcher, not a new execution path.

- **SSO & authentication admin UI** — full provider management surface
  with honest working/unfinished provider badges, session-aware preview.
  (5d17f7bf)

- **System → Database status page** — active backend, redacted URI,
  migration/restart requirements; deliberately no runtime backend
  switcher. (dd07a60f)

- **Reports: chart loading/error/empty states** and filter-bar
  readability overhaul (uniform grid, visible focus ring, verified
  light/dark/narrow). (0166f67f, ad54ba61)

- **About page shows running commit and dev-mode/dirty badges** for
  truthful deployed identity. (8d6acf43)

- **SSO administration pages aligned with the design system** — standard
  field/button/card/table structure replaces the inconsistent raw layout.

- **Reports filter UI modernization** — the 15 lower-frequency filters move
  into a grouped, collapsible More filters panel (auto-opened with an active
  count when any are applied), explanatory filtering semantics collapse into
  a help disclosure, report metric cards render as a compact strip, and wide
  report content owns horizontal scrolling on narrow screens instead of
  pushing the whole document sideways.

- **Administration navigation is a persistent accordion** — the former Admin
  section is renamed Administration, closed by default instead of forced open
  on every page load, carries a visible expand/collapse indicator, and remembers
  the user's open/closed choice across navigation.

- **Reports export charts are included out of the box** — immediate and
  scheduled PDF/DOCX now embed charts rasterized server-side from the same
  Plotly figure definitions shown in the Reports UI, using the already-approved
  Pillow/DejaVu export assets rather than Kaleido, Chrome, Chromium, a runtime
  browser download, or browser-submitted images. XLSX retains native workbook
  charts where representable and uses keyed server-rendered PNGs for other
  figure types; CSV remains data-only. Every chart slot is represented, empty
  scopes receive a distinct no-data state, and rendering failure aborts the
  immediate export or marks the scheduled run failed rather than silently
  producing a chartless report. The optional Kaleido wheel payload/installer
  and the System health “Scheduled report chart rendering” section were removed.

- **PostgreSQL administrator UI workflow: configure, initialize, migrate,
  activate.** System → Database now provides the three-stage administrator
  workflow required for 2.8.0: PostgreSQL connection configuration with TLS
  modes (password stored in the Fernet secret store, redacted everywhere),
  Test Connection with actionable feedback, and table initialization through
  the real Alembic migration chain — never create_all. Populated, unmanaged,
  or incompatible-revision targets are refused rather than overwritten. After
  initialization, a separate Migrate SQLite Data to PostgreSQL button copies
  every table in dependency order inside a single PostgreSQL transaction with
  per-table progress, row-count verification, and integer-sequence
  realignment; the copy enters maintenance mode first so workers, scheduled
  jobs and ingestion cannot write during cutover, and the SQLite source is
  preserved untouched. Failure rolls back the transaction, keeps sanitized
  diagnostics (never the password), and defines the retry path: an empty
  rolled-back target can be re-initialized and retried, while a partial or
  uninspectable target is preserved for manual review with maintenance held —
  never silently cleaned or reused. Crash recovery classifies interrupted
  migrations by comparing source/target row counts. Explicit activation is a
  separate confirmed step that stages the restart-bound database.uri (mode
  0600) and pending marker; the next process start completes activation on
  PostgreSQL and lifts maintenance automatically, and abandonment is always
  available before restart. The toctl CLI migration command uses the same
  pgmigrate implementation as the UI.

- **SSO: Users → Add from connected directory (SCIM 2.0 discovery).**
  Administrator-only directory import: provider selection distinguishing
  login connectivity from directory/provisioning connectivity (an
  unconfigured directory is never rendered as an empty directory),
  paginated user search, individual/multiple selection, a preview
  classifying every entry (importable / already-imported / blocked),
  application-role and project-membership assignment before confirmation,
  and explicit confirm. Identity binding is the provider subject attribute
  (configurable, default externalId) — never email; local username
  collisions block rather than merge; already-linked subjects cannot be
  re-imported. The confirm step re-verifies every selected subject against
  the directory server-side — posted attributes are never trusted.
  Imported users sign in through their linked provider onto the same
  account (no duplicate provisioning), are editable through Users like any
  account, and every import writes an audit record. Providers with
  group-to-role mapping rules display the explicit interaction warning:
  login-time mapping re-evaluation is IdP-authoritative and overwrites the
  import-time role for matching users.

- **PostgreSQL migration safety: operation-bound interruption recovery.**
  Row-count equality alone can never prove an interrupted migration's
  target is the same operation's committed product — an unrelated database
  can coincide in counts. The copy now writes a unique per-operation
  marker into the target inside the same transaction; crash recovery
  requires the marker match before a count-matching target can become
  activation-ready. Markerless/mismatched same-count targets are preserved
  untouched with maintenance held and activation impossible.

- **LDAP / Active Directory client and directory import integration.**
  ldap3/pyasn1 dependencies consolidated from feature/sso-ldap commits
  0b77bc53 + 66e726b3 (exact pins, license texts, notices, LGPL
  corresponding source). New read-only LDAP client: TLS-protected
  service-account search normalizing entries into the same shape the SCIM
  import workflow consumes — directory_type "ldap" now flows through the
  same Users → Add from connected directory search/preview/assignment/
  confirmation/audit path rather than a second import experience.
  Authentication performs service-account lookup then a user bind;
  ambiguous/unknown users, empty passwords and entries without the stable
  subject attribute (objectGUID/entryUUID) are refused. Contract-tested
  against a fake connection layer; live-server and login-UI verification
  remain open.

- **LDAP / Active Directory login workflow and identity proofs.** Providers
  of type ldap are now creatable and configurable: server URL, base DN,
  service bind DN, username attribute, StartTLS preference — bind password
  only in the secret store. The real login route /login/sso/ldap/<id>
  performs service-account lookup then user bind over TLS, enforces
  exactly-one-user, empty-password rejection and stable-subject presence,
  and resolves identity through the same (issuer, subject) binding as
  directory import — imported users land on their imported account with no
  duplicate provisioning. objectGUID normalization (bytes / brace-string /
  plain) is shared identically by import and login. Correlation-change
  protection: when a directory username already carries a binding for the
  same issuer with a different subject, login is refused with an
  actionable error rather than duplicating the person; the admin edit form
  likewise refuses subject-attribute changes while bindings exist without
  explicit acknowledgment. Group-to-role mapping rules evaluate at login
  from memberOf with documented IdP-authoritative overwrite and deny
  support. Login-route proofs cover first-login provisioning, repeat-login
  stability, directory renames with stable subject, wrong/empty-password
  refusal, unknown-user refusal, assigned project access after login, and
  mapping overwrite/deny — fake-directory contract evidence, not
  live-provider acceptance.

- **OIDC S2: Entra ID and Google presets.** Preset selection now validates
  the issuer shape at save time — google accepts only
  https://accounts.google.com, entra requires the tenant-GUID v2.0 issuer
  form — with configuration guidance (redirect URI registration) shown in
  the provider form. Mis-typed issuers are caught at configuration time
  rather than at first login.

- **Frozen build: SSO dependencies included + fresh-instance login fix.**
  The PyInstaller spec previously shipped no SSO dependencies at all —
  ldap3, pyasn1, authlib, joserfc and signxml are now collected. Frozen
  verification: ldap3 executes inside the frozen installation (real socket
  proof), the LDAP login page renders, and /login no longer 500s on
  unmigrated instances (the provider query tolerates the missing table —
  login is the recovery path and must always render).

- **Project → Settings → CI Integrations.** Named, project-bound ingestion
  connections for all eight CI systems (Jenkins, Azure DevOps, GitHub
  Actions, GitLab CI, CircleCI, TeamCity, Bitbucket Pipelines, Harness).
  Management is restricted to Administrators and project-assigned Test
  Managers, enforced server-side on every route. Each connection owns
  exactly one ingest-scope credential locked to the project: cross-project
  submission is denied and audited, wrong-system metadata is rejected,
  rotation revokes the old credential instantly, deletion revokes the
  credential. Copyable pipeline snippets per system demonstrate pushing
  results even when the test step fails. Ingestion status (last verdict,
  job, build) is visible per connection. New migration i6c7d8e9f0a1
  (single head verified).

- **CI integration usability closure.** Pipeline snippets rewritten to the
  distributed client's real contract (`--token-file`, positional results,
  auto-detection with overrides); the zero-dependency client is now served
  from the installation at /system/integrations/client and shipped in the
  frozen payload. Proven end-to-end: connection created in the UI, token
  written to file, the actual client run as a subprocess against a live
  server — execution materializes, receipt status lands on the owning
  connection. Failed-test uploads succeed with client exit reflecting the
  upload only; snippets preserve the pipeline's own pass/fail. Receipt
  attribution is bound to the authenticated credential, never to
  client-declared metadata. Authorization policy demonstrated: Admin
  manages any project (membership ignored through role), Test Manager
  only assigned projects — for listing, viewing, rotation and deletion.

- **Login exception precision.** /login degrades to an empty provider list
  ONLY for the missing-table shape of unmigrated instances; live database
  failures surface loudly instead of hiding every SSO user's login path.

- **SSO: OpenID Connect login (S1, feature branch `feature/sso-oidc`).**
  OIDC provider configuration with discovery, mandatory PKCE/state/nonce,
  JWKS-verified ID tokens, subject-identifier account linking with explicit
  operator confirmation for takeover-sensitive cases, break-glass local-login
  guard (cannot lock yourself out), and login initiation/callback routes with
  the full validation chain. authlib 1.9.10 + joserfc 1.8.0 pinned exactly
  with license texts in the third-party notices.

- **SSO: SAML service-provider validation module (feature branch
  `feature/sso-saml`).** signxml-based validation with a 16-test negative
  suite covering signature wrapping, parser differentials, replay,
  wrong audience/destination/recipient, InResponseTo misuse, expiry,
  unsigned assertions, XXE, and fail-closed encrypted assertions.
  signxml 5.3.1 pinned exactly with license texts.

- **SSO: LDAP authentication dependency pinning (feature branch
  `feature/sso-ldap`).** ldap3 2.9.1 + pyasn1 0.5.1 pinned exactly with
  wheel SHA-256s and LGPL-3.0/BSD-2 license texts in the notices;
  distributed as loose replaceable files.

- **Collections (C1, feature branch `feature/collections`).** Collection
  schema foundation with CHECK constraints plus the service layer:
  validation, CRUD, and content-hash versioning.

- Backup/restore backend guard: restore now refuses on non-SQLite backends
  with a clear message pointing at database-native tooling (pg_dump), instead
  of risking a partially-applied transaction on foreign-key-enforcing
  databases. Backup creation remains available on every backend. Restore-
  exercising tests are marked `sqlite_only` in PostgreSQL verification mode.

- **Generated scheduled-report retention pruning (owner-approved policy).**
  The worker tick now prunes generated report files with admin-configurable
  limits: newest 30 files kept per schedule, files older than 90 days
  pruned (0 disables age pruning), and a 2 GiB total disk cap that — when
  reached — pauses new scheduled generation with a System-health warning
  and an audited cap event instead of deleting files to make room. Pruning
  touches only generated files and their run rows, never definitions or
  schedules; every deletion is audited with the schedule, file name, and
  reason (count/age); overlapping ticks cannot double-delete because each
  expiry is atomically claimed first, and a failed file delete releases the
  claim with a visible error without aborting the rest. Limits are editable
  in Admin → Reporting with the current disk use shown; System health shows
  use-versus-cap and the capped warning. Downloading a pruned file now
  returns a clear explanation pointing back to the schedule instead of a
  bare 404.

- **Reports main menu — starter report slices.** A new
  top-level Reports page provides a project-scoped execution-summary preview
  with period/state/outcome/environment/source-ref filters, aggregate outcome
  cards, a disclosed 5000-row limit, and CSV export. A second report type,
  pass-rate and duration trends, adds browser-rendered Plotly charts, a data
  table, and daily-row CSV export using the same scoped query layer. Trends use
  logical-run semantics so retries cannot inflate counts. A third report type
  ranks top-failing test cases and flaky candidates; the flaky heuristic is
  disclosed inline (at least three executed logical runs with both pass and
  failure/error evidence, ranked by a balanced-instability score). A fourth
  report type breaks non-passed logical runs down by explicit error kind,
  test-failure evidence, or an honestly uncategorized bucket. A fifth report
  type summarizes schedule reliability from final logical-run outcomes plus
  audited misfire, overlap-skip, target-unavailable and fire-failure events;
  zero-run schedules remain visible so silent schedules are not hidden. A
  sixth report type summarizes runner/runtime utilization using terminal
  execution attempts rather than logical runs because retries and partition
  units consume real capacity; busy time is clipped to the report window and
  capacity percentages use the configured dispatch ceilings without clipping
  over-100% evidence. A seventh report type groups results by plan,
  app-side suite, repository suite, or repository collection using immutable
  snapshot target identity; plan rows are explicitly member-execution rollups
  rather than whole-plan-run outcomes, and direct test/case targets are
  omitted and disclosed instead of being folded into a suite row. An eighth
  report type compares frameworks by terminal logical-run outcomes, parsed
  case pass rates (skipped excluded), duration, and project coverage; native
  collection operations are excluded as inventory maintenance and ambiguous
  legacy rows remain in an explicit unknown bucket rather than being guessed.
  A ninth Admin-only report summarizes global audit/compliance evidence with
  full-window event-type aggregates, actor/export counts, bounded detailed
  audit rows, chart, and CSV export; non-admin users cannot select or query it.
  Release traceability links visible release scope items to exact immutable
  binding/kind/path source targets and terminal logical-run evidence; ambiguous
  same-path bindings are never conflated, and the report explicitly does not
  claim requirement/issue traceability because no such link model exists yet.
  CSV rows carry the generated-at instant, viewer timezone, filter snapshot,
  and
  truncation metadata. The query layer is scoped to the signed-in user's
  visible projects before filtering; CSV export is audited and
  spreadsheet-formula-leading text is escaped.

- **Reports saved filter sets — first private slice.** Signed-in users can
  save the currently applied Reports filters under a private per-user name,
  apply them later, and delete them. The filter bar now also exposes the
  already composable suite, runner, and schedule filters; suite/schedule
  choices are project-scoped and runner choices are limited to runners whose
  current project scope can run at least one visible project. Release,
  created-by user, and exact commit-SHA filters are also exposed and compose
  through both raw execution-summary queries and logical-run reports. Custom
  from/to date ranges use the viewer's local calendar days, override the
  rolling day preset when both dates are valid, and apply consistently to
  execution, logical-run, utilization, schedule-event, and audit windows.
  Framework and framework-project filters use immutable execution snapshot
  attribution; app-side/legacy suite targets remain Katalon, unattributed rows
  stay explicitly unknown, and new repository executions snapshot the
  framework-project ID rather than guessing overlapping historical roots.
  Trigger-origin filtering uses the new explicit execution field: UI launches
  and retries are manual, scheduler fires are schedule, API creation/retries
  are api, and ambiguous historical rows remain unknown instead of being
  guessed from overloaded schedule links or actor names. A side-by-side
  comparison report measures two independently specified filter query strings
  as terminal logical-run sets, with run/case rates, durations, deltas, CSV
  export, unknown-key rejection, and project scoping enforced separately for
  each set. The execution-summary preview and CSV explicitly disclose rows in
  the unknown trigger bucket and repository-target rows that lack immutable
  tag snapshots; unknown remains a first-class filter option rather than being
  folded into manual. Plan, repository-collection, and runtime filters are
  first-class composable dimensions: plan membership and collection identity
  use immutable execution snapshots (collection binding/kind/path rather than
  mutable inventory rows), while runtime uses the frozen execution assignment.
  Side-by-side comparison now uses a structured visual filter-row builder with
  server-side key whitelisting and value suggestions instead of exposing raw
  query strings; legacy comparison links remain accepted as a compatibility
  fallback. Reusable saved report definitions can now be saved from the
  current report configuration, including comparison sets and custom-builder
  selections; definitions are private by default or shared with all signed-in
  users (never anonymous).
  The Reports UI separates My reports from Shared reports and supports open,
  rename/edit, duplicate/save-a-copy, update filters, and delete. Only the
  owner and Admins can edit or delete the original; viewer project scope is
  enforced at run time, dropped unsupported filters are disclosed, and create,
  publish, edit, delete, and definition export actions are audited. The
  earlier private filter-set rows are folded into private definitions by the
  migration while their legacy table remains as an additive backup copy.
  Expiring report share links are signed-in-user grants (never anonymous):
  only the token hash is stored, links expire after 1 hour–90 days, can be
  revoked, enforce the viewer's runtime project scope, and audit create,
  access, denial, and revocation. Saved definitions can also have CSV or native-chart XLSX
  background schedules; generation uses the definition owner's project scope,
  stores durable success/failure rows, provides owner/Admin-only downloads,
  and audits create/generate/download/delete events. A
  startup consistency guard refuses the obsolete short-lived project-scoped
  definition shape with a clear recovery message rather than silently
  reinterpreting it. Tag filters match
  whole immutable inventory-tag tokens captured in execution snapshots (all
  entered tags must match); mutable inventory rows are never re-read and
  legacy rows without snapshot tags remain unmatched rather than guessed.
  Filter keys and value sizes are
  server-side whitelisted, ownership is enforced on apply/delete, and save /
  delete actions are audited. Scheduled reports generate CSV, XLSX, PDF, or
  DOCX files. Scheduled XLSX uses native Excel charts where representable
  plus server-rendered PNG fallback otherwise; scheduled PDF/DOCX embed charts
  rendered server-side from the same Plotly definitions. Rendering failure is
  explicit rather than a chartless fallback.

- **Report run rollups for trend performance (backlog item 47).** A derived
  `report_run_rollups` table now stores one row per resolved logical run —
  final-attempt instant, outcome, duration, framework attribution, and
  pre-aggregated case counts including partition units — refreshed
  incrementally by the worker tick from a monotonic watermark with full
  retry-chain invalidation. The pass-rate/duration trend report uses it when
  every active filter is rollup-compatible and falls back to live chain
  resolution otherwise; viewer-timezone day bucketing, window semantics,
  capping, and truncation are unchanged and exact-output parity is pinned by
  tests. No execution history is deleted: retention pruning remains an
  owner-approved design decision, documented with connection-pooling
  guidance in the PostgreSQL audit document.

- **Schedule picker fed from the same inventory (Unified Test tab item 51).**
  The schedule target selector is fed from the same discovered-inventory rows
  as the Test tab tree, and the selectability semantics now travel with it:
  discovery candidates the tree badges as "not selectable" are visible in the
  picker with the same badge but cannot be added, add-all skips them, and the
  server rejects framework-project candidates at schedule creation/edit time
  with a clear error instead of failing later when the schedule fires
  (mirroring the dispatch gate). Legacy path-executed Katalon items are not
  gated, matching dispatch behavior. A pre-existing edit-schedule attribute
  error on the repository-target path was fixed; failed edits roll back
  without partial changes.

- **Custom report builder.** Signed-in users can compose a custom report from
  up to eight selectable chart, table, and summary sections sourced from the
  existing scoped reports. Selections are stored in saved-report definitions,
  survive sharing and scheduling, and are evaluated with the viewer/owner's
  current project scope. Audit-event sections are Admin-only and are dropped
  with disclosure for non-admin viewers. The composite CSV uses a controlled
  `section` column and remains the canonical numeric source for preview,
  PDF, DOCX, XLSX, and scheduled output; Plotly figure definitions are reused
  rather than reimplemented.


### Fixed
- Runtime creation silently coerced postman/bruno runtimes to KRE: the
  form-based registration path never persisted `runtime_kind`, so every
  non-KRE runtime created through it dispatched as katalon. Registration
  now carries the correct persisted kind; regression-covered live through
  the product endpoint. (7991eadc)

- Postman/Bruno executions could not find their collections: discovery
  scopes item paths to the framework project root, but the execution
  spec ran the engine in the bare checkout root — newman/bru exited
  "file not found" before writing any report (live failure bb:358). The
  exec workdir on both worker and SSH paths is now rebased to the
  framework project root, matching the discovery contract. The same
  commit fixes the native-collect `results_code` NameError that dropped
  collection results. (d9c6255b)

- Postman engine selection was ignored at dispatch: the runtime's
  configured engine (newman vs Postman CLI) was never read, so
  postman-cli runtimes were invoked with newman argv (`run` instead of
  `collection run`) and failed immediately. The engine is now resolved
  from the runtime configuration; regression-covered. (06022761)

- SSH report collection silently produced nothing for KRE: the remote
  report directory was never pre-created, and KRE does not create a
  missing `-reportFolder` — katalonc falls back to the project-internal
  Reports tree, so collection walked an empty directory and the run
  honestly reported incomplete with exit 0. The SSH dispatcher now
  pre-creates the resolved report directory; the pre-existing test that
  masked this defect (its fake runner created the directory itself) is
  covered by a faithful regression. (10df1283)

- SSH remote execution enforced no locale: a bare SSH session carries
  none, and Java runners then treat non-ASCII fixture paths as
  unmappable — Eclipse's project scan dies with `InvalidPathException`
  and the suite silently never runs (stall at 0/2, exit 0, results=0).
  Remote execution now exports `C.UTF-8` unless the spec overrides it.
  (ee0bdd14)

- LDAP connections did not validate server certificates: ldap3's
  `Tls()` default is `validate=CERT_NONE`, so ldaps binds accepted any
  certificate — a credential-carrying channel open to interception.
  (10df1283, superseded by the bonsai migration below)

- **Directory client migrated from ldap3 to bonsai** (owner-directed):
  beyond the CERT_NONE default, ldap3 2.9.1's vendored `match_hostname`
  backport fails IP-SAN verification entirely, and python-ldap has no
  Windows support. bonsai uses the platform-native LDAP/TLS stack
  (OpenLDAP on Linux, WinLDAP on Windows), validates certificates and
  hostnames correctly by default — including IP SANs — and ships
  win_amd64 wheels. Verified against the live acceptance fixture:
  strict-validated bind+search, wrong-password rejection,
  untrusted-certificate rejection, and product provider save/login.
  `pyasn1` (previously ldap3-only) is dropped; the offline vendored
  wheel set carries bonsai with its license notice. (65bf6c89)

- Installer downgrade guard now assesses the database actually in use.
  On PostgreSQL-backed installs the guard previously inspected only the
  legacy SQLite artifact — when absent, the verdict read as FRESH and
  the install proceeded with the active database never checked, so an
  older payload could be approved over newer data. `database.uri` now
  drives backend selection: PostgreSQL takes precedence, the stamp is
  read live through the pre-replacement payload's driver before any
  mutation, an unreachable or unverifiable active database refuses the
  install rather than falling back to the stale artifact, and
  diagnostics name the backend and reason without credentials. SQLite
  behavior is unchanged.

- Dispatch enforcement for removed inventory: items marked
  removed-from-source by discovery reconciliation (selectable=False) are
  now rejected with a defined, actionable error at every dispatch layer —
  collection validation, single-item dispatch gate, and create_execution
  — for legacy suite/collection kinds too, which previously bypassed all
  selectable enforcement and could attempt stale execution. Membership
  and ordering remain preserved; restoring the file resurrects the item.

- Installer: `web.env` regeneration now preserves operator-added
  environment lines (e.g. `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE` for custom
  CA trust) across reinstall/upgrade, and preserves the previously
  provisioned `TO_BUILDBOT_PB_PORT` first-boot seed instead of rewriting
  it to the hardcoded default — the generated file no longer contradicts
  the provisioned master. Installer-generated keys (paths, ports passed
  as arguments, endpoint wiring) still refresh to the current invocation;
  `TO_SECRET_KEY`/`TO_INSTALL_ID` preservation is unchanged. Acceptance
  findings: custom CA trust silently disappeared on reinstall; PB port
  reverted to 9989 despite the master being provisioned on another port.

- Discovery reconciliation (acceptance defect #10): re-syncing a
  repository no longer blanket-deletes the binding's discovered
  inventory. Unchanged items keep their row identity so collection
  membership, ordering and references survive re-discovery; new items
  are added without duplication; items removed from the source follow
  an explicit policy — collection-referenced rows are preserved but
  marked non-selectable (never apparently executable) and resurrect
  automatically if the source file returns, unreferenced rows are
  deleted. Katalon `.prj` discovery is now scoped to its own inventory
  and no longer wipes other frameworks' items; the framework-project
  discovery path applies the same removal policy. Failed discovery
  rolls the poisoned transaction back before recording status, so a
  database-level failure can no longer conceal itself behind a
  successful-looking sync.

- Corresponding-sources archive accuracy: `build_corresponding_sources`
  previously inferred the paramiko sdist version from the already-staged
  wheel and silently fell back to PyPI *latest* when wheels were not yet
  staged — ordering-dependent between the Linux and Windows builds, which
  shipped archives naming different paramiko versions (3.5.1 vs 5.1.0)
  under the same filename. Resolution is now pinned to the authoritative
  requirement (`paramiko==3.5.1`). The bundled third-party compliance
  document was stale in the same way: it carried a 2.5.0 header, listed
  paramiko 2.12.0, and omitted ldap3 entirely despite shipping its source
  archive; it now accurately reflects the shipped set (paramiko 3.5.1,
  ldap3 2.9.1 LGPL-3.0-only, fpdf2) under the correct product version.

- Windows release-build dependency reproducibility: Plotly's runtime
  transitives `narwhals` and `packaging` are now pinned explicitly in
  `requirements.txt` at the same versions carried by the vendored offline
  Linux wheelset. Windows packaging downloads requirements directly; leaving
  those transitives implicit allowed a newly published upstream wheel to
  alter executable installer content between otherwise identical release
  builds. A packaging regression now keeps the direct-download and offline
  dependency inputs aligned.

- Filter-bar readability at narrow viewports: the advanced-filters grid
  (`.adv-fields`) never collapsed to a single column below the 700px
  breakpoint while the primary filter bar did, leaving advanced controls
  at multi-column half width. The collapse rule now follows the base rule
  in source order — at equal specificity the later declaration wins, which
  is why an earlier-placed media query could never take effect.

- Delete confirmations on the CI-integration and collection danger-zone
  forms work again: both templates used inline `onsubmit` handlers that
  the Content-Security-Policy (`script-src 'self'`) blocks, so the
  confirmation silently never fired. Both now use the established
  `data-confirm` delegation. Found by the 2.8.0 acceptance campaign's
  template-CSP regression.

- The `kre-exec` CLI resolves its work directory from the application's
  instance path instead of the import-time constant — invocation evidence
  now lands in the correct instance in any environment that remaps the
  instance directory at runtime.

- Result-ingest safety: junit documents beyond the explicit 256 MiB
  supported parse bound are rejected as unsupported input and surfaced
  through the unparsable-evidence machinery (would-be PASSED downgrades
  to INCOMPLETE) instead of risking one heartbeatless blocking parse
  outliving the collection lease or exhausting memory.

- **Collection lease renewal now covers the normalize stage.** A report
  large enough for result insertion to outlast the 60-second collection
  lease no longer risks being redriven mid-pass while its collector is
  alive: the lease is renewed time-gated inside the insertion loop.
  Because each renewal commits, an interrupted normalize can now leave a
  committed partial result batch by design — replay reprocesses the
  remainder through the conflict-tolerant insertion path without
  duplication.

- **Re-collection content conflicts prevent a misleading pass.** When
  re-collection encounters result content that conflicts with rows
  already stored under the same identity, a would-be PASSED outcome is
  downgraded to INCOMPLETE with explicit error text, rather than
  reporting a green execution over inconsistent evidence.

- **Concurrent or replayed collection no longer duplicates artifacts
  and results.** When two dispatch worker processes scanned the same
  dispatched execution in the same tick window, both entered
  collection and every non-manifest artifact and parsed test result
  was persisted twice — inflating result counts and every downstream
  comparison and trend value. Collection ownership is now claimed by
  an atomic state transition, and artifact/result insertion is
  conflict-tolerant over new uniqueness constraints; reprocessing
  after an interruption no longer duplicates committed data. Exact
  duplicate rows already stored are reduced to one copy by the
  database migration — this removal does NOT repair previously stored
  inflated aggregates: report/chart rollup values recorded during the
  defect window are derived historical data and are not rewritten.

- **Stable report-source identity for parsed results.** Result
  occurrence numbering is now per report file with the source report
  path recorded on every row (`source_rel`), so a case's identity no
  longer depends on artifact discovery order, collection restarts or
  partial commits of other reports. Identical case names in different
  reports survive as distinct rows by construction, while replay of
  the same reports reproduces the same identity and cannot duplicate.

- **Abandoned collection claims are recovered.** A collector that
  dies after winning the collection claim no longer strands the
  execution: once its lease expires (lease expiry is the death
  signal — a live collector renews its lease through the pipeline and
  is never redriven merely for being slow), the execution is re-driven
  for collection with a bounded restart count; repeated crashes
  resolve to an auditable UNKNOWN rather than an infinite loop.
  Cancellation requests survive the re-drive.

- **Divergent re-collection is surfaced, never silently discarded.**
  When a replayed or concurrent collection pass encounters a stored
  artifact or result row whose meaningful content DIFFERS from what
  the pass just produced (the report changed between passes), the
  original stored evidence is kept and the conflict is surfaced in the
  execution error text and audit log — only exact-content replays are
  benignly skipped.

- **Cancellation requested during collection is honored.** A cancel
  that landed while the collection pipeline was already running was
  consumed by the pipeline's own state transitions and silently lost —
  the execution completed as if never cancelled. The terminal
  classification now re-reads the durable cancel intent, so a cancel
  during collection governs the terminal state; evidence collected up
  to that point is preserved.

- **Migration refuses to adjudicate conflicting historical records.**
  The idempotency migration collapses only byte-identical duplicate
  rows. Rows that share the new uniqueness key but differ in outcome,
  duration, error text or artifact metadata are evidence of genuinely
  different collection passes — the migration REFUSES with actionable
  diagnostics (execution id, path, row counts) instead of silently
  keeping one copy. Recovery: the diagnostics identify the affected
  executions; all rows are preserved untouched, so evidence can be
  exported from the artifact store first. Resolution then requires
  operator adjudication of the named duplicate rows at the database
  level (there is no product execution-deletion workflow today — that
  gap is recorded openly here rather than papered over), after which
  the migration can be re-run; the refusal is safe to retry because it
  changes nothing before the checks pass. Historical rows predating `source_rel`
  migrate with an empty source path and are never merged, because
  their pre-existing occurrence numbering already keeps them distinct.

- **Corrupted collected JUnit reports no longer risk silent green
  executions.** A report artifact that failed to parse was silently
  dropped during normalization — collected alongside passing reports it
  could hide failures and manufacture a passing outcome, and a
  malformed-only run became an unexplained incomplete. Parse failures
  are now surfaced in the execution error text with file and reason,
  audit-logged, and downgrade a would-be passing outcome to incomplete;
  well-formed non-JUnit documents collected as evidence (such as Robot
  Framework's native output.xml) remain legitimately skipped, and
  genuine test failures keep their failed verdict distinct from
  collection/infrastructure failure.

- **All non-comparison report types rendered execution-summary data
  (critical).** The comparison branch's trailing else in the report
  dispatch unconditionally overwrote the computed report, CSV and figures
  with execution-summary results for every other report type — wrong CSV
  columns, wrong charts and missing row keys across trends, failures,
  traceability, audit-compliance, framework comparison, target results,
  utilization, schedule reliability and custom reports. The comparison
  branch is now part of the dispatch chain, and the positional tuple
  contract was replaced with a named result structure so adding a field
  can never silently misalign a caller again.
- **Saved reports section hid the result of saving.** The collapsible
  saved-reports section never reopened after a save, so the report the
  user just created — and its actions — were invisible until manual
  expansion. The section now opens whenever definitions exist or one is
  active.
- **Report exports broken by arity mismatch.** The CSV/PDF/DOCX/XLSX
  export consumers still unpacked six values after the comparison
  disclosure work extended the report computation result — every export
  raised before producing output. Fixed with the named-structure
  refactor above; export batch rerun in full.

- **Comparison report filter rows silently dropped.** Filter keys outside
  the supported set and duplicate keys were silently discarded or collapsed
  last-wins when building comparison reports, so the rendered filter rows
  no longer matched the submitted ones with no explanation. Drops and
  duplicate collapses are now disclosed per filter set in the rendered UI;
  nothing applied is invisible and nothing rendered is unapplied.
- **PostgreSQL `exec_run_uuid` partial-unique index not propagated to
  already-initialized databases.** The corrective edit of the original
  migration only reached databases initialized afterwards; existing targets
  kept the defective bare-unique index that rejects repeated empty
  `run_uuid` values. New revision `j7d8e9f0a1b2` drops and recreates the
  index with the intended `postgresql_where` predicate — repeated empty
  values allowed, duplicate non-empty values still rejected — verified on
  the live upgrade path.
- **Test-isolation hardening for the development checkout.** Pytest
  sessions now write per-session guard sentinel files into the checkout
  root; while any live sentinel exists, subprocesses — including fully
  cleared-environment children — cannot resolve the owner instance path.
  Overlapping sessions cannot strip each other's protection, stale
  sentinels from crashed sessions provably go inert, and normal startup
  outside test sessions is unaffected. Release workflows fail the build
  if sensitive incident blob ids or paths are reachable from the branch.
- **Frozen offline install missing pinned wheels.** The vendored wheelset
  was never refreshed when the SSO dependency chain landed: `authlib`,
  `joserfc`, `signxml`, `ldap3`, `pyasn1`, `psycopg[binary]` and
  `typing_extensions` exact pins (plus transitive wheels) were absent, so
  offline installation of the frozen artifact could not satisfy the pinned
  requirements. The wheelset is now complete against the pinned
  requirements closure and the build-time validation passes offline.

- **PostgreSQL activation restart bricked the installation (frozen-install
  verification finding).** The migration copy wrote the
  `pg_migration_operation` marker as a bare hex token instead of the
  JSON-encoded form the settings store contract requires, so
  `all_settings()` raised on every request after the activation restart.
  The marker is now written JSON-encoded; the readers tolerate exactly the
  legacy raw-token form for that one key so installations already migrated
  by the defective build still boot and complete recovery, while unrelated
  settings corruption still raises instead of being silently masked.
- **Migration target reconfiguration deadlock.** Saving a new target while
  a migration/maintenance operation was active silently rewrote the
  recovery state (operation id, progress, fingerprint), after which the UI
  deadlocked: migration refused ("maintenance active") and abandon refused
  ("no operation waiting"). Reconfiguration is now refused while the
  operation is unresolved, with the supported resolution paths (activate
  and restart, or explicit abandon) named in the message.
- **Installer/CLI upgrade overwrite-defense self-match.** The defense
  matched any process merely mentioning the payload path — including the
  installer's own invoking shell — falsely blocking installation. Only
  genuine occupancy (executable, script or working directory inside the
  payload tree) now triggers the refusal; regression coverage proves both
  the false-positive case and the positive protection case.

- **Ingestion discarded parsed results (critical data-correctness).** The
  CI ingestion API parsed junit XML then discarded the parse — every
  ingested execution stayed a QUEUED/NONE husk, leaving Reports tables
  and charts empty despite successful pushes. Ingestion now materializes
  exactly like the import-confirm path. (0166f67f)

- **Report rollup watermark lost backfilled/delayed pushes.** The
  watermark advanced by junit build-time, not arrival-time — any CI
  result finishing earlier than the current watermark (backfills,
  delayed agents) was permanently invisible to reports. Fixed with an
  inclusive watermark rewind wired into both backfill-capable write
  paths; same-timestamp boundary loss (random hex ids losing the
  ordering coin flip) fixed in the same change set. (d1b438a7, b7d0513f)

- **Operational Logs 500 on create_all-initialized instances.** logs.py
  was never imported by the application factory, so the table silently
  never existed outside migration-built installs. (c40cbc39)

- **sso_mapping validated against a stale role list** missing the `po`
  role and carrying the nonexistent `viewer` — real cross-slice defect
  found via the new SSO admin UI. (5d17f7bf)

- **Ingest client: `--help` crashed with IndexError** when the positional
  arg was absent; added `--system/--job/--build` manual overrides so
  provenance detection is no longer env-only. (59069966)

- **external_identities.user_id was String(32) referencing Integer
  users.id** — sqlite-tolerated, fatal on PostgreSQL (both 13 and 18):
  the migration chain could not complete on PG at all. Corrected to
  Integer in migration and model; pre-fix sqlite divergence documented
  as intentional in docs/postgresql-support-policy.md. (73178084)

- **Frozen `toctl web` never started the public HTTPS tier** — the
  Cheroot frontend lived only in wsgi.py's __main__, so a frozen
  installed package was unreachable by any browser. Serving logic
  extracted to frontend.serve_production() shared by both entry points.
  (b3a391ea)

- **Frozen install dropped `--https-port`** — printed in the success URL
  but never written to web.env, silently reverting custom-port installs
  to 443. Now persisted like the legacy installer. (0b9a81da)

- **Backup creation poisoned its own transaction on PostgreSQL.** The
  alembic-revision probe inside the backup payload builder swallowed
  errors with a bare except — harmless on SQLite, but on PostgreSQL any
  probe failure aborts the whole transaction, so every subsequent
  statement in the backup request failed with InFailedSqlTransaction
  and no .tobackup could be created. The probe now runs inside a
  savepoint so failure rolls back only itself.

- **Runner capacity could be over-subscribed on PostgreSQL (critical
  concurrency).** The atomic assignment/claim conditional UPDATEs
  evaluate their active-count subquery against a statement-start
  snapshot under READ COMMITTED: two dispatchers racing one remaining
  slot on different executions both counted zero active and both won,
  then deadlocked each other's launch claims. SQLite's single-writer
  lock had serialized the statements and masked this entirely. Capacity
  admission now locks the runner row FOR UPDATE first, so the loser
  waits for the winner's commit and re-evaluates against committed
  state; verified by the multi-process contention suite passing on
  PostgreSQL 18.

- **Frozen installer never shipped the worker-download assets.**
  `toctl install` copied only app/, 3rdparty/ and deploy/ — packaging/
  (Windows worker installer, Linux worker tarball, corresponding
  sources) never reached installed payloads, so the Admin-UI worker
  download rendered the not-bundled state on every frozen install.

- **Packaging asset resolution was not layout-aware.** The download
  routes looked for packaging/ only beside the application package —
  correct for source-tree installs, never correct for the frozen
  onedir layout (app/_internal/testorchestrator). Resolution now
  searches upward through the install-layout candidates.

- **PostgreSQL verification-fixture portability, batch 2.** Report
  serving, secret-scope acceptance, reporting-labs and setup-readiness
  fixtures seed real parent project/runner rows instead of dangling
  identifiers PostgreSQL rightfully rejects; inherently sqlite-scoped
  tests (raw sqlite3 driver concurrency semantics, sqlite-file update
  backup requirements, sqlite-file migration inspection) are honestly
  classified sqlite_only and skip in PG verification mode rather than
  being rewritten to fake portability.

- **PostgreSQL verification harness lifecycle.** Per-test PostgreSQL schemas
  now model the SQLite database-file semantics correctly: restarting an app
  on the same test database preserves data, using a different test database
  name isolates it, and independent worker subprocesses can attach to the
  intended shared test schema instead of dropping it underneath the parent.
  Test engines are explicitly disposed and per-test schemas are cleaned up
  after use, preventing the hundreds of idle PostgreSQL backends and schema
  leakage that OOM-killed the PG18 verification cluster. SQLite behavior is
  unchanged.

- **PostgreSQL migration-evidence portability.** Migration regression tests
  no longer bypass the application database with SQLite-only file engines,
  SQLite PRAGMA inspection, URI filename parsing, or integer boolean binds.
  The same migration checks now run dialect-correctly on SQLite and
  PostgreSQL; verified focused batches pass on both backends.

- **Execution-target removal on foreign-key-enforcing backends.** Removing a
  runner after its active work finished now dissociates the terminal execution
  rows that reference it before deleting the target, so PostgreSQL enforcement
  no longer makes completed history an accidental permanent block. Active
  executions still block removal exactly as before.

- **PostgreSQL verification-fixture portability.** Regression fixtures that
  previously inserted dangling runner/project/schedule identifiers under
  SQLite now seed real parent rows; schedule-fire failure injection uses a
  valid target with an injected dispatch failure; timestamp assertions
  normalize aware/naive storage representations; operational-log tail requests
  URL-encode timezone-aware ISO instants; and concurrent creation of the
  intentionally shared multi-process PostgreSQL schema treats duplicate-schema
  races as success. The focused 17-test batch covering these cases passes on
  both SQLite and PostgreSQL 18.


- **Windows embedded Buildbot workers now ship a complete pywin32 runtime.**
  The Windows package bundles the declared pywin32 dependency and exposes its
  `win32` module directories to the embedded Python runtime. The installer
  verifies `win32api`, `win32service`, `win32event`, `pywintypes`, and
  `pythoncom` using the packaged interpreter during installation, preventing a
  web/master-only installation whose embedded workers silently cannot start.

- **Windows controller and worker execution-path corrections.** Windows SSH
  dispatcher steps now use Windows command syntax, POSIX probe bytes are not
  mangled by Windows text translation, artifact collection preserves independent
  worker output, and evidence download paths are contained to the intended
  artifact archive. These corrections affect only the execution/packaging paths;
  no public execution-state format was changed.

- **Framework project-root execution corrected for Python frameworks.** pytest,
  pytest-bdd, and behave executions now run from the configured framework
  project root rather than the bare repository checkout, matching discovery.
  Nested project roots containing spaces or non-ASCII characters are supported.
  Postman/Bruno had the same correction earlier in this release series.

- **Local non-KRE framework runtimes can complete execution readiness.** The
  readiness probe is no longer incorrectly restricted to remote runners, so a
  valid local pytest/behave-style runtime can reach `ready-execution` through
  the normal validation flow.

- **Runner-capacity edits now synchronize generated Buildbot configuration.**
  Changing a runner's maximum slot count through the portal updates the
  generated worker target configuration, preventing stale capacity from being
  enforced after the edit.

- **Application logging is preserved across migrations and frontend startup.**
  Alembic migration execution no longer displaces application logger
  configuration, and installed frontend startup keeps migration/runtime logs
  available for troubleshooting.

- **LDAP/Active Directory production corrections.** Directory discovery now
  uses the configured provider connection settings, LDAPS certificate and
  hostname validation remain enforced, and unreachable-directory connection
  attempts are bounded so an outage produces a timely authentication failure
  instead of an unbounded wait. Positive authentication, directory search,
  least-privilege bind use, group-to-role mapping, disabled-account and
  wrong-password rejection, unknown-CA/hostname-mismatch rejection, and outage
  recovery were acceptance-tested through the Linux product path.

### Installation, upgrade, and compatibility notes

- The Windows installer remains **unsigned**. Windows SmartScreen or
  unknown-publisher warnings are expected; verify the published SHA-256 before
  installation rather than disabling operating-system protections.
- Linux and Windows installers preserve existing configuration and secrets
  during supported replacement installation. The installer refuses unsafe
  downgrade/replacement when the active database cannot be assessed.
- Buildbot 4.3.0 corresponding-source archives accompany both platform
  packages because worker components are bundled for portal-side download.
- PostgreSQL support remains constrained by the documented database support
  policy; do not treat development or acceptance verification as a blanket
  guarantee for every production topology.
- The login redesign is deferred to 2.8.1 and is not part of this release.

### Known limitations

- Windows-hosted LDAP/LDAPS smoke is an accepted coverage gap for this release;
  it is not claimed as passed. AD/LDAPS acceptance was performed through the
  final-source Linux product path against an isolated Active Directory fixture.
- Installed behave acceptance was performed on Linux. Windows behave execution
  is not claimed as release acceptance evidence.


### Documentation

- **PostgreSQL application-database audit started.** Documented the existing
  `TO_DATABASE_URI` entry point, SQLite-specific JSON/locking/updater risks,
  migration verification requirements, and the unresolved owner-approved
  driver dependency decision. PostgreSQL is not yet a supported production
  database option and no driver dependency was added.

- **PostgreSQL portability fixes without new dependencies.** SQLite-specific
  database code now uses dialect-aware helpers: JSON extraction compiles to
  SQLite `json_extract` or PostgreSQL JSONB operators according to the active
  dialect; schedule claiming recognizes PostgreSQL lock SQLSTATEs in addition
  to SQLite locked/busy text; the updater rejects non-SQLite application
  databases with a clear unsupported-backup error instead of treating the
  connection URI as a filename; datetime window binds use naive UTC on SQLite
  and aware UTC on `timestamptz` across reports, dispatch, schedules, log
  export, and API filters. Verification is static/dialect-level only — no
  PostgreSQL server was available, and live verification remains required
  before PostgreSQL can be claimed as supported.



### Dependencies
- Upgraded for 2.8.0 (security/bug-fix currency; validated on sqlite +
  PostgreSQL matrices, SAML/SSO negative paths, offline install,
  Windows payload build): certifi 2026.10.23→2026.11.20,
  charset-normalizer 3.5.2→3.5.3, boto3/botocore 1.44.10→1.44.18,
  dulwich 1.2.21→1.2.22, fonttools 4.68.0→4.69.1,
  SQLAlchemy 2.1.8→2.1.9, argon2-cffi-bindings 26.1.0→26.2.0,
  lxml 6.1.3→6.2.1, plotly 7.1.0→7.2.0, psycopg 3.2.13→3.3.9,
  cryptography 50.0.2→51.0.0, authlib 1.9.10→1.9.11,
  signxml 5.3.1→5.4.0 (additive upstream ML-DSA support; no change to
  the validation paths in use — post-quantum work itself remains
  deferred post-2.8.0).
- Held back with concrete reasons: paramiko 3.5.1 (4.x/5.x remove
  DSSKey — the agentless key-loading chain accepts legacy DSA-target
  keys; support is not dropped silently — and pull in invoke as a new
  core dependency), python-dateutil 2.9.0.post0 (botocore 1.44.18
  pins python-dateutil<3.0.0 — hard incompatibility), joserfc 1.8.0
  already current.

## [2.7.0] — 2026-11-27

Released on `main` from the merged repository-discovery branch.
Schema changes so far: `projects.retention_json`
(project-level retention overrides); earlier 2.7.0 migrations add
`framework_projects`, `discovered_items` framework/selector/
provenance columns, `artifact_stores`, and discovery fingerprints.
New migration `n2b3c4d5e6f7` adds `secret_refs.scope_json` +
`migration_pending`; `o4b5c6d7e8f9` adds
`runtime_connections.licensing_mode` / `license_refs` /
`license_server_url`; `p5c6d7e8f9a0` adds `api_tokens.expires_at`.

### Added

- **Test tree view (Test tab default — owner decision, recorded).** Read-only inventory tree —
  collection → suite → test cases — with per-level counts, repo badges
  (repository-defined items refreshed on sync), per-framework
  granularity labels (Cypress is file-level only), stale-member badges
  (render-time diff against the current inventory, warn-only — entries
  are never dropped), and last-result badges from a single rollup
  query. Keyboard-navigable (ARIA treeview: arrows, Enter/Space,
  `aria-expanded`, roving tabindex). All discovered content is escaped.

- **Schedule target kinds.** Katalon schedules target a test suite, a
  test suite collection, or a plan — matching the run form. Other
  frameworks target a discovery selection or a plan. The item picker
  filters by kind; collections show member suites and run mode
  read-only. The server validates kind match and rejects mismatches
  with a clear message, ignores picker values for plan targets,
  requires at least one target, and never fails validation silently.
  Timeout/overlap examples state collection semantics (timeout covers
  the whole collection run; a collection is one run for overlap).
  Legacy projects without framework-project rows still offer
  `katalon`; old schedules open, save and run as before.

- **Schedule form per-framework fields.** Jest (test path/name
  patterns), Postman/Newman (collection, environment, folder,
  iterations) and Bruno (collection folder, environment, tags) join
  the framework selector; values map onto the execution-native run
  config the dispatch layer already consumes. Switching framework
  never carries hidden foreign values; the server rejects foreign
  fields by name.

- **CI API token expiry (P3.13).** Optional `expires_at` — default 90
  days at creation, adjustable 1–3650 days, explicit never-expires
  opt-out. Existing tokens migrate to NULL and stay valid. An expired
  token is denied like a revoked one, the denial is audited, and the
  integrations page surfaces expired / days-left (warning ≤14 days) /
  never distinctly. Migration `p5c6d7e8f9a0` (additive, rollback
  verified).

- **KRE licensing modes — online / offline / private.** A KRE runtime
  now declares its licensing mode explicitly
  (`runtime_connections.licensing_mode`, migration
  `o4b5c6d7e8f9`): `online` keeps the existing `-apiKey` credential
  contract (unchanged for all existing runtimes); `offline` needs no
  API key and instead uses genuine Katalon-issued `.lic` files in the
  execution account's `~/.katalon/license` — either
  operator-provisioned or managed through new `license`-kind secrets
  delivered per-run and installed under a `to-<sha>.lic` ownership
  prefix (operator files never touched, `.to_managed` ledger,
  persistent across runs); `private` emits `-serverUrl=<url>`
  alongside the API-key credential. The missing-credential dispatch
  gate is licensing-mode aware, and the **local dispatch path gains
  the gate it previously lacked**. There is deliberately no "hybrid"
  execution mode — hybrid deployments run online- and
  offline-configured runtimes side by side. The readiness probe
  reports the actual execution account, license dir, .lic inventory,
  and managed-marker state without attempting activation. See
  `docs/kre-licensing-modes.md`.

- **Credential authorization scope.** `runtime`-kind secrets now carry
  a grant list (`scope_json`) matching project / runtime / runner
  identities; every dimension is a list — non-empty must contain the
  identity, empty is a wildcard. Dispatch denies resolution with a
  machine-readable `credential-scope` error when no grant covers the
  execution, checked at claim time so revocation is effective. New
  secrets default-deny; saving a `credential_ref` on a runtime records
  a pending association which never bypasses enforcement. Admins edit
  grants on the Secrets page; migrating secrets get grants derived
  from their concrete existing runtime associations (restricted
  `allowed_projects` are preserved inside the grant) and are flagged
  `migration_pending` for review — no automatic broadening.

- **Repository discovery + framework projects.** A Git binding can
  carry named framework projects (`pytest`, `robot`, `playwright`,
  `cypress`, `jest`, `gtest`, `behave`, `pytest-bdd`, `postman`,
  `bruno`, `katalon`). Each project selects its discovery adapter;
  items carry framework, selector (`node_id`), granularity, and
  provenance (`static` preview vs `native` worker collection).
  Candidate items are never executable until validated.

- **Execution-level runtime readiness.** Toolchain probing
  (ready-discovery) is now distinct from execution readiness
  (ready-execution): the (runtime, project) pair must validate —
  association, framework compatibility, validated discovery, engine,
  workspace permissions, browser/plugin evidence, and a result
  ingestion path. Dispatch refuses non-KRE runtimes without current
  per-project evidence; `native_collect` discovery keeps the
  toolchain-only gate. Invalidation on probe results, runtime edits,
  and project-association changes. UI explains every state and offers
  the Validate-for-project action. KRE's existing flow is unchanged.

- **Artifact stores (durable results/artifact storage).** Per-project
  destinations of kind `local` / `mounted` / `s3` with display name,
  per-kind config, active/retire lifecycle, and connection testing.
  S3-compatible stores support endpoint, bucket, prefix, credential
  reference (secrets store only — never inline), and a custom CA
  bundle constrained to administrator-approved roots. Historical
  artifacts keep their original store reference and stay retrievable
  after destination changes.

- **Object Storage Provider selector.** The artifact-store form now
  offers Amazon S3 / Azure Blob Storage / Google Cloud Storage /
  Other S3-compatible with per-provider fieldsets and a store-edit
  flow. Azure Blob uses the documented REST API (Shared Key or SAS,
  no new dependency — `requests`); GCS uses its official XML-API/HMAC
  interop on the existing boto3 stack. Live PUT/GET against Azure/GCS
  is not covered by an emulator on this environment — see the storage
  verification report.

- **Native GoogleTest execution on Windows workers.** The POSIX-only
  gate is removed: Windows PB workers now run gtest suites through a
  staged Python driver (`.to_gtest_run.py`) executed by the runtime's
  configured interpreter — subprocess argv lists (no cmd quoting),
  per-binary `--gtest_filter`/`--gtest_output=xml` runs, sha256
  build-manifest, prepare/configure/build steps, `fail_if_no_test`
  probing, list-tests support, and exit codes matching
  `classify_exit`. Execution uses the `posix=False` spec path —
  Job-object kill-on-close semantics on cancel/master-loss, no sh
  or pidfile dependency. The runtime's `executable_path` is the
  interpreter (e.g. `C:\Python312\python.exe`); the test binary comes
  from discovery/selection as before.

- **Runtime concurrency enforcement.** A KRE runtime's saved "Max
  parallel sessions" is now effective at dispatch: executions beyond
  the cap stay queued with a capacity reason instead of starting
  uncontrolled processes. The cap is checked under the same atomic
  claim as runner slot assignment, so simultaneous submissions cannot
  over-admit; capacity is only released on confirmed termination or
  explicit reconcile — an SSH disconnect never frees a slot. Configured
  capacity stays distinct from KRE license entitlement, which the
  product does not probe. Verified end-to-end on both supported
  topologies — agentless Linux SSH and a Windows PB worker running
  as SYSTEM/session-0 — with controlled synthetic launchers:
  simultaneous submissions, real overlap (process evidence), queueing
  at capacity, cancel and timeout isolation, connection/worker
  interruption without duplicate dispatch, per-execution credential
  ACLs and cleanup, zero orphaned processes, and serialization when
  the cap is set to one.

- **Separate retention policies.** Artifact files and execution
  metadata/parsed summaries now have independent retention (global
  defaults + per-project overrides; operational logs keep their
  existing separate setting). Preview-affected-records before
  enabling destructive policy, explicit confirmation for sweeps,
  audit records on every cleanup. Active executions, in-flight
  transfers, and unverified staged files are never deleted. Expired
  artifacts render as `expired` state — never unexplained
  missing-file errors; the execution summary remains available.

### Changed

- **`authoring.cleanup_abandoned` is wired into the reconcile loop** —
  f00557d8 added it with tests but never invoked it; abandoned drafts
  accumulated forever. Only user-abandoned drafts are touched.
- **`.run` installer build default tracks the current release** — the
  hardcoded 1.9.0 fallback silently wrapped a stale payload; the
  default is now derived from `release/release.json`.

### Removed

- **`adapters/updater.py` placeholder seam** — unwired
  `NotConfiguredError` stub; the real updater lives in
  `testorchestrator/updater.py` with the full verify/drain/apply/
  activate/health-check flow.

### Fixed
- **Windows KRE cancellation/process-tree kill.** The PowerShell
  credential launcher set `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` through
  a nested-struct member assignment, which PowerShell writes to a copy;
  the limit silently remained zero and a force-killed wrapper could
  leave the KRE child alive. The launcher now copies the nested limit
  struct out, mutates it, and copies it back. Verified on the Windows
  acceptance guest: `taskkill /F` on the wrapper killed the child,
  removed the staged credential before launch, and leaked no fixed-key
  material into wrapper output. Regression coverage pins the copy-back
  contract.

- **Windows controller upgrade preserves install identity and sessions.**
  The NSIS installer rewrote `testorchestrator.env` before invoking
  `init_env.py`, erasing the existing generated `TO_SECRET_KEY` and
  `TO_INSTALL_ID`; every upgrade regenerated them and invalidated
  sessions/install identity. Deterministic installer wiring is now
  merged into the existing env file, preserving generated secrets and
  operator-added lines while still updating installer-owned keys.
  Regression coverage pins the merge behaviour.

- **Upgrade blocker — installer payload-copy defense (owner ruling from
  the production-like 2.6.0 upgrade cell).** A service unit missing
  from the documented stop list (`testorchestrator-buildbot-ssh`)
  survived the upgrade procedure, held the payload python busy, and
  the copy crashed mid-write — a half-written hybrid install with all
  services down. Both installers (source `scripts/install.py` and
  frozen `toctl install`) now stop every active `testorchestrator-*`
  unit themselves before copying, scan `/proc` for any process still
  referencing the payload tree, and refuse to write until it is
  stopped — no more brick-by-partial-copy. Regression tests
  `tests/test_installer_upgrade_defense.py` (8/8). The Admin Manual
  upgrade procedure gained the missing unit, a post-stop survivor
  check, and a description of the installer safety net.

- **D-NODE-SUBDIR-WORKDIR — node framework execution in monorepo
  subdirectories.** The execution workdir, the `package-lock.json`
  check and spec paths now follow the framework project root
  (`fp.test_roots`) instead of the repository root — jest in a
  monorepo subfolder runs `npm ci` and the CLI in the correct
  directory, with spec paths rebased. Also fixes a pre-existing latent
  crash in the deps-step builder (`run_config` read as a method).

- **Native collection in monorepo subdirectories.** The collector
  script (`.to_collect.js`) is referenced relative to the actual
  execution workdir — previously it was staged at the source root and
  missed with MODULE_NOT_FOUND whenever the project sat in a
  subdirectory.

- **Native collection inventory paths.** Node collectors emitted
  absolute worker-local paths which ingestion stored verbatim,
  polluting inventory with unusable rows. Collectors now emit
  framework-root-relative paths, and ingestion re-prefixes the project
  root for monorepo layouts so native rows merge with static rows.

- **Native collection outcome reflects the operation.** A successful
  collection ended INCOMPLETE because junit aggregation over zero
  cases cannot pass; the outcome now reflects ingestion success.
  Ingest errors were additionally written to a nonexistent attribute
  and silently dropped — they are persisted in `error_text`.

- **Execution snapshots always pin the source sha.** A headless or
  API caller that omitted `source_sha` produced executions with no
  reproducibility pin; the binding's synced sha is now pinned by
  default.

- **Readiness probes advance without UI interaction.** Probe
  completion was processed only when someone opened the
  infrastructure page — an unattended install could never become
  ready. The worker maintenance loop now polls pending probes every
  tick.

- **Probes detect npx-incompatible runtime executables.** A
  node-framework runtime pointed at `node` instead of `npx` passed
  the PATH probes but died at dispatch (`bad option: --no-install`).
  The probe now tests the configured executable with the exact
  invocation shape dispatch uses and fails readiness with a clear
  message.


- **D-ARTIFACT-SUBDIR — artifact collection now follows the execution
  workdir.** The node-framework exec spec hardcoded
  `report_src="src/Reports"`, but subdirectory frameworks (Bruno at
  its collection root, nested monorepo layouts) write reports inside
  their workdir — nothing was ever uploaded and every such run falsely
  ended INCOMPLETE despite the test CLI passing. `report_src` now
  follows the execution workdir. Regression test
  `tests/test_report_src_workdir.py`.

- **Native collect refusal for collector-less frameworks.** Bruno,
  Katalon and Postman have no collector script — a native collect
  request previously failed deep in the pipeline and poisoned the
  framework project's `discovery_status` to `failed`, blocking all
  later dispatch. Collect is now refused early with a clear message
  pointing at static discovery, the refusal never touches
  `discovery_status`, and a pinned test loops over every
  collector-less framework. Jest native collect runs `deps_prepare`
  first (npm ci **without** `--ignore-scripts` — install scripts
  execute; explicit admin action only, same role gate, audit event
  with lockfile hash, timeout caps and lockfile requirement as the
  dispatch path). With deps preparation off, collect fails clearly —
  except when `node_modules` is vendored in the repository, the
  documented exception — and never silently skips the install.

- **POSIX probe scripts — syntax regression guard.** The Bruno probe
  carried a stray `)` that failed `sh -n`; all six POSIX probe scripts
  are now syntax-checked by `tests/test_probe_script_syntax.py`.

- **ISS-023 — cancel intent now governs the terminal state across
  Buildbot retries.** A cancel racing a retry could be lost: the retry
  completed with passing results and the execution reported
  `completed`/passed despite the operator's cancel. The classification
  captures cancel intent before the collection pipeline, clears
  contradictory unrequested-abort text, and refreshes the row before
  reading intent (a heartbeats-stale row could misclassify a requested
  cancel). Verified live on Linux ssh transport: queued, dispatched,
  running and mid-retry cancels all end `canceled` — the mid-retry
  cell (`7aaaf9e5849e`) killed the dispatcher mid-run, the cancel won
  the retry window and no retry ever ran.
- **ISS-024 — ssh remote workdirs are bounded.** `to_ssh_exec` never
  removed per-execution remote directories; 1.5G accumulated on the
  acceptance guest filled /tmp and broke SFTP staging. Workdirs are
  removed after collection (success, failure, confirmed cancel) and a
  preparation-time sweep removes stale marker-carrying siblings older
  than 24h — foreign directories are never touched; `keep_workdir` is
  an explicit debugging opt-out still bounded by the sweep.

- **ISS-022 — blocked Windows retries no longer execute; executions
  classify UNKNOWN.** A retry blocked by the prep-step guard
  (`TO_RETRY_BLOCKED`, exit 70) previously continued through
  fetch-source and re-ran the test CLI to completion because
  `ShellCommand` defaults `haltOnFailure=False` — the no-relaunch
  policy violation was invisible, the execution even showed
  `completed`. All pre-run gate steps now halt on failure, the
  portal checks for the block marker before accepting results, scans
  the correct Windows step (`prep_1`, buildbot dedups duplicate step
  names), and the execution classifies `UNKNOWN` with the
  retry-blocked message per the W6-kit spec. Verified end-to-end on
  Windows PB (worker killed mid-run): the retry halted after prep,
  no run step, state UNKNOWN. Regression tests in
  `tests/test_retry_prep.py` (14 tests).

- **SSH private keys pasted into forms no longer corrupt (ISS-021).**
  HTML form submission normalizes textarea newlines to CRLF, so a
  private key pasted into the ssh-target form was stored with `\r\n`
  line endings verbatim — the materialized key file then failed to
  parse in both OpenSSH and paramiko ("error in libcrypto") and every
  ssh-target execution failed authentication. `store_secret` now
  normalizes CRLF to LF for `ssh`-kind secrets (key material is
  LF-format by spec); other kinds are stored verbatim. Regression
  test in `test_infra.py` pins both behaviors. Surfaced on the Linux
  acceptance VM when the e2e-ui suite re-seeded the ssh target
  through the UI form — the failure chain (probe verdict → validation
  gate → dispatch refusal) correctly reported it as an ssh-target
  problem rather than fabricating success.

- **KRE credential delivery hardening.** Delivered credentials now
  land inside a prep-created restricted drop dir (`build/.to_cred`:
  0700 on POSIX, SYSTEM+Administrators DACL on Windows) instead of a
  window where the file was briefly world-readable; the POSIX writer
  applies its mode at `open()` time and SSH workdirs are chmod 700
  before staging. `credential_ref` correctly wins over the legacy
  `credential_file` when both are set, matching the documented
  precedence.
- **KRE credential-error acceptance defects.** Three defects found by
  the credential-error acceptance matrix on the remote POSIX PB
  transport: a KRE runtime with neither `credential_ref` nor
  `credential_file` launched KRE with no `-apiKey` and reported
  COMPLETED (now fails `config` before any transport work);
  `kre_cred_exec.sh` rejected the delivered `../.to_cred/cred` path
  form so every credentialed KRE run on a remote POSIX PB worker
  failed (now accepts absolute paths or the per-run `../<name>` form);
  and `kre_cred_exec:` errors were unconditionally classified `config`
  (credential value/content problems stay `config`; file, permission,
  and missing-executable problems now classify `infrastructure`).
- **Interrupted runs can no longer report PASSED from partial
  evidence.** `exit_status` was set on every reconciled run, so
  `_normalize`'s `completed` flag was always true and a killed run
  (exec_timeout, watchdog, worker loss) whose surviving junit was
  all-pass reported outcome PASSED — a false-pass surface for
  API/CI consumers (ISS-014). An interrupted run now asserts only
  observed failures: nonzero exit + all-pass/no-failure evidence →
  `incomplete` with an `execution.interrupted_partial` audit
  record; observed failures still classify `failed`. Clean exits
  are unaffected. Verified live on Windows PB (gtest
  `--gtest_repeat=-1` killed at watchdog) and Linux PB
  (exec_timeout).
- **SSH transport: license rejection no longer masked as `config`.**
  A failed KRE activation still prints KRE's argv-validation complaints
  ("Cannot find project"), which outranked the generic license fallback
  in `classify_error` — genuine license rejection over SSH surfaced as
  `config` ("ssh remote group terminated") instead of `license`.
  Activation-failure markers (incl. "Failed to activate with API key")
  now outrank config markers whenever activation never succeeded;
  successful runs that later hit a real config problem still classify
  `config`. Verified live on the SSH transport with real `katalonc`
  rejecting a synthetic key (`error_kind=license`, ex
  4da4bae36ad04e4c98f84615792a48bd).
- **Playwright native collector: file path for `--list` 1.4x+ schema.**
  `playwright test --list --reporter=json` moved the file path from
  `suite.location.file` to `suite.file` / `spec.file`; collected items
  came back with an empty `path`, producing unusable native inventory
  rows (ISS-015). The collector accepts all three locations; verified
  live against Playwright 1.65.1 on a Linux PB worker.
- **Cypress native collect no longer poisons discovery status.**
  Cypress has no native list command, so its collector is an
  intentional no-op — but `apply_native_inventory` treated the empty
  item list as a failed collection and set
  `fp.discovery_status = "failed"`, blocking every subsequent cypress
  execution through the `_fp_item_gate` (ISS-016). No-op collect runs
  (`"noop": true`) now leave inventory and discovery status untouched;
  the informational warning still surfaces on the run. Verified live.
- **Node native collectors spawn correctly on Windows workers.**
  The staged playwright/jest collectors invoked `npx` literally —
  on Windows that resolves to `npx.cmd`, which Node >=20.12 refuses
  to exec without `shell: true` (ENOENT then EINVAL), and the
  deps step is skipped for collect by design so npx bin resolution
  could fall back to PATH and hit an unrelated `playwright` binary
  (a Python `playwright.exe` presents a different CLI —
  `unknown command 'test'`) (ISS-017). Collectors now run the staged
  `node_modules` CLI deterministically via `node` — vendored POSIX
  `.bin` shims never execute on Windows — and fall back to
  `npx`/`npx.cmd` with `shell: true` on win32 only when no staged
  package exists. Verified live on a Windows PB worker: real
  `playwright test --list` produced test-granularity items.
- **GoogleTest native collection and exact parameterized selection.**
  Collect runs carried no framework settings (`fp.settings()` was
  only folded into `run_config` for item dispatches, never for
  `native_collect`), so `executables` resolved empty and the
  collector exec'd the `.` test-root as a binary — zero items,
  `discovery_status=failed` (ISS-018). The collect run now snapshots
  project settings like item dispatches do; the staged collector
  glob-expands `executables` patterns (`build/*`) against the
  checkout instead of exec'ing them literally. Parameterized
  instances collected `AddsUp/0  # GetParam() = 1` verbatim — the
  annotation is not filterable and never matched junit identity;
  node_ids are now the canonical name. Selecting a collected
  `<exe>||Suite.Test` item now sets `spec` + exact `--gtest_filter`
  (previously it ran the whole binary). Verified live on a Windows
  PB worker: collect surfaces `Arith/ParamAdd.AddsUp/0,1,2`,
  param-exact dispatch produced an isolated PASSED/FAILED result,
  full-binary run produced all three.
- **Busy runtimes no longer fail auto-picked executions.**
  `pick_runtime` excluded any runtime at its concurrency cap, so a
  queued execution on a single-capacity runtime failed "no enabled
  compatible runtime" instead of waiting for the slot. Auto-pick now
  prefers runtimes with free capacity but falls back to a busy one —
  the capacity claim holds the execution QUEUED.
- **Test harness credential-wrapper argv.** `bb_local_stub.py`
  dropped `spec.executable`/`spec.args` when rendering the
  credential wrapper — the stub ran `sh wrapper cred sh` instead of
  the real exe (latent; only surfaced once pipeline fixtures carried
  real credentials). Now mirrors the master.cfg argv construction.
- **Project-scope authorization on runtime picks.** An explicit
  `runtime_id` in a run request now enforces the runtime's
  `allowed_projects` (and the bound runner's) — the check previously
  applied only to auto-picked runtimes. KRE runtimes can also be
  associated to projects through the same route as other kinds.
- **Buildbot web UI theming.** The bundled Buildbot UI now uses the
  product palette via `www.theme` (`bb-sidebar-*` variables mapped to
  the app's `--sidebar-bg`/`--sidebar-fg`/accent values) instead of
  Buildbot's stock blue theme.
- **Project dashboard chart blowout.** The daily pass/fail bars on
  a project's Dashboard tab were sized `2 + count × 14` px with no
  normalization — a busy day produced ~1300px columns inside the
  90px chart. Bar segments now scale to the peak day's total and
  the chart box clips overflow.
- **Guided-wizard framework picker alignment.** Step 1 radios
  inherited the global `.field input { width: 100% }` rule,
  leaving each radio detached full-width above its label. The
  picker is now a grid of clickable tiles (radio + name +
  description per card) with an accent highlight on the selection.
- **Real-framework matrix defects** (found during Linux worker +
  SSH-only acceptance against real toolchains):
  - Discovery glob engine could not evaluate minimatch extglobs
    (`@(...)` `?(...)` `+(...)` `*(...)` `!(...)`) — playwright/jest
    `testMatch` defaults never matched spec files.
  - postman/bruno probe scripts emitted `newman=`/`bru=` markers the
    readiness summarizer never consumed — probe verdicts could not
    reach `ready` and dispatch stayed gated.
  - `Reports/`/`Reports/junit` not pre-created in the exec workdir —
    jest `--outputFile`, newman junit export and bru
    `--reporter-junit` failed ENOENT (POSIX exec wrapper, Windows
    prep, SSH run.sh all covered).
  - jest file-granularity items were not mapped to `spec` — a
    suite-file selection ran the whole jest suite.
  - `kre.classify_error` matched the bare word "license" — KRE logs a
    benign "Failed to activate with TestCloud license" fallback in
    every run, so unrelated failures misclassified as license.
  - jest's `Reports/jest.json` contract was collected but never
    parsed into TestResult rows — failing runs verdicted "no result
    data" and clean passes surfaced `incomplete`. `parse_jest` now
    feeds the canonical ingest (framework-gated, sha-deduped).
  - gtest driver passed `--gtest_fail_if_no_test_selected`
    unconditionally; gtest versions that don't know the flag (e.g.
    libgtest 1.14) print help and exit 0 having run nothing — a
    silent vacuous pass. The driver now probes `--gtest_help` per
    binary and fails when no result XML was produced.
- **Windows worker defects** (found during Windows 11 PB-worker
  acceptance against real toolchains):
  - Probe spec never set `posix` — Windows workers were sent POSIX
    `sh` probe scripts.
  - `probe.cmd` scripts (pytest/robot/node) used cmd constructs that
    abort or double-fire: `call :label` inside `if`/`for` parens,
    bare `npx`/`npm` (.cmd shims transfer control permanently),
    `A && (B) || (C)` emitting both branches, unescaped parens in
    marker text. Rewritten errorlevel-style with `.cmd` helper files.
  - `_cleanup_win_argv` exited 1 — suppressed `Remove-Item` errors
    still propagated through `$?` to `powershell -Command`.
  - `ELECTRON_RUN_AS_NODE=""` in the exec env map broke Cypress on
    Windows — an empty-valued variable is still present in the
    environment block and Electron honours it (`MODULE_NOT_FOUND`,
    empty requireStack). The key is omitted on Windows workers.
  - postman/bruno/gtest had `unsupported-on-windows` probe
    short-circuits despite Windows exec paths — replaced with real
    `probe.cmd` implementations.
  - Robot probe treated `python -m robot --version`'s exit 251
    (informational) as missing — now output-based like POSIX.
- **S3 artifact retrieval** after staging removal — objects now stream
  via `open()` to a bounded staging file with sha256 verification and
  deterministic cleanup (concurrency cap, size ceiling, ENOSPC
  handling, abandoned-temp sweep on startup).
- **Mounted-share blocking** — share I/O runs on a bounded executor
  (2 workers, 20 s cap): an NFS `hard`-mount outage returns a prompt
  `StoreError` instead of parking request threads; recovery is clean.
- **Buildbot KRE failure classification** — license/config/
  infrastructure kinds are now derived from the run log instead of
  the generic "no result data" verdict.
- **KRE on remote workers** (found during the remote-worker
  acceptance matrix — the exec argv previously embedded the
  controller-host path of `kre_cred_exec.py`, unreachable from any
  remote worker, and the script itself was POSIX-only):
  - The credential resolver is now staged **per execution** — inside
    the source archive as `src/.to_kre_cred_exec.py` on PB workers
    (run under the worker interpreter: `python` on Windows,
    `python3` on POSIX), SFTP'd into the remote workdir on SSH
    targets. `credential_wrapper` in the exec spec is the staged
    name; `helper_sha256` records the staged content for evidence.
  - `kre_cred_exec.py` is portable: Windows runs under a
    kill-on-close job object; POSIX launches the engine in its own
    process group and kills the pgid so `katalonc`'s java child
    cannot outlive the wrapper while holding a license.
  - Readiness probes validate the real remote path: KRE executable
    version, worker interpreter, and staged-helper executability
    (`helper_exec=ok`), not just executable presence.
  - Classification distinguishes the layers: helper failures
    (`kre_cred_exec:` → `config`, never a license verdict), genuine
    KRE activation rejections (`license`), post-activation KRE
    config complaints (`config` — outranking generic license words,
    which fixes a truncated-tail misclassification), step kill
    markers (`infrastructure`).
  - Agentless-SSH: terminal failure confirms remote process-group
    death (the detached run otherwise holds the license after a
    timeout); SSH failure classification reads the SFTP'd `run.out`
    artifact (SSH builds have no worker step stdout); a refused
    buildrequest cancel is surfaced and re-issued every tick until
    the buildrequest completes.
- **Offline packaged install** — the vendored wheel set now includes
  the pinned boto3 dependencies (boto3/botocore/jmespath/
  python-dateutil/s3transfer) so S3 support resolves without network.
- **Managed KRE credential delivery + target-native launchers**
  (replaces the interim `.py` helper and the operator-placed key
  file on remote targets):
  - `credential_ref` is now the supported path on every topology:
    an authorized user stores the KRE API key as a `runtime` secret
    (System → Secrets) and selects the reference on the runtime.
    Per execution, the portal stages a 0600 file and delivers it —
    Buildbot `FileDownload` (`.to_kre_cred` at the build root) on PB
    workers, SFTP `run.cred` into the run workdir on SSH targets.
    No operator-placed file, no manual copying, nothing inside the
    source archive or artifacts; every kill/cleanup path removes it.
  - The credential resolver is now `kre_cred_exec.sh` (POSIX,
    plain `sh` — no `python3` requirement) and
    `kre_cred_exec.ps1` (Windows `powershell -File`, kill-on-close
    Job Object — no `python` requirement). Both are staged per
    execution with a `helper_sha256` provenance record; the helper
    scrubs `-apiKey=` from KRE's own echoed argv before step
    capture, and the key never appears in helper argv.
  - POSIX kill semantics fixed: KRE runs in the launcher's process
    group so Buildbot's step `killpg` and the SSH group kill both
    reach it (a `setsid`'ed engine escaped both and could orphan a
    licensed run); a pid-directed signal now kills the whole child
    tree so `katalonc`'s java grandchild cannot survive holding the
    license.
  - Credential failure kinds are distinct: unknown reference and
    wrong-kind secret → `config`; undecryptable material →
    `infrastructure`; only a genuine KRE rejection → `license`.
  - The legacy `credential_file` (operator-placed 0600 file on the
    target) remains supported for compatibility — it is no longer
    required or default.
  - UI: the manual runtime form gained per-field platform examples
    and a credential-reference selector; connection-requirements
    help no longer overflows. Infrastructure buttons are now "Add
    Runtime (Guided)" (the framework wizard — KRE included) and
    "Add Runtime (Manual)". The guided wizard offers a Katalon
    profile: executable path plus a `secret`-kind field rendered
    as a select of `runtime`-kind secrets, mapping onto the KRE
    runtime columns (`executable_path`, `credential_ref`,
    `credential_file`, `concurrency`).
- **Quality-gate pass** (dead-code, duplication, security,
  memory-leak, and SonarLint sweeps):
  - "Run now" on a plan-type schedule always raised "scheduled
    plan no longer exists" — `plan` was hardcoded `None` (ISS-019);
    it now loads via `db.session.get` like the cron path
    (`dispatch.fire_due_schedules`), with a regression test
    (`test_run_now_plan_target_dispatches`).
  - Concurrency validation in the KRE runtime wizard used `assert`
    inside `try`/`except` — silently skipped under `python -O`;
    replaced with an explicit `ValueError` check; `0`/negative
    submissions covered by test.
  - Removed dead code surfaced by vulture + SonarLint:
    unreferenced `after_this_request` import,
    `behavefw.collect_args`, `gtestfw.list_args`,
    `gherkin.scenario_node_id`, and unused locals
    (`npx_forced`, `known`, `binding` + tuple-unpack renames).
  - Bandit audit: 1 High flagged on `updater.py` tarfile is a
    false positive (`tarfile.data_filter` is applied); all 16
    Mediums audited clean (argv-list subprocesses, shlex-quoted
    paramiko, no DTD XML path, intentional dual-stack binds).
  - Duplication (jscpd): 0.39% — three clones, all per-adapter
    probe-script boilerplate kept deliberately isolated.
  - Memory: 300-cycle execution + junit-ingest loop showed flat
    RSS (~93→96 MB plateau), stable object counts and constant
    fd count — no leaks.

Engine acceptance (all verified live — dev stack + installed
package): Playwright 1.65.1 and Cypress 16.3.0/Electron 43 real
runs on Linux PB, Windows PB and the final installed payload —
collect, pass/fail, exec-timeout kill, cancel, junit + native
artifacts on every topology. GoogleTest verified end-to-end —
native collection, parameterized-instance identity and exact
`--gtest_filter` selection, spaces/Unicode paths, timeout/kill,
cancel, junit retrieval, worker-service termination + recovery —
on Windows PB and on the installed package (worker-compiled
MinGW/g++ binary). ISS-015/016/017/018 were found and fixed during
this acceptance; no engine-coverage residuals remain.

### Dependencies

- Added runtime deps (pinned): `boto3==1.44.10`, `botocore`,
  `jmespath`, `python-dateutil`, `s3transfer`, `six` — vendored in
  `3rdparty/python-wheels/` with license texts + notices.

### Known limitations (2.7.0)

- **Windows worker installer is unsigned** (owner decision — no signing
  step, no certificate, output name unchanged). Windows SmartScreen
  will show a warning on first run ("Windows protected your PC").
  To install anyway: click **More info** then **Run anyway** — the
  publisher shows as "Unknown" because the binary is unsigned.
  Before running, verify the download with `Get-FileHash` in
  PowerShell against the SHA-256 published for the exact worker
  installer artifact. **Code signing is a future item, owner-blocked,
  with no work planned for 2.7.0.**
- **Timeout classification** (owner decision): timeout-killed
  executions classify failure-kind `execution` with outcome
  INCOMPLETE — never PASSED. A distinct `timeout` classification is
  a 2.8 candidate, not 2.7.0 scope.
- **Secret-scope enforcement for Git-kind secrets is a documented
  limitation for 2.7.0** (owner decision — enforcement moves to 2.8):
  grants are enforced for KRE credential delivery only; Git-binding,
  SSH and Buildbot secret consumers stay outside the grant model.
  Reason: enforcement for Git bindings needs a migration that derives
  grants for existing bindings, or every Git sync breaks at upgrade.
  The exposed-secret pre-flight guard stays in force for ALL kinds —
  a secret flagged exposed is refused at dispatch regardless of type.

- S3 adapter verified against SeaweedFS (S3 stand-in, not GCS or
  AWS-provider acceptance); Azure verified against Azurite 3.34.0
  emulator over loopback+SSH tunnel, not live Azure. Insecure
  endpoints are a test-only flag.
- One production-issuer-key test remains blocked
  (`test_production_key_auto_loaded` — declared skip; documented
  boundary in `docs/licensing.md`). `test_payload_fields_signed`
  now runs against an isolated test issuer in the suite — no
  production-key dependence, and the test-only trust path cannot
  enter production configuration.
- Licensed two-session KRE overlap is unverified: scheduling,
  isolation, cancellation and recovery were proven with synthetic
  launchers on both topologies, but real concurrent KRE runs wait on
  the rotated API key and confirmed license entitlement — synthetic
  overlap must not be read as licensed KRE concurrency.
- Packaged-acceptance topology collapsed server+worker into one
  disposable VM — not independent-host partition evidence.
- Secret authorization is implemented and verified at the
  application level (default-deny grants: project/runner/runtime
  dimensions, claim-time revocation, denial before decryption or
  delivery, pending-association recording, audited admin edits —
  `tests/test_secret_scope_acceptance.py`, upgrade migration
  `n2b3c4d5e6f7` backfills grants from existing associations and
  flags `migration_pending` for admin review). Two owner-accepted
  residuals: the `-apiKey=` argv exposure boundary (same-account
  visibility, documented disposable-target exception) and live
  Katalon key rotation pending on the owner's replacement key.


## [2.6.0] — 2026-11-24

Feature release — Playwright Test, headless Cypress E2E, Robot
Framework and pytest as first-class runners on the existing
Buildbot/SSH execution paths.
Schema changes: `runtime_connections.runtime_kind`
(`kre`|`playwright`|`cypress`|`robot`|`pytest`, default `kre` —
existing connections upgrade unchanged) and `users.timezone` (IANA
name, default `UTC` — existing users keep identical display).

### Added

- **Settings backup & restore** (System → Backup & restore):
  Administrator-only, re-authenticated, fully audited encrypted
  `.tobackup` archives (AES-256-GCM + scrypt passphrase KDF; the
  secret-store key travels inside the encrypted payload). Settings-only
  scope — execution history/evidence stay with the instance. Staged
  restore (upload → validate → preview → confirm → apply → verify) with
  fresh-install one-time local setup token, replace mode with automatic
  pre-restore safety backup, atomic rollback, maintenance-mode gating,
  session/API-token revocation, and needs-verification marking for
  environment-dependent targets. See `docs/backup-restore.md`.

- **Robot Framework runner.** Register a runtime with kind `robot`
  and configure the target's Python interpreter explicitly
  (`executable_path` — venv `bin/python`/`Scripts\python.exe`
  works; pure argv, no shell/PATH/activation dependency). Runs
  invoke `python -m robot` with isolated `Reports/` output —
  `--xunit junit.xml` feeds the shared JUnit normalizer while
  native `output.xml`, `log.html`, `report.html`, console logs and
  project evidence upload as artifacts on pass *and* fail.
  Project-relative suite file/directory, `--test`/`--suite` and
  `--include`/`--exclude` tag selection are supported from the run
  form; Robot's exit codes (1–249 failed-test count, 250–252
  usage/data/config, 253 interrupted, 255 internal) classify
  explicitly so invalid invocations never read as test results.
  No browser selector applies — browsers belong to the Robot
  project's libraries. Suite-level parallelism uses
  Pabot (`--processes=N`) when the optional dependency probed
  `opt_pabot=ok` on the target — without it parallel dispatch is
  refused, never silently sequential. Out of scope for 2.6.0:
  custom listeners, keyword-level portal browsing.

- **pytest runner.** Register a runtime with kind `pytest` and
  configure the target's Python interpreter explicitly — the same
  `executable_path` contract as `robot` (venv `bin/python`/
  `Scripts\python.exe`, pure argv, no shell/PATH dependency). Runs
  invoke `python -m pytest --junitxml Reports/junit.xml -q` inside
  the staged project; the JUnit report feeds the shared normalizer
  and console logs plus project evidence upload as artifacts on
  pass *and* fail. The run form's pytest options map to `-k`
  (keyword expression) and `-m` (marker expression); parallel mode
  adds `-n=N` via `pytest-xdist` when the optional dependency probed
  ok on the target.

- **Node.js browser runners.** Register a runtime with kind
  `playwright` or `cypress` on any Buildbot worker (Windows/Linux)
  or agentless Linux SSH target. Runs stage the project under
  `build/src` and invoke `npx playwright test --reporter=junit` /
  `npx cypress run` (reporter `junit`, `toConsoleStandard:true`,
  per-spec `junit-[hash].xml` names so later specs cannot overwrite
  earlier reports). JUnit, logs, traces, screenshots and videos land
  in the standard Reports/ upload → existing `parse_junit`
  normalization and artifact retention — same run IDs, same
  pipeline.
- **Check runner readiness** action on the Infrastructure page —
  runs a probe build on the *same target, account and transport*
  the real run uses (remote worker via its own builder; agentless
  SSH via the dispatcher over SSH/SFTP). Reports connectivity,
  Node.js/framework/browser versions, and browser reachability of a
  configured application URL. Installs nothing, runs no tests,
  echoes no secrets; results persist on the runtime record.
- **Browser selection** for node runtimes — validated against the
  framework's supported set (`chromium`/`firefox`/`webkit`;
  `chrome`/`firefox`/`edge`/`electron`/`chromium`), invalid values
  rejected, never silently substituted.
- **SSH run spec** gains `exec_subdir` and `env` — the generated
  remote `run.sh` cd's to the staged project root and exports
  framework env (e.g. `PLAYWRIGHT_JUNIT_OUTPUT_FILE`) before exec.
- **UI guidance**: runtime-kind selector, per-target connection-
  requirements table, and prerequisites text on the run forms and
  Infrastructure page.

- **Concurrency & queueing.** True concurrent independent runs with
  framework-specific parallelism, durable parent/child aggregation,
  resource-aware admission (job slots + process budgets via CAS
  reservations), explicit concurrency controls and capacity
  enforcement, fair queueing with actionable wait reasons, queue
  deadlines, UNKNOWN-capacity holds, and schedule overlap /
  missed-fire (`allow`|`skip`, `late`|`skip`) policies.
- **CI API & webhooks** — token-authenticated REST endpoints to
  trigger, poll, cancel, and retry runs, plus outbound webhook
  notifications on execution completion. Bearer tokens are stored
  as SHA-256 only (shown once at creation), scope/project-limited,
  revocable; idempotent via `client_ref`.
- **Operational log export** — admin-exportable CSV/JSON of the
  operational log with redaction of secrets in both formats,
  size-bounded background jobs, `.part`-file cleanup across
  restarts, and an export download page.
- **Reconciliation UI** — Admin view of orphaned/ambiguous runs
  (UNKNOWN / cancel-requested / expired-lease executions holding
  reservations) with manual resolve actions, reservation chips,
  state/warning badges, and explicit orphaned-evidence pruning
  under `imported-evidence`, `workspaces` and `remote-runs`.
- **History matrices** — durable per-suite/plan/target result
  matrices for at-a-glance failure-pattern review.
- **Artifact manifests & lifecycle** — per-run manifests with
  retention enforcement.
- **Project membership enforcement** — explicit project
  assignment for non-admin roles across UI, audit, token, and
  dispatch paths; administrators reach all projects via the role.

- **Advanced analytics (Group A)** — new on-demand section under
  each dashboard's existing content, using the vendored Plotly.js
  and the shared semantic palette (counting policy:
  `docs/analytics-counting.md`). Existing charts, metric strips
  and tables are unchanged.
- **Main Dashboard:**
  - *Project outcome comparison* — horizontal stacked bars of
    terminal **logical runs** per project by final resolved
    outcome (counts/% toggle; click-through to filtered
    executions).
  - *First-attempt vs final pass rate* — paired run-level lines
    over the same cohort (hover shows numerator/denominator and
    retry count).
  - *Queue wait & turnaround* — median + p95 per enqueue day for
    dispatchable attempts; turnaround is honestly labelled
    enqueue→finished (no dedicated results-ready timestamp exists
    — the instrumentation gap is documented).
- **Project Dashboard** (follows the page's existing filters):
  - *Test-result history* — case × attempt heatmap; color AND a
    P/F/E/S letter per cell (never color alone), empty cells for
    "case not in run", click-through to the run's evidence.
  - *Suite-duration distribution* — box plots of logical-run
    duration per suite (unit shards count inside their parent).
  - *Environment comparison* — suite × environment heatmap with
    selectable metric (case pass rate / run pass rate / median
    duration), sequential blue scale, "(unset)" column, cell
    drill-through.
- **Infrastructure:** `analytics.py` aggregation
  (membership-scoped, bounded, disclosed truncation),
  `/dashboard/analytics` and `/projects/<id>/analytics` JSON +
  CSV endpoints, manual Refresh (never the 5 s live poll —
  zoom/legend preserved via `uirevision`), collapsible data
  tables under every chart, and Executions-list
  `suite_id`/`environment` filters for drill-through.
- **Advanced analytics (Group B)** — four further charts beneath
  the same dashboards, same logical-run counting policy
  (`docs/analytics-counting.md`):
  - *Execution activity* (Main Dashboard) — day-of-week × hour
    (UTC) heatmap counting each logical run once; submitted vs
    started selector (started = first actual execution start,
    never-started runs excluded); cell drill-through opens the
    exact bounded executions cohort.
  - *First-attempt vs final pass rate* (Project Dashboard) —
    Group A's aggregation reused under the project filters; hover
    shows numerator/denominator/retries/excluded. No drill-through
    (accepted limitation, stated inline).
  - *Suite-duration regression* (Project Dashboard) — median
    logical-run wall-clock duration vs the previous equal-length
    period under the same filters; seconds/% views, sample counts,
    N/A for missing or zero baselines, insufficient-sample (n<3)
    flagging, contributing-execution links for both periods.
  - *Evidence freshness* (Project Dashboard) — suite ×
    environment age since the latest usable result (a complete
    failing result is still evidence); fresh/stale/never states on
    a documented 7-day threshold, all-history lookup disclosed
    with a beyond-window marker, "never" only where suite and
    environment are both known to exist, exact execution link.
- **Project page tabs** — Access and the analytics dashboard are
  now in-place tabs: Access renders inside the project page
  (admin-only, unchanged `@role_required` enforcement; the
  standalone `/projects/<id>/access` URL still works), and the
  analytics dashboard opens as the Analytics tab (lazy — the
  aggregation only runs when the tab is requested; the standalone
  `/projects/<id>/dashboard` URL still works and now uses the
  wide layout).
- **Per-user display time zones** — each user picks an IANA time
  zone (e.g. `Europe/Budapest`) via a grouped `<select>` of ~140
  curated major-city zones organized by region (UTC / Europe /
  Africa / Americas / Asia / Atlantic / Oceania & Pacific, with a
  current-offset label that notes it varies with the date) — the
  same style as OS pickers — on Create User, inline on the Users
  list (click Edit on a row's zone to swap text for the dropdown +
  Save), and the **My Account** self-service page; any valid IANA
  identifier beyond the curated list is still accepted
  server-side, and a saved off-list zone is kept selectable under
  a "Saved" group. Existing users migrate to UTC unchanged; a
  browser-detected zone is only a suggestion, never an override.
  Stored instants stay UTC —
  dashboards, execution lists/details, attempt history, audit
  trail, operational logs, schedule/upcoming displays, releases,
  admin pages, log-export jobs and app-generated report summaries
  render in the viewer's zone with a numeric offset (repeated
  DST local times stay distinguishable; machine-facing output
  never gets a `Z`). Analytics — including Group A/B charts —
  bucket by the viewer's local calendar day, weekday and hour,
  and date filters convert local-midnight boundaries to UTC;
  CSV exports keep named UTC columns and add localized columns
  with the zone identified. Schedules still fire at their stored
  UTC instant — the form states the execution zone vs the
  display zone. Settings backup round-trips the preference;
  older backups default to UTC and invalid identifiers warn and
  fall back safely. `tzdata` is pinned so packaged Windows and
  Linux installs carry the IANA database for `zoneinfo`.

### Changed

- **System pages modernized** to a shared design language — wide
  layout, cards, accent headings and table headers, status/kind
  badges, consistent primary/secondary/danger buttons, collapsible
  add/create sections, responsive grids, accessible controls:
  Settings hub (incl. the Advanced/diagnostics card), Reporting,
  Network & certificates (toggle switch, selectable detected-
  address rows, port grid), Credentials, Health & services,
  Changelog, and Licence. Infrastructure, Reconciliation and
  Backup & restore pages share the same wide layout and styling.
- **Settings hub icons** — each Settings card now carries an
  inline SVG icon (shield, server, key, report, users, heartbeat,
  wrench), left-aligned and vertically centered beside the text.
- **Execution detail page modernized** — every section (Details,
  unit runs, Results, Report, reporting-labs, Logs, Evidence,
  Snapshot, Report publication) is now a card; state, outcome,
  error, report-status and artifact-kind values render as badges;
  action buttons use the shared primary/secondary/danger styles;
  the dispatch snapshot collapsed behind a details disclosure.
  Also fixes a markup bug where the Report publication card was
  duplicated inside the document `<title>`.
- **Secondary action buttons** now use the IT-Space brand yellow
  (`#f1cf6e`, navy text) so they are clearly visible on white
  cards — applied globally (execution detail, Users, Reconciliation,
  and all other secondary actions).
- **Users page reworked** — wide layout with a carded table
  (accent-tinted header, role/status/membership badges,
  right-aligned actions); **Create user** collapses behind a
  button with project assignment at creation time; **Reset
  password** opens a full-width expandable panel under the row
  instead of a popover; red **Delete** action with self-delete and
  last-admin guards (`user.deleted` audited).
- **Operational Logs** — Live Tail moved out of the filter-button
  row into a dedicated toolbar (pill switch + status left, row
  count right) so polling no longer shifts Apply/Reset/export
  buttons. Operational Logs, Audit Trail, Log Export and Changelog
  are all wide-layout.
- **Changelog rendering fixed** — the markdown renderer now joins
  paragraphs and list continuations correctly (previously every
  soft-wrapped line became its own paragraph and `&amp;` entities
  double-escaped), renders one level of nested sub-lists (indented
  bullets used to flatten into the top level), and honours
  `*emphasis*`.
- **IT-Space branding** — full-page tiled logo mosaic on the login
  page (seamless mirrored tiles, dark-mode aware); Changelog,
  Licence and Backup & restore headings render over the page-wide
  IT-SPACE logo hero; Licence gained a branded vendor-credit
  footer (IT-Space Ltd, info@it-space.info, it-space.info).
- **Licence page in the sidebar** — Admin → Licence (directly
  under Changelog) with the modern add-licence card; previously
  reachable only by URL.
- **`reportinglabs_enabled` now defaults to on** — HTML reports
  are generated unless explicitly disabled on the Reporting page
  (now a modern toggle switch).
- **Menu order**: …Audit → Operational Logs → Backup & restore →
  Third-party notices & licences → Changelog → Licence.

### Fixed

- **Executions list Worker filter never populated** — the
  template iterated `workers` while the route passed `runners`,
  so the dropdown was always empty.
- **Project Access tab out of design** — the link rendered as a
  plain hyperlink next to the styled tab labels and navigated
  away; it is now a real in-place tab like the others
  (see "Project page tabs" above).
- **Reconciliation page crash on SQLite** — stored datetimes read
  back timezone-naive while the page compared them against an
  aware `utcnow()`, so any real UNKNOWN / expired-lease row raised
  `TypeError`. The route now normalizes stored values to UTC and
  binds a naive UTC `now` matching the stored format.
- **Dashboard "Open" project link out of design** — the five-second
  live poll rebuilt project rows with a bare hyperlink, undoing the
  styled button the template rendered. The poll now emits the same
  `secondary sm` button.
- **Release timeline names truncated** — names were ellipsized at a
  fixed 10 rem; they now wrap so the full name (e.g.
  "R2026.11 — Documentation Demo") is readable.
- **Dashboard projects table** — the actions column had an empty
  header (now labelled Actions), action cells used a bare
  `display:flex` td that drew a phantom line across the row (now a
  `cell-actions` div like the other tables), and rows vertically
  center like the rest of the app's tables.
- **Timestamps readable** — dashboard and analytics pages no
  longer show raw ISO `T`/`Z` markers; times render as
  `YYYY-MM-DD HH:MM:SS` with an explicit UTC label where needed.
- **Unclosed "Recent executions" section** on the project
  analytics page — the section element was never closed (masked
  by the outer card wrapper); closing it also fixed dashboard
  content leaking onto sibling tabs once embedded as a tab.
- **Content-Security-Policy blocked all inline JavaScript** —
  `script-src 'self'` (no `unsafe-inline`) made every inline
  `<script>` block and `on*=` handler dead: the Agentless-SSH field
  reveal on the Add-target form (SSH targets could not be
  configured through the UI), the select-all/clear buttons on the
  project-access and user-access pickers, the project-row filter,
  the timezone "Use detected" suggestion, the "View all releases"
  link, and all nine `confirm()` gates on destructive forms
  (delete user/credential/target/execution, restore, restart,
  bulk cancel, prune, run-now) silently never fired. All inline
  code is externalized into `static/js/ui-inline.js` (delegated
  `data-confirm` submit/click handling, `data-check-group`
  select-all, the SSH-fields toggle, timezone detection); a
  regression test now fails if any template reintroduces inline
  scripts or handlers.
- **Retry-blocked runs misclassified as UNKNOWN-able echo** —
  `_retry_blocked_line` matched the literal `TO_RETRY_BLOCKED`
  marker *inside* the prep step's script command echo (the script
  text contains `echo "TO_RETRY_BLOCKED …"` lines), so any
  remote-run failure that produced no JUnit landed UNKNOWN instead
  of FAILED. The marker must now start an output line after the
  Buildbot channel prefix is stripped — the echoed script source
  can never match; a regression test covers the echo case.
- **Executions list row clicks blocked by a delegated confirm** —
  the bulk-cancel form's `data-confirm` wraps the executions table;
  the delegated click handler intercepted link clicks inside it,
  fired a confirm, and blocked row navigation. Click-confirms now
  apply only to `data-confirm` on buttons/links — form containers
  use submit-time confirmation.

### Notes

- Node.js, the project's Playwright/Cypress dependencies, and the
  browsers are **pre-provisioned on the target** — nothing is
  bundled into the controller packages or the worker installer.
- Unsupported browsers are rejected up front; a missing JUnit report
  can never surface as a green run with zero tests (existing
  `REPORTS-MISSING` sentinel unchanged).
- In scope for 2.6.0: Playwright Test (Node.js), headless Cypress
  E2E and standard Robot Framework only — Playwright-Python,
  Cypress component testing, remote-browser grids, Cypress Cloud
  and Robot custom listeners are out of scope (Robot suite-level
  parallelism via Pabot IS in scope, gated on the optional
  dependency probing `opt_pabot=ok` on the target).

## [2.5.1] — 2026-11-19

Patch release — install fixes only; no schema or API changes.
Upgrades preserve all state (payload replaced, data/env/credentials
untouched, same reruns-are-safe contract).

### Fixed

- **Windows worker installer** failed on hosts without an existing
  pip: `get-pip.py --no-index --find-links wheels` reported *"No
  matching distribution found for pip"*. A pinned `pip` wheel is now
  bundled into the worker payload's `wheels/` — same fix applied to
  the Linux worker bundle's `bb-wheels/` for parity.
- **Windows controller installer** now offers a default-checked
  *"Open TestOrchestrator in your browser"* option on the finish
  page, opening `https://<addr>:<port>/` in the default browser
  (skipped automatically for silent `/S` installs).
- **Windows worker did not start after install**: the Scheduled
  Task command line was mangled twice — wrong argument order
  (`--nodaemon start`) and embedded `/TR` quotes broken by the
  NSIS→`cmd /c`→`schtasks` chain. Task registration now happens
  inside `setup-worker.py` via `subprocess` argument lists (no
  shell quoting) as `buildbot-worker.exe start --nodaemon`, and the
  task is started immediately after registration.
- **Windows worker tray icon**: a Startup-folder shortcut launches
  `worker-tray.py` (pystray + Pillow bundled offline) at user logon —
  notification-area icon showing worker state with right-click
  **Start / Stop / Quit** (controls the Scheduled Task via schtasks;
  Quit only closes the icon, never the worker). The menu also has
  **Configure…** — re-prompts endpoint/workername/password (blank
  keeps current), recreates `buildbot.tac`, restarts the task; a
  Start Menu shortcut + `start-tray.cmd` relaunch the icon after
  Quit. Uninstall kills only
  the tray process (targeted `stop-tray.cmd` — never a blanket
  `taskkill` on `pythonw.exe`). The icon now shows a small status
  dot at the bottom-right corner — green when the worker's
  Scheduled Task is running (process alive), red when it is not,
  and red with a "status check failed" note when the status query
  itself fails. Tooltip and the top menu line state "Running" /
  "Not running" as text (colour is never the only cue); the
  indicator refreshes every two seconds while the tray is open.
- **Windows controller firewall**: SYSTEM Scheduled Tasks never
  trigger the interactive "allow access" prompt, so inbound
  connections were silently dropped — remote workers could never
  reach PB `:9989` and stayed at `Awaiting registration`. The
  installer now adds inbound rules for the portal ports and
  `:9989`, removed on uninstall.
- **Controller desktop shortcut** added on install — opens the
  portal login page (`https://<addr>:<port>/`) in the default
  browser; removed on uninstall.
- **Infrastructure UI**: worker-row actions no longer overflow the
  table — secondary actions (Issue password, Drain/Resume,
  Enable/Disable, Remove) moved under a compact **Manage ▾** menu;
  the Workers card now documents the Buildbot PB endpoint
  (`<host>:9989`, not the https URL) beside the download table.

### Documentation

- All screenshots recaptured from the released codebase; step-by-step
  install walkthrough added to the Admin Manual (§4.2, one
  screenshot per step); architecture/dataflow diagrams re-rendered;
  Administrator and User Manuals also ship as PDF release assets.
- New Admin Manual **§6.9 KRE licensing** — who does what
  (Katalon licenses/activates KRE; TestOrchestrator only stores the
  API key as an encrypted credential reference, passes it as
  `-apiKey=` with log/artifact redaction, and caps concurrent KRE
  sessions per runner at `min(max_slots, license_slots)`), offline
  licences, the admin checklist, and an activation-failure
  troubleshooting order linked from §10.

## [2.5.0] — 2026-11-19

Initial public release.

### Portal and frontend

- Flask/Jinja2 portal served over HTTPS by **Cheroot, in-process** —
  no separate web-tier binary or unit. Waitress remains internal
  loopback only.
- **Admin → Network & certificates** manages TLS material, HTTPS
  listener, and the optional HTTP→HTTPS redirect listener.
  Certificate changes apply live; listener changes are staged
  through a last-good snapshot with automatic rollback.
- Session security: Argon2 password hashing, CSRF protection,
  `Secure`/`HttpOnly` cookies, forced bootstrap password change,
  role-based access (admin/operator/viewer).

### Orchestration — Buildbot 4.3.0

- **Buildbot master** on loopback REST (`:8010`) + PB (`:9989`),
  provisioned and managed by the installer and the portal —
  credentials are generated, stored encrypted, and preserved across
  reruns.
- Controller-side workers: `to-local` (local execution) and
  `to-ssh-dispatcher` (agentless SSH).
- Three execution modes, all managed from **Admin → Workers &
  runtimes**:
  1. **Local worker** — runs on the controller host.
  2. **Remote Buildbot worker** — bundled offline installer
     (Windows `.exe` / Linux script), outbound PB with per-worker
     credentials issued and rotatable through the Admin UI.
  3. **Agentless SSH** — `sshd` + the test runtime on the host;
     controller-side dispatcher launches and monitors over SSH/SFTP
     with Admin-UI host-key approval. No agent install.
- Dispatch integrity: assignment commits before the buildrequest
  exists, explicit runner/runtime picks are honored or visibly
  rejected, cancel propagates to remote process groups with
  confirmed or honestly-flagged termination, and recovery after
  disconnect resumes in-flight work without duplicates.
- Execution history is durable and never deleted by upgrades;
  cancellation intent is preserved across reconciliation.

### Evidence and reporting

- Per-execution evidence collection (logs, JUnit, artifacts) with
  configurable retention and `toctl evidence-prune`.
- Vendored **reportingLabs** report generation served with
  generation-scoped CSP sandboxing; idempotent regeneration.
- Optional git-based evidence export.
- Audit trail for administrative actions, independent of
  operational logs.

### Application licence

- The application licence is **informational only** — it never
  gates any feature. Without a valid licence the login page shows
  an informational notice and nothing else changes.

### Packaging

- Linux x86_64: tarball + self-extracting `.run`, `install.sh`
  (`toctl install`) with offline payload, install-time migrations,
  systemd unit staging, idempotent reruns that preserve data,
  credentials, and secrets.
- Windows amd64 controller: unsigned `.exe`
  (`build-scripts/build_windows.py` →
  `packaging/windows/app-installer.nsi`) — embedded Python,
  `buildbot-py` runtime (master + `to-local` + `to-ssh-dispatcher`),
  five Scheduled Tasks, persistent `%ProgramData%\TestOrchestrator`
  state, per-install CA trusted via `certutil`, data retained on
  uninstall unless `/PURGEDATA=1`.
- Windows amd64 Buildbot worker: unsigned offline `.exe` served
  from the installed portal next to its matching
  corresponding-source archive.
- Linux x86_64 Buildbot worker: `install_linux_worker.sh` + offline
  wheel closure (py3.10–3.12) + `get-pip.py` fallback in one
  downloadable bundle — the worker host needs no network.
- GPL third-party components ship as separate processes with
  licence texts, notices, and a written corresponding-source offer
  fulfilled by IT-Space Kft. (see `3rdparty/CORRESPONDING-SOURCES.txt`
  and `docs/redistribution-review.md`).

### npm ci prepare step (owner-approved semantics)

- `deps_prepare` (npm ci) defaults ON — existing node-framework
  projects keep the visible prepare step; `deps_prepare=false` in the
  run config turns it off explicitly. Lockfile required: dispatch
  refuses early when the bound root lacks `package-lock.json` /
  `npm-shrinkwrap.json`. **Security note: `npm ci` runs dependency
  install scripts on the target** — enabling it is a test-manager-and-
  above decision, audited with the lockfile hash. Timeout and output
  caps apply as for other steps. Never runs during discovery or
  preview (native collection path — pinned by test).
- The Jest probe is prepare-aware: a missing framework with npm
  present is not fatal, since the probe runs before any install.

### Native collection corrections (matrix batch findings)

- Frameworks without a collector (postman, bruno — static discovery is
  authoritative for their JSON/text structure) now get a clear early
  refusal from native collection instead of a pre-artifact failed
  execution that marked the framework project 'failed' and blocked all
  later runs (ISS-016 pattern). Run binding discovery instead.
- deps_prepare now also runs for native collection of node frameworks:
  collection is the approved repo-code execution path (UI ack), and
  jest --listTests genuinely requires project deps. Same lockfile
  requirement, lockfile-hash audit, timeout and output caps. Static
  discovery/preview remains parse-only and never executes anything.

### 2.8.0 backlog

Moved to `docs/Backlog-2.8.0.md` — owner-approved deferrals including
the unified-model items and the external-authentication epic.
