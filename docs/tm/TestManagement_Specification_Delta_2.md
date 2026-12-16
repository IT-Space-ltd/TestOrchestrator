# Specification Delta 2: Version Integrity, Result Logic and Remaining Functions

**Product:** Arktos Cryosphere. This delta applies to the Arktos Drumlin module (test management). Where it touches the link layer, it also touches Arktos Firn (TestOrchestrator).
**Audience:** the developer, who has not seen any other product's source (white-room).
**Priority:** every requirement below is Must. The release is complete only when all are delivered.

## 0. Scope and rules

**In scope:**
- Version integrity rules and plan version adoption.
- One result definition for the whole product.
- Build semantics and the review workflow.
- Keywords per version.
- Test case relations.
- In-app watching of changes.
- Text templates.
- Native issue-tracker adapters.
- Code repository links.
- External requirement sources.
- Baselines.
- Extensions (plugins).
- XML exchange.

**Explicitly out of scope** (do not build, do not leave stubs):
- User groups.
- Email notifications, or any other outbound message.
- Custom roles and a permission editor. The fixed role matrix stays.
- Tracker adapters that read another system's database directly.

**Rules that apply to everything below:**
- **G-01** Reuse existing infrastructure: web stack, users and SSO, audit trail, operational log, secrets store, S3 and local storage destinations, the scheduler, the design system and the Settings module switches. Add no new front-end libraries. The content security policy stays `script-src 'self'`.
- **G-02** Every new function respects module state. With Arktos Drumlin off, nothing from this delta appears anywhere.
- **G-03** Every state-changing action writes an audit trail entry (actor, object, before and after where meaningful).
- **G-04** Every new function is available through the REST API with the same permission checks as the UI, and the OpenAPI document is updated.
- **G-05** Database changes ship as migrations that preserve existing data. An upgraded installation must behave as before until the new rule is deliberately used. Where a rule changes behaviour, the migration notes say so.
- **G-06** New capabilities are added to the fixed permission matrix as in section 14.
- **G-07** User-visible text follows the product naming (Arktos Drumlin, Arktos Firn, Arktos Cryosphere). The role called "Test Manager" keeps its name.

## 1. Version integrity (VER)

- **VER-01** A test case version that has at least one execution result is locked. Locked content: title, summary, preconditions, postconditions, steps, execution type and importance.
- **VER-02** Editing a locked version never changes it. The system creates the next version as a copy, opens it for editing, and tells the user. The new version starts in Draft when the project requires review, otherwise in the project's default state.
- **VER-03** Not locked, and editable on any version: keywords, attachments, custom field values, review comments and workflow status. Each change is audited.
- **VER-04** Version numbers are sequential per case and are never reused. A version with results can never be deleted. The newest version without results may be deleted by a user with spec edit rights only if no plan entry references it.
- **VER-05** Every version carries an author, a timestamp and a change note. The change note is mandatory when VER-02 creates a version.
- **VER-06** Requirements follow VER-01, VER-02, VER-04 and VER-05 with this definition: a requirement version is locked once any test case is linked to that specific version, or once a baseline (section 11) contains it.

### Version comparison

- **VER-10** Any two versions of a test case can be compared from the case history. The comparison shows, per field, added, removed and changed content. It covers title, summary, preconditions, postconditions, execution type, importance, keywords, custom field values and change notes. Text differences are highlighted at word level.
- **VER-11** Steps are compared as a list. Each step is reported as added, removed, changed (action and expected result shown separately) or moved. A step is matched to its counterpart by position and by text similarity.
- **VER-12** The same comparison exists for two versions of a requirement.
- **VER-13** The comparison is read-only and requires only view rights. It is also reachable from a plan entry ("pinned version versus newest version").
- **VER-14** A comparison of two versions with up to 200 steps each opens within 2 seconds.

### Adopting newer versions in a plan

- **VER-20** The newest eligible version of a case is the highest version in a state the project allows for planning: Approved when review is required, otherwise any version that is not Obsolete or Future.
- **VER-21** A plan entry whose pinned version is older than the newest eligible version shows a "newer version available" indicator in the plan, in the execution screen and in the plan list (count per plan).
- **VER-22** A user with plan edit rights can update one entry, a selection, a suite or all outdated entries to the newest eligible version. A preview lists each case, old version, new version and a link to the comparison. Nothing changes until the user confirms.
- **VER-23** Closed builds are frozen. Adoption never alters results or counts of a closed build.
- **VER-24** In an open build, results already recorded against an older version stay as recorded. The case is flagged "result is for an earlier version" and is counted in a separate "needs re-test" figure in readiness reports. It is not silently turned into "not run".
- **VER-25** Adoption is one audited operation per run, listing every entry changed. Assignments on the entry are kept.
- **VER-26** A plan option "adopt newer versions automatically" exists, off by default. When on, new eligible versions are adopted into open plans at approval time, under the same rules (VER-23, VER-24, VER-25).
- **VER-27** If a pinned version later becomes Obsolete, the entry stays, is flagged, and appears in the plan health list.

## 2. One definition of "result" (RES)

- **RES-01** Every execution record gets a strictly increasing sequence number at creation. Ordering of results is by recorded time, then sequence number. Editing or correcting a result keeps its place in the order and increments its correction counter.
- **RES-02** Definitions used everywhere:
  - **Current result in a build** is the newest record for the case, build and platform.
  - **Latest overall result** is the newest record for the case and platform across all builds of the plan.
  - **Earlier-build result** is informational only and is never counted in a selected build's metrics (existing EXE-31 behaviour stays).
- **RES-03** There is one shared definition of these terms. Every screen, report, chart, home widget, export, API response and link-layer figure uses it. Reports label which definition they use.
- **RES-04** Imported or intake results keep their source timestamp. They are ordered by RES-01 and are never placed ahead of results recorded later.
- **RES-05** Deleting a result (Admin only) recalculates all figures. The deletion is audited.
- **RES-06** Acceptance: for a prepared dataset, the counts on the plan page, execution screen, dashboard, every report and the API are identical.

## 3. Builds (BLD)

- **BLD-01** Open and Closed control results: results can be recorded only in an open build. Reopening a closed build needs the Test Manager role or Admin (existing rule stays).
- **BLD-02** Active and Inactive control visibility: an inactive build is hidden from execution pickers and from "latest build" defaults, and keeps all its data. Reports include inactive builds unless filtered out.
- **BLD-03** A build may be inactive and open (paused). Closed builds are never offered for new results regardless of the active flag.
- **BLD-04** "Latest build" means the most recently created active build.
- **BLD-05** Changing either flag is audited. The UI shows both flags separately with a one-line explanation.

## 4. Review workflow (WFL)

- **WFL-01** States: Draft, Ready for review, In review, Rework, Approved, Obsolete, Future. Allowed transitions and actors:

| From | To | Who |
|---|---|---|
| Draft | Ready for review | Designer, Manager, Admin |
| Ready for review | In review | Manager, Admin |
| In review | Approved, Rework | Manager, Admin |
| Rework | Ready for review | Designer, Manager, Admin |
| Approved | Obsolete | Manager, Admin |
| Any state | Obsolete | Manager, Admin |
| Future | Draft | Designer, Manager, Admin |
| Obsolete | Draft (as a new version) | Manager, Admin |

- **WFL-02** A project option "author may not approve own version" exists, off by default.
- **WFL-03** With review required, editing an Approved version always creates a new Draft version (VER-02 applies even without results). With review not required, editing in place is allowed until the version has results.
- **WFL-04** With review required, only Approved versions may be added to plans. Without it, any state except Obsolete and Future may be added.
- **WFL-05** An Obsolete case cannot be added to a plan. Existing entries stay and are flagged (VER-27).
- **WFL-06** Every transition is audited with an optional comment. Review comments stay attached to the version.

## 5. Keywords per version (KWV)

- **KWV-01** Keywords attach to a test case version, not to the case. A new version starts with the keywords of the version it was copied from.
- **KWV-02** Filters, plan building and keyword reports use the keywords of the version in question: the pinned version in a plan, the newest version in the specification.
- **KWV-03** Migration: each existing case-level keyword is copied to every existing version of that case, so no report changes at upgrade.
- **KWV-04** Import, export, the copy wizard, search and the API carry keywords per version.
- **KWV-05** Changing keywords on a locked version is allowed (VER-03) and is audited.

## 6. Test case relations (REL)

- **REL-01** Relation types, each with an inverse label: related to; depends on and required by; blocks and blocked by; duplicate of and has duplicate.
- **REL-02** A relation links two cases of the same project. Self-relations, duplicate relations (same pair and type) and cross-project relations are rejected.
- **REL-03** Depends-on and blocks relations may not form a cycle. The attempt is rejected with the chain shown.
- **REL-04** Relations belong to the case, not to a version. They are listed on the case page in both directions, with identifier, title and workflow status of the other case.
- **REL-05** The execution screen shows each depends-on case and its current result in the same build and platform. The default is a warning only.
- **REL-06** A project option "enforce dependencies" blocks recording a result when a depends-on case is not Passed in the same build and platform. The user sees why. An Admin or Test Manager may override with a mandatory comment, which is audited.
- **REL-07** When adding a case to a plan, the user is offered the cases it depends on (one confirmation, individually deselectable).
- **REL-08** Obsolete cases stay visible in relations, marked as obsolete.
- **REL-09** The copy wizard copies a relation only when both cases are in the copy set. Otherwise it is omitted and listed in the copy report. Import, export, the API and search (filter "has relation of type") support relations.
- **REL-10** Deleting a case removes its relations, audited. Relation changes need spec edit rights.

## 7. Watching changes (MON)

- **MON-01** A user with view rights can watch a requirement, a requirement specification or a test case. This is in-app only. No message leaves the system.
- **MON-02** Watched changes create feed entries: new version, status change, link or unlink to a test case or requirement, coverage change, new review comment, relation change (cases), and removal.
- **MON-03** A "Watched changes" page lists entries newest first with filters (object, type, unread). The nav and home widget show an unread count. Entries can be marked read individually or all at once.
- **MON-04** Optional automatic watching, per user preference and off by default: objects the user creates or owns.
- **MON-05** The feed only shows entries for objects the user can currently view. Entries older than a configurable retention (default 90 days) are removed. Each user may watch at most 1,000 objects.
- **MON-06** Watching is available through the API.

## 8. Text templates (TPL)

- **TPL-01** A template has a name, a target field, rich-text content and a scope. Target fields: test case summary, preconditions, postconditions, step action, step expected result, requirement description, plan description, build description, execution notes.
- **TPL-02** Scopes: global (Admin), project (Manager and Designer) and personal (any user with access). One default per target field and scope; a project default overrides a global default, and a personal default overrides both.
- **TPL-03** A new object's field is pre-filled with the applicable default. Editors have an "Insert template" control that adds the template at the cursor or replaces the field after confirmation.
- **TPL-04** Placeholders, resolved on insertion: project code, today's date, current user, and for objects that already have one, the identifier. Unknown placeholders are left unchanged.
- **TPL-05** Template content passes through the same rich-text sanitising as all other rich text.
- **TPL-06** Deleting or changing a template never alters content created from it. Project templates can be included in the copy wizard.

## 9. Issue tracker adapters (ITG)

- **ITG-01** In addition to link-only and generic REST, native adapters are provided for Jira (Cloud and Data Center), GitHub Issues, GitLab Issues, Redmine, Mantis, Bugzilla and YouTrack. Other trackers use the generic REST profile.
- **ITG-02** Each adapter declares its capabilities: connection test, issue lookup (summary, status, resolved flag), issue creation, listing of projects and issue types, status sync. A capability the adapter lacks degrades to link-only behaviour, and the UI says so.
- **ITG-03** Creating an issue from a failed or blocked result pre-fills title, description, case identifier and version, failed step, expected and actual result, build, platform and a link back to the result. The user can edit everything before sending. The new issue is linked automatically.
- **ITG-04** A mapping screen lets a Manager choose tracker project, issue type and field mapping per project, with a test call before saving.
- **ITG-05** Status sync uses the existing scheduler and the existing sync state and error fields. Failures are retried with backoff. Rate limits are respected, and lookups are cached for a configurable time.
- **ITG-06** Credentials are stored in the existing secrets store and are never shown or logged. Outgoing calls verify TLS by default, use timeouts, and refuse private, loopback and link-local targets unless an Admin explicitly allows a host.
- **ITG-07** All adapter calls are audited at connection level (not per field) and logged operationally.

## 10. Code repository links (CTR)

- **CTR-01** An Admin defines repository connections (GitHub, GitLab, Bitbucket, or a generic Git web URL). Where Arktos Firn already has repository connections and credentials, those are reused.
- **CTR-02** A Manager binds one or more repository connections to a project.
- **CTR-03** A test case may carry script links: repository, path, and branch, tag or commit. The case page shows each as a link that opens the file in the repository. An optional check reports whether the path still exists.
- **CTR-04** Script links belong to the case version and are carried by new versions. They are carried by import, export, the copy wizard and the API.
- **CTR-05** For automated cases, a script link can reference an item discovered in Arktos Firn, using the existing link layer.
- **CTR-06** CTR follows the credential, TLS and private-target rules of ITG-06.

## 11. External requirement sources (ERS)

- **ERS-01** An Admin defines requirement source connections: Jira, GitHub Issues, GitLab Issues, Redmine, and a generic REST source with a field-mapping profile. Existing tracker credentials may be reused.
- **ERS-02** A Manager binds a source to a requirement specification, with a query (project, filter or label) and a field mapping (identifier, title, description, status, priority, type).
- **ERS-03** Synchronisation is one-way, from the source into the specification. It runs on demand or on a schedule. Each run shows a preview (create, change, obsolete, unchanged) before confirmation on the first run, and may run unattended afterwards if the Manager chose that.
- **ERS-04** A changed source item creates a new requirement version with an automatic change note. Local-only fields (links to cases, keywords, custom fields) are untouched. An item removed or closed in the source marks the requirement Obsolete and never deletes it.
- **ERS-05** Each synchronised requirement keeps its source reference with a link back. Editing the mapped fields locally is blocked, with a note that the source is the master.
- **ERS-06** Every run produces a log (counts, per-item outcome, errors) stored like import and copy runs. ITG-06 rules apply to credentials and targets.

## 12. Baselines (BSL)

- **BSL-01** A plan baseline is an immutable snapshot of a plan at a moment: entries with pinned versions, platforms, builds and their state, results summary per build, assignments, and requirement coverage.
- **BSL-02** A specification baseline is an immutable snapshot of a project's specification: suite tree, case versions and statuses, requirement versions, links, relations and keywords.
- **BSL-03** Baselines are created manually, or automatically on build close or plan completion when the project option is on. Each has a name, a description, a creator and a timestamp, and is stored with a checksum.
- **BSL-04** Two baselines of the same kind, or a baseline and the current state, can be compared: entries added or removed, version changes (with link to VER-10 comparison), status changes, result changes, and coverage changes. The comparison can be exported in every existing report format.
- **BSL-05** A requirement or case version contained in a baseline counts as locked for VER-06 purposes.
- **BSL-06** Baselines cannot be edited. Creating needs Test Manager or Admin. Deleting needs Admin, with a mandatory reason, and is audited. A baseline referenced by an auto-baseline rule can be deleted only after the rule is changed.
- **BSL-07** Baselines are stored compactly in the primary database or in a configured storage destination, and are included in storage migration (existing STO behaviour).

## 13. Extensions (PLG)

- **PLG-01** An extension is a Python package installed on the server by an administrator, in the same way as the product's other packages. There is no upload, download or installation from the web interface.
- **PLG-02** Settings lists installed extensions with name, version, author, compatible product versions, requested capabilities and state. An Admin can enable or disable each one without restart. Incompatible extensions are refused at start and shown with the reason.
- **PLG-03** Extension points: additional report kinds; issue tracker adapters; requirement source adapters; import and export formats; read-only panels in defined slots on the case, requirement, plan and execution pages; read-only event observers (after save, after result).
- **PLG-04** Extensions use only the documented service interface. They cannot bypass role checks, read other tables directly, or change core data except through that interface.
- **PLG-05** An extension fault never breaks a core page. The error is logged and shown in the extension's entry, and an extension that fails repeatedly (configurable threshold) is disabled automatically with an audit entry.
- **PLG-06** Panels are rendered server-side from templates. Extension scripts and styles are served from the extension's own package under the product's origin. Inline script is never allowed.
- **PLG-07** Extension settings are stored in the settings store. Secrets go through the secrets store.
- **PLG-08** Enabling, disabling and configuring an extension is Admin-only and audited. Where an extension is provided without a verifiable signature, the Settings page says so.

## 14. XML exchange (XCH)

- **XCH-01** XML export and import exist for: suites and cases (with versions, steps, keywords, custom fields, requirement links, relations, script links, attachments), requirement specifications (groups, requirements, versions, links), plans (entries with pinned versions, platforms, builds, assignments) and execution results.
- **XCH-02** Each format has a published schema and a version attribute. Import validates against the schema and reports errors with line and element.
- **XCH-03** XML parsing is hardened: no external entities, no document type definitions, entity expansion disabled, and size, depth and element-count limits. A violation rejects the file with a clear message.
- **XCH-04** Import is preview, then confirm, then atomic per run (existing behaviour). Conflict policies: skip, create new version, rename. A report lists every object created, changed or skipped.
- **XCH-05** Attachments can be embedded (size limit) or referenced by an included file in an archive. Imported attachments go through the normal type and size checks and the active storage destination.
- **XCH-06** Results import maps rows by case identifier plus plan, build and platform names, keeps the source timestamp (RES-04), sets origin to "import", and offers a choice for unmatched rows: skip or report.
- **XCH-07** A mapping profile screen lets a Manager map elements of a foreign XML structure onto the product fields, so exports from other test management tools can be imported. Profiles are saved per project.
- **XCH-08** Acceptance: exporting a project and importing it into an empty project yields identical content. Identifiers are regenerated by the target project's rules and mapped consistently, including relations and links.
- **XCH-09** JSON and CSV exchange stay as they are. The XML formats are in addition.

## 15. Permissions added to the fixed matrix

| Capability | Admin | Test Manager | Test Designer | Tester | Viewer |
|---|---|---|---|---|---|
| Compare versions | ✓ | ✓ | ✓ | ✓ | ✓ |
| Adopt newer versions in plans | ✓ | ✓ | – | – | – |
| Manage relations | ✓ | ✓ | ✓ | – | – |
| Override dependency block | ✓ | ✓ | – | – | – |
| Watch objects | ✓ | ✓ | ✓ | ✓ | ✓ |
| Global templates | ✓ | – | – | – | – |
| Project templates | ✓ | ✓ | ✓ | – | – |
| Personal templates | ✓ | ✓ | ✓ | ✓ | ✓ |
| Define tracker, code and requirement source connections | ✓ | – | – | – | – |
| Bind connections to a project | ✓ | ✓ | – | – | – |
| Create a baseline | ✓ | ✓ | – | – | – |
| Delete a baseline | ✓ | – | – | – | – |
| Manage extensions | ✓ | – | – | – | – |
| XML import and export | ✓ | ✓ | – | – | – |

## 16. Interface rules (UI)

- **UI-01** All new screens use the existing design system and colours. No new libraries or styles outside it.
- **UI-02** Version comparison is a two-column view with inline highlights and a one-click switch between side-by-side and unified.
- **UI-03** Plan pages show the outdated-version count as a badge. The adoption preview reuses the preview-and-confirm pattern of the copy wizard.
- **UI-04** The execution screen shows dependency status, "result is for an earlier version" and tracker issue state in the existing right-hand context area.
- **UI-05** Watched changes, templates, baselines, connections and extensions get entries in the existing navigation and settings areas, shown only when the user has the right to use them.
- **UI-06** Keyboard operation and the existing accessibility behaviour are kept for every new control.

## 17. Acceptance summary

The delta is accepted when all of the following hold:
1. Editing an executed version always yields a new version, and nothing already recorded changes (VER-01, VER-02, VER-06).
2. Adopting a newer version in an open build flags earlier results and never touches a closed build (VER-23, VER-24).
3. For one prepared dataset, every screen, report, export and API response shows identical result counts (RES-06).
4. A cycle in dependency or blocking relations cannot be saved (REL-03), and enforced dependencies block results unless overridden with a comment (REL-06).
5. Keywords differ per version, and existing reports are unchanged after the upgrade (KWV-03).
6. A requirement synchronised from an external source creates versions and never overwrites local links (ERS-04).
7. A project exported to XML and imported into an empty project is identical in content (XCH-08).
8. A failing extension never breaks a core page (PLG-05).
9. With Arktos Drumlin off, none of this is visible anywhere (G-02).
10. User groups, notifications and custom roles do not exist anywhere in the product.

## Decisions I made that you may want to confirm

- **Executed versions lock** and editing creates a new version, instead of allowing in-place edits. This is the safest reading of the gap.
- **"Latest result" is by recorded time with a sequence tie-break**, and corrections don't move a result in the order. This replaces the current mixed behaviour with one rule.
- **Extensions run in-process and trust the administrator who installs them.** This is the riskiest item in the list. If you would rather keep the product closed, PLG can be cut without affecting anything else.
- **No tracker adapters read other systems' databases**, for security reasons.
- **Monitoring is in-app only**, since you ruled out email.
