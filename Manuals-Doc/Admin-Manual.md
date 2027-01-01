# Arktos Cryosphere 2.9.0 — Administrator Manual

Applies to **Arktos Cryosphere 2.9.0**. Earlier 2.7.0/2.8.0 upgrade examples
are retained only where they describe a historical upgrade path.

**How to read the validation markers** — every procedure carries one:

| Marker | What it means — example |
|---|---|
| **[verified]** | Someone really executed this against the release install package. Example: the evidence is in `GATE-LEDGER-2.7.0.md` or the earlier acceptance ledgers. |
| **[code/CI]** | This is documented from installer source and CI evidence, but not interactively validated in this manual. Treat it as checked logic, not a click-by-click witness. |
| **[doc-env]** | This was demonstrated on the isolated documentation environment with fixture data. The procedure is real; the names and values are examples. |

Every image embedded in this manual was recaptured or regenerated for the
**2.9.0 complete manual overhaul** on 2026-12-27. Browser frames show the
current 2.9.0 interface in disposable seeded documentation instances;
terminal/report frames are explicitly labelled generated evidence renders.
The Screenshot Index records the SHA-256 and capture kind of every embedded
asset, and the documentation regression tests compare the index and manifest
with the files actually embedded here.

> **2.9.0 package-rename evidence boundary.** Releases through 2.8.x were
> built under the historical `testorchestrator`/`TestOrchestrator` artifact
> names; 2.9.0 is the first release using the Arktos artifact, installer,
> service and path names. Older **[verified]** markers remain evidence for
> the underlying installer procedure, but they were not executions of the
> renamed 2.9.0 packages. The rename itself is source-, regression- and
> NSIS-compile-verified in this branch; the rebuilt 2.9.0 packages must
> repeat the applicable install/upgrade acceptance rows before packaged
> platform verification is claimed for them.

---

## Contents

- [1. Architecture and components](#1-architecture-and-components)
- [2. Platforms and prerequisites](#2-platforms-and-prerequisites)
- [3. Package selection and verification](#3-package-selection-and-verification)
- [4. Linux installation](#4-linux-installation)
- [5. Windows installation **[verified]**](#5-windows-installation-verified)
- [6. Execution targets — installation and operation](#6-execution-targets-installation-and-operation)
- [7. Security and administration](#7-security-and-administration)
- [8. Backup, restore, and upgrades](#8-backup-restore-and-upgrades)
- [9. Evidence and storage maintenance](#9-evidence-and-storage-maintenance)
- [10. Troubleshooting](#10-troubleshooting)
- [11. Documentation fixture boundary for worker and execution frames](#11-documentation-fixture-boundary-for-worker-and-execution-frames)
- [12. Runbooks — step by step](#12-runbooks-step-by-step)
- [13. Production deployment checklist](#13-production-deployment-checklist)
- [14. Configuration reference](#14-configuration-reference)
- [15. Network and authentication matrix](#15-network-and-authentication-matrix)
- [16. Disaster recovery — full restore](#16-disaster-recovery-full-restore)
- [17. Storage lifecycle and capacity](#17-storage-lifecycle-and-capacity)
- [18. Worker maintenance and failure recovery](#18-worker-maintenance-and-failure-recovery)
- [19. Credential and certificate lifecycle](#19-credential-and-certificate-lifecycle)
- [20. Version and upgrade matrix](#20-version-and-upgrade-matrix)
- [21. Incident runbooks](#21-incident-runbooks)
- [22. Secrets, credentials and scope settings](#22-secrets-credentials-and-scope-settings)
- [23. Dependency preparation (`deps_prepare`) — security and operation](#23-dependency-preparation-deps_prepare-security-and-operation)
- [24. KRE licensing modes — and the licensed-key exposure statement](#24-kre-licensing-modes-and-the-licensed-key-exposure-statement)
- [25. System operations pages — control reference](#25-system-operations-pages-control-reference)
- [26. Quick-start — first installation in thirty minutes](#26-quick-start-first-installation-in-thirty-minutes)
- [27. 2.8.0 installation, upgrade, and payload verification notes](#27-280-installation-upgrade-and-payload-verification-notes)
- [28. Runner capacity and framework project-root operation](#28-runner-capacity-and-framework-project-root-operation)
- [29. SSO, LDAP, and Active Directory administration](#29-sso-ldap-and-active-directory-administration)
- [30. PostgreSQL database operations](#30-postgresql-database-operations)
- [31. Object-storage artifact stores](#31-object-storage-artifact-stores)
- [32. CI result-ingestion operations](#32-ci-result-ingestion-operations)
- [33. Arktos Drumlin administration](#33-arktos-drumlin-administration-290)
- [Reports operations](#reports-operations)

## 1. Architecture and components

```mermaid
flowchart LR
    subgraph EXT["External"]
        BR["browser<br/>admin + end users"]
        GIT["Git repository"]
        KLS["Katalon licence service"]
        SSHH["agentless SSH host<br/>sshd + runtimes only<br/>(no agent installed)"]
        CI["CI systems<br/>Jenkins - GitHub Actions -<br/>GitLab CI - Azure DevOps -<br/>Bitbucket - TeamCity -<br/>Bamboo - CircleCI"]
        IDP["SSO identity providers<br/>OIDC - SAML 2.0 -<br/>LDAP / Active Directory"]
        S3[("object storage<br/>S3-compatible<br/>artifact store")]
    end

    subgraph HOST["Portal host (single machine, systemd)"]
        direction TB
        subgraph APPUNIT["app unit (arktos-cryosphere-web)"]
            CHR["Cheroot HTTPS :443<br/>+ optional :8080 redirect<br/>(in-process)"]
            APP["Flask + Waitress :18080<br/>Python 3.12 payload + offline venv"]
            RLAB["reporting_labs<br/>vendored package (MIT)"]
            DB[("SQLite<br/>Alembic-migrated")]
            CHR --> APP
            APP --> RLAB
            APP --> DB
        end
        subgraph BB["Buildbot (controller-side)"]
            BBM["buildbot master 4.3.0<br/>REST :8010 loopback only<br/>PB :9989"]
            BBL["to-local worker"]
            BBS["to-ssh-dispatcher worker"]
            BBM --- BBL
            BBM --- BBS
        end
        FS[/"instance data dir<br/>evidence - workspaces - staging -<br/>licence.json - certs - secret.key"/]
        APP -->|REST submit/poll/cancel| BBM
        APP --> FS
        BBL --> FS
    end

    subgraph WH["Remote worker host(s)"]
        direction TB
        WKR["buildbot-worker 4.3.0<br/>from bundled offline installer"]
        KRE["KRE / katalonc<br/>NOT SHIPPED - install<br/>and licence it yourself"]
        NODE["Node.js runtime<br/>npx playwright test /<br/>npx cypress run"]
        PYF["Python runtime<br/>python -m robot /<br/>python -m pytest"]
        WWS["job workspace +<br/>worker credential file"]
        WKR --> KRE
        WKR --> NODE
        WKR --> PYF
        KRE --> WWS
        NODE --> WWS
        PYF --> WWS
    end

    BR -->|HTTPS| CHR
    CI -->|"push test results<br/>HTTPS + integration token"| CHR
    WKR -->|"outbound PB :9989<br/>(per-worker password)"| BBM
    BBS -->|"SSH exec + SFTP collect"| SSHH
    APP -->|clone/fetch SSH or HTTPS| GIT
    APP -->|"durable artifact upload<br/>+ retrieval (TLS)"| S3
    BR -.->|"SSO login redirect<br/>(OIDC / SAML 2.0)"| IDP
    APP -.->|"LDAP/LDAPS bind<br/>+ assertion validation"| IDP
    KRE -.->|activation| KLS

    classDef bundled fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef external fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef own fill:#fde68a,stroke:#92400e,color:#0f172a
    classDef data fill:#fef9c3,stroke:#a16207,color:#0f172a
    class CHR,APP,RLAB,BBM,BBL,BBS,WKR bundled
    class BR,GIT,KLS,SSHH,CI,IDP,S3 external
    class KRE,NODE,PYF,WWS own
    class DB,FS data
```

![Component/deployment diagram — rendered copy](Screenshot-Doc/admin/architecture-diagram.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/architecture-diagram.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

Colour key: grey = shipped components (Cheroot + Flask/Waitress app,
reporting_labs, Buildbot master/workers); yellow = persistent data;
amber = **not shipped** — KRE and worker-side files you install and
licence yourself; blue = external services (Git hosting, CI systems,
SSO identity providers, the Katalon licence service, S3-compatible
object storage) and agentless SSH hosts.


| Piece | Do we install it? | What it does — example |
|---|---|---|
| Portal | **Yes** — Python 3.12 payload + offline venv | Serves the web UI. Flask/Waitress sits behind in-process **Cheroot** HTTPS; the SQLite database lives in the instance directory and is migrated by Alembic. Example: an admin opens `https://localhost:8443`. |
| Buildbot master + controller workers | **Yes** — bundled Python packages **4.3.0** (`buildbot`, `buildbot-worker`, `buildbot-www`, `paramiko`) | Accepts jobs from the portal and runs them on the selected target. The master REST API is loopback-only (`127.0.0.1:8010`); workers use their own passwords over PB `:9989`. |
| Remote workers | **Yes, as installers** — Windows `.exe` and Linux offline script | A machine you choose connects outward to PB and runs jobs. Example: a Windows QA PC connects to the controller; no inbound port is needed on that PC. Workers are created and credentialed in Administration → Settings → Workers & runtimes. |
| Agentless SSH path | **Yes** — controller-side `paramiko` on the `to-ssh-dispatcher` worker | The controller connects to a host over SSH and runs there. The remote host needs **only** `sshd` + KRE — no installed worker or agent. |
| reportingLabs | **Yes** — vendored `reporting_labs` (MIT) | Builds the static HTML report you open from an execution. |
| KRE | **No — not shipped** | Install and license it on each execution host yourself. Example: install Katalon Runtime Engine on the Windows worker before registering that runtime. |

### What an install places on the host

A supported install (tarball `install.sh` / `.run`, or the Windows
installer) creates three trees plus service definitions:

| Location | What lives there — example |
|---|---|
| **Payload** (`--payload`, default under the install root) | The replaceable program files: application source (`testorchestrator/`, `wsgi.py`), `3rdparty/` (`python-runtime`, `python-wheels` including Buildbot wheels, `git`, `reporting_labs`), the offline-built app `venv/`, `requirements.txt`, and licences. Example: this is the tree an upgrade may replace. |
| **Config** (`--config`) | The files that tell services how to start: `web.env` (settings, not secrets), Buildbot master/worker config, `secrets.json` (0600), and the systemd unit files (`arktos-cryosphere-web`, `-worker`, `-buildbot-master`, `-buildbot-local`, `-buildbot-ssh`). Example: edit `web.env` only when the manual tells you to. |
| **Data** (`--data`) | The state you must back up: SQLite instance DB, Buildbot runtime state, per-execution `evidence/`, `certs/`, `logs/`, and per-run `workspaces/`. Example: if you restore only the payload, your history and credentials are still missing. |

Services: `arktos-cryosphere-web` (Waitress :18080 loopback),
`arktos-cryosphere-buildbot-master` (REST + PB), `arktos-cryosphere-buildbot-local`/`...-ssh` (controller workers), `arktos-cryosphere-worker` (dispatch worker
launcher). On a host without systemd, `--no-service-start` stages the
units only — start the processes manually with the same config files.

### Data flow

**End-to-end flow** — numbered flows ①–㉗ trace dispatch, Drumlin manual execution,
linked automation, result intake, and reporting end to end:

```mermaid
flowchart LR
    subgraph EXT["External actors and services"]
        U["End user / administrator<br/>web browser"]
        GIT["Git repository<br/>suite sources"]
        KLS["Katalon licence service<br/>(optional, KRE activation)"]
        SSHH["Agentless SSH host<br/>sshd + KRE or Node.js/Python<br/>runtimes + browser + run dir<br/>(no agent installed)"]
        CI["CI system<br/>Jenkins - GitHub Actions -<br/>GitLab CI - Azure DevOps -<br/>Bitbucket - TeamCity -<br/>Bamboo - CircleCI"]
        IDP["SSO identity provider<br/>OIDC - SAML 2.0 -<br/>LDAP / Active Directory"]
        S3[("Object storage<br/>S3-compatible<br/>artifact store")]
    end

    subgraph PH["Portal host"]
        direction TB
        CHR["Cheroot (in-process)<br/>TLS :443 / HTTP :8080 redirect"]
        APP["Arktos Cryosphere app<br/>Waitress + Flask :18080<br/>owns schedules, run IDs,<br/>status, reports, evidence"]
        DB[("SQLite database<br/>data/testorchestrator.db")]
        BBM["buildbot master<br/>REST :8010 loopback only<br/>PB :9989"]
        BBL["to-local worker"]
        BBS["to-ssh-dispatcher worker"]
        RLAB["reportingLabs<br/>vendored, in-process"]
        subgraph FS["Persistent data/ filesystem"]
            EV["evidence/ + imported-evidence/"]
            WS["bindings/ workspaces"]
            STG["import-staging/"]
            GEN["generated reports/"]
            KEY["licence.json - certs/<br/>secret.key - buildbot creds"]
        end
        TMSTORE[("core Arktos Drumlin tables<br/>in data/testorchestrator.db<br/>tm_projects / tm_suites / tm_test_cases<br/>tm_requirements<br/>tm_plans / tm_builds / tm_plan_entries<br/>links: tm_project_links / tm_object_links<br/>tm_link_events<br/>results: tm_executions / tm_execution_steps<br/>intake: tm_result_intake_runs / tm_result_intake_items<br/>documents/files: tm_generated_documents<br/>tm_attachments / tm_baselines")]
    end

    subgraph WH["Remote worker host"]
        WKR["buildbot-worker<br/>(offline installer)"]
        KRE["KRE runtime<br/>katalonc subprocess"]
        NODE["Node.js runtime<br/>npx playwright test /<br/>npx cypress run"]
        ROB["Python runtime<br/>python -m robot /<br/>python -m pytest"]
        BRW["target-local browser<br/>Chromium - Firefox -<br/>WebKit - Electron"]
        WWS["job workspace +<br/>worker credential file"]
        OUT["Katalon Reports/ +<br/>JUnit - traces -<br/>screenshots - videos"]
    end

    U -->|"① HTTPS :443"| CHR
    CHR -->|"② in-process → Waitress :18080"| APP
    APP -->|"③ SQL: authn, config,<br/>executions, history"| DB
    APP -->|"④ write dispatch intent<br/>outbox table + snapshot"| DB
    APP -->|"⑤ submit buildrequest<br/>REST + exec_spec (no secrets)"| BBM
    BBM -->|"⑥ assign to builder's worker"| BBL
    WKR -->|"⑦ outbound PB +<br/>worker password"| BBM
    BBM -->|"⑧ run step commands<br/>(local or remote)"| BBL
    BBL -->|"⑨ spawn katalonc / npx /<br/>python -m (pure argv)"| KRE
    BBL --> NODE
    BBL --> ROB
    KRE -.->|"⑩ optional licence activation"| KLS
    NODE -->|"⑪ launch under<br/>worker account"| BRW
    KRE -->|"⑫ writes"| OUT
    NODE --> OUT
    ROB --> OUT
    BBL -->|"⑬ upload artifacts<br/>(junit, logs, trace, video)"| BBM
    BBS -->|"⑭ SSH exec launch/monitor<br/>+ SFTP collect<br/>(npx run on host, no agent)"| SSHH
    SSHH --> BBS
    APP -->|"⑮ REST poll state, reconcile<br/>download artifacts"| BBM
    APP -->|"⑯ normalize JUnit → case rows<br/>+ store evidence"| EV
    APP -->|"⑯ generate report"| RLAB
    RLAB --> GEN
    APP -->|"⑰ clone/fetch<br/>SSH or HTTPS + stored credential"| GIT
    GIT -->|"⑱ checkout"| WS
    APP -->|"⑲ stage - confirm - ingest"| STG
    APP -.->|"⑳ pages, status, logs, reports,<br/>evidence links"| CHR
    CI -->|"㉑ HTTPS push JUnit results<br/>one-time integration token -<br/>idempotent - project/system scoped"| CHR
    U -.->|"㉒ SSO login redirect<br/>(OIDC / SAML 2.0)"| IDP
    APP -.->|"㉒ LDAP/LDAPS bind +<br/>group-role mapping -<br/>assertion/token validation"| IDP
    APP -->|"㉓ durable artifact upload<br/>+ retrieval (TLS, optional)"| S3
    U -->|"㉔ manual execution<br/>enter/correct result"| APP
    U -->|"㉕ Drumlin plan automation trigger"| APP
    APP -->|"㉕ unchanged orchestration queue<br/>extra_snapshot tm_trigger provenance"| BBM
    APP -->|"㉔/㉖/㉗ Drumlin execution + link rows;<br/>signed interactive or automatic intake/projection;<br/>queued/retained document metadata"| TMSTORE
    APP --> KEY
    KRE --> WWS
    NODE --> WWS

    classDef actor fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef proc fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef store fill:#fef9c3,stroke:#a16207,color:#0f172a
    classDef worker fill:#dcfce7,stroke:#166534,color:#0f172a
    classDef tm fill:#ede9fe,stroke:#6d28d9,color:#0f172a
    class U,GIT,KLS,SSHH,CI,IDP,S3 actor
    class CHR,APP,BBM,BBL,BBS,RLAB proc
    class DB,EV,WS,STG,GEN,KEY store
    class WKR,KRE,NODE,ROB,BRW,OUT,WWS worker
    class TMSTORE tm
```

![Data-flow diagram — rendered copy](Screenshot-Doc/admin/dataflow-diagram.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/dataflow-diagram.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

Flow summary: ①–③ the browser reaches the portal over HTTPS served
by the in-process **Cheroot** tier → Waitress; the app reads/writes
SQLite. ④–⑤ a dispatch is snapshotted, recorded in the outbox, and
submitted to the Buildbot master over its loopback REST API as a
buildrequest carrying an `exec_spec` (no secrets). ⑥–⑫ the master
assigns it to the target's builder: `to-local` runs on the controller;
remote `buildbot-worker`s connect outbound over PB with per-worker
passwords (⑦); the worker spawns the framework runtime as pure argv
(⑨), target-local browsers launch under the worker account for Node
frameworks (⑪), output is written (⑫), and artifacts are uploaded
back to the master (⑬); the `to-ssh-dispatcher` instead runs jobs on
agentless hosts over SSH and collects over SFTP (⑭). ⑮–⑯ the app
polls/reconciles the buildrequest, downloads artifacts, normalizes
JUnit into case rows, and stores `evidence/` + execution rows —
Arktos Cryosphere stays authoritative for run state. **Cancellation**
flows the reverse path: the app cancels the buildrequest (queued or
running); SSH targets are reported `CANCELED` only after the remote
process tree is confirmed dead. reportingLabs renders the report
in-process as part of the same ⑯ evidence pipeline; ⑰–⑲ cover
repository bindings; ⑳ status, logs, reports, and evidence are served
back to the browser. ㉑ CI systems push JUnit results over HTTPS with
a per-integration one-time token — ingestion is idempotent and
project/system-scoped. ㉒ SSO authentication: OIDC/SAML logins are
browser-mediated redirects, while LDAP/Active Directory uses an
app-side LDAPS bind with group-to-role mapping. ㉓ artifacts may
optionally be uploaded to the durable S3-compatible object store
after evidence collection and are retrieved from it when the local
staging copy is gone. ㉔ Drumlin manual execution records results in
`tm_executions` / `tm_execution_steps`. Correction of the executor's own
unsigned latest manual row inside the grace window updates that row in one
audited transaction; otherwise correction creates a superseding row.
Ordering is fixed by ingestion time and sequence. ㉕ the Drumlin automation
trigger resolves the single linked Firn plan through the project/object
link rows, requires execution permission on both sides, and enters the
unchanged orchestration queue with `tm_trigger` provenance. ㉖ the
reversible bridge itself lives in `tm_project_links`, `tm_object_links`,
and append-only `tm_link_events`. ㉗ terminal Firn results are projected
into Drumlin executions through signed interactive publication or, where
unsigned automatic intake is allowed, the worker sweep. Both paths write
the durable `tm_result_intake_runs` / `tm_result_intake_items` ledger.
Queued and retained generated-document metadata is recorded in
`tm_generated_documents`; persisted bytes use the configured document
storage destination, while non-retained synchronous exports are returned
directly.


### Drumlin integrity, signature, intake, and reporting flows

#### Audit-chain formation and verification

Business mutations and their audit records commit or roll back in the
same transaction; standalone security and system events are audited as
their own actions. Each chain row carries a gap-free sequence number and
links `previous_hash` to the prior `record_hash`; seals and verification
runs are separate immutable evidence tables.

```mermaid
flowchart LR
    ACT["User or system action<br/>business mutation"]
    WRITE["write_audit_record<br/>inside the same transaction"]
    START[("audit.chain_started<br/>first chain sequence<br/>ZERO_HASH previous_hash<br/>legacy-range content hash")]
    SEQ[("audit_sequence_state<br/>atomic gap-free sequence_no")]
    AE[("audit_events<br/>sequence_no - event_code<br/>object / outcome / reason<br/>changes_json - content_hash<br/>previous_hash - record_hash")]
    AV[("audit_event_values<br/>oversize old/new values<br/>hash-linked")]
    AI[("audit_actor_identities<br/>display snapshot<br/>presentation-only erasure pseudonymisation")]
    SEAL["Migration, daily or on-demand seal<br/>covers chain tip"]
    AS[("audit_seals<br/>last_sequence - last_hash<br/>record_count - seal_hash<br/>external_status")]
    EXT[/"external anchor<br/>append-only canonical seal JSON<br/>optional separate file"/]
    VERIFY["Manual / scheduled verification<br/>recompute every record_hash<br/>compare previous_hash links + seals"]
    AIR[("audit_integrity_runs<br/>verified / failed / error<br/>first_failing_sequence<br/>checked_count - last_hash")]
    ARCH["Verified archive reconstruction<br/>transaction-local delete permit"]
    TRIG["Database triggers<br/>block ordinary UPDATE / DELETE"]

    ACT -->|"① business change + audit<br/>commit or roll back together"| WRITE
    WRITE -->|"② allocate next sequence_no"| SEQ
    WRITE -->|"③ first write creates chain genesis"| START
    START -.->|"genesis record_hash precedes<br/>the first ordinary row"| AE
    WRITE -->|"④ append row:<br/>previous_hash = prior record_hash;<br/>record_hash = canonical row hash"| AE
    WRITE --> AV
    WRITE --> AI
    SEAL -->|"⑤ seal exact tip"| AS
    AS -->|"⑥ duplicate canonical seal<br/>when configured"| EXT
    AE -->|"⑦ rows in sequence order"| VERIFY
    AS -->|"database seals"| VERIFY
    EXT -->|"⑧ external anchor copies<br/>when configured"| VERIFY
    VERIFY -->|"⑨ immutable verification report"| AIR
    ARCH -->|"⑩ narrow verified-archive exception"| AE
    TRIG -.->|"blocks tampering outside<br/>the archive procedure"| AE

    classDef actor fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef proc fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef store fill:#fef9c3,stroke:#a16207,color:#0f172a
    classDef guard fill:#fee2e2,stroke:#b91c1c,color:#0f172a
    class ACT actor
    class WRITE,SEAL,VERIFY,ARCH proc
    class START,SEQ,AE,AV,AI,AS,AIR store
    class EXT,TRIG guard
```

![Audit-chain formation and verification flow — rendered copy](Screenshot-Doc/admin/audit-integrity-flow.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/audit-integrity-flow.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

#### Electronic-signature ceremony

Signature-required actions refuse stale or failed authentication
before mutation. A successful ceremony binds the exact object version
and canonical `content_hash` in one transaction with the protected
business change.

```mermaid
flowchart TD
    USER["User starts a protected action<br/>case / requirement approval<br/>plan activation or completion<br/>build closure - baseline creation<br/>result recording or correction<br/>audit review / exception resolution<br/>validation periodic review"]
    CHECK{"Project or governance rule<br/>signature required?"}
    UNSIGNED["No ceremony configured<br/>action proceeds under normal permissions"]
    AUTH["Fresh re-authentication<br/>local password / LDAP bind /<br/>OIDC or SAML provider proof<br/>not older than five minutes"]
    FAIL["Refusal before mutation<br/>shared login lockout counts the attempt"]
    FAILAUDIT[("audit.signature_failed<br/>standalone audit_events row<br/>no business object changes")]
    HASH["Canonical signed-object payload<br/>exact object id + version + content<br/>SHA-256 content_hash"]
    TX["one transaction<br/>business mutation<br/>+ electronic_signatures row<br/>+ audit.signature_applied audit_events row"]
    SIG[("electronic_signatures<br/>signer identity snapshot<br/>meaning / action / comment<br/>object coordinates<br/>content_hash / auth_method")]
    AUDIT[("audit_events<br/>hash-chained evidence<br/>signature id + content hash")]
    COMMIT["Commit: signed action is visible<br/>Rollback: mutation, signature and audit row<br/>vanish together"]

    USER --> CHECK
    CHECK -->|"no"| UNSIGNED
    CHECK -->|"yes"| AUTH
    AUTH -->|"authentication refused<br/>or stale proof"| FAIL
    FAIL --> FAILAUDIT
    AUTH -->|"authentication accepted"| HASH
    HASH --> TX
    TX --> SIG
    TX --> AUDIT
    SIG --> COMMIT
    AUDIT --> COMMIT

    classDef actor fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef proc fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef store fill:#fef9c3,stroke:#a16207,color:#0f172a
    classDef danger fill:#fee2e2,stroke:#b91c1c,color:#0f172a
    class USER actor
    class CHECK,AUTH,HASH,TX,UNSIGNED,COMMIT proc
    class SIG,AUDIT store
    class FAIL,FAILAUDIT danger
```

![Electronic-signature ceremony flow — rendered copy](Screenshot-Doc/admin/signature-flow.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/signature-flow.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

#### Automated result intake and propagation

Arktos Firn remains authoritative for automated execution evidence.
Publication projects terminal results through the active project bridge
into Drumlin execution records keyed for idempotent republication:
unsigned projections update in place, signed projections gain correction
successors, and explicit durable rows record projected, updated, skipped,
unmapped, and error outcomes.

```mermaid
flowchart TD
    FIRN["Arktos Firn terminal execution<br/>authoritative TestResult rows<br/>reports + artifacts stay in Firn"]
    MANUAL["Manual publish picker<br/>preview + confirmation"]
    SWEEP["Worker sweep<br/>process_automatic_result_intake"]
    VALID["Validate active tm_project_links<br/>modules + execution links enabled<br/>terminal execution / plan in pair<br/>open active Drumlin build"]
    SIGN{"Result recording signature<br/>required by project?"}
    CEREMONY["signed interactive publication<br/>fresh signing ceremony before mutation"]
    REFUSE["Automatic mode fails closed<br/>interactive signature impossible"]
    MAP["Resolve result identity<br/>source item / token match<br/>active tm_object_links case bridge"]
    UNMAPPED["No active case automation link<br/>explicit unmapped outcome"]
    CREATE["Create intake run row<br/>status running"]
    COMPLETE["Finish intake run<br/>status completed / failed<br/>rollup counts"]
    ITEMS[("tm_result_intake_items<br/>singleton result-link row<br/>updated on republication<br/>projected / updated / skipped /<br/>unmapped / error")]
    RUNS[("tm_result_intake_runs<br/>manual or automatic run<br/>projected / updated / skipped /<br/>unmapped / error counts")]
    KEY["Stable automation_key<br/>TO execution + logical result key<br/>attempt suffix only in every-attempt mode"]
    UPSERT["Create or update projection<br/>unsigned rows update in place<br/>signed rows gain correction successors"]
    EXEC[("tm_executions<br/>origin automated<br/>recorded_at + sequence<br/>automation_key + provenance JSON")]
    ATTACH["Optional key-artifact copies<br/>checksum-verified TM attachments<br/>deep links back to authoritative Firn evidence"]
    PREC["Current-result resolution<br/>latest wins ordering by default:<br/>recorded_at then sequence;<br/>project-link precedence can select manual,<br/>automated, latest or worst"]
    NOTIFY["After commit:<br/>extension after_result observers<br/>for created projection rows;<br/>manual publication writes result.imported audit<br/>and emits an operational-log summary"]

    FIRN --> MANUAL
    FIRN --> SWEEP
    MANUAL --> VALID
    SWEEP --> VALID
    VALID -->|"valid target"| SIGN
    VALID -->|"automatic validation failure"| RUNS
    SIGN -->|"yes + manual"| CEREMONY
    SIGN -->|"yes + automatic"| REFUSE
    REFUSE -->|"automatic failure evidence"| RUNS
    SIGN -->|"no"| CREATE
    CEREMONY --> CREATE
    CREATE --> MAP
    CREATE -.-> RUNS
    MAP -->|"no linked case"| UNMAPPED
    MAP -->|"linked case in target plan"| KEY
    UNMAPPED --> ITEMS
    KEY --> UPSERT
    UPSERT --> EXEC
    UPSERT --> ATTACH
    UPSERT --> ITEMS
    EXEC --> PREC
    ITEMS --> COMPLETE
    COMPLETE --> RUNS
    RUNS --> NOTIFY

    classDef actor fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef proc fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef store fill:#fef9c3,stroke:#a16207,color:#0f172a
    classDef warn fill:#fee2e2,stroke:#b91c1c,color:#0f172a
    class FIRN actor
    class MANUAL,SWEEP,VALID,CREATE,SIGN,CEREMONY,MAP,KEY,UPSERT,ATTACH,PREC,COMPLETE,NOTIFY proc
    class ITEMS,RUNS,EXEC store
    class UNMAPPED,REFUSE warn
```

![Automated result intake and propagation flow — rendered copy](Screenshot-Doc/admin/result-intake-flow.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/result-intake-flow.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

#### Report and export generation

Workspace cross-project exports and baseline-comparison exports are
generated synchronously; comparison exports are never persisted. Project
report and specification exports at or below the document background
threshold are also synchronous; larger requests are queued and processed
by the document worker. For readability the diagram follows the main
report/specification pipeline; baseline comparisons use only the
synchronous non-persisted branch. Downloads are always attachment
responses with content-type, cache, and HTML content-security protections.

```mermaid
flowchart TD
    USER["Browser or API client<br/>project report / specification document<br/>workspace report export"]
    WSREP["workspace cross-project reports<br/>/tm/reports sight-gated overview"]
    PLANREP["Project reports + test specification<br/>+ requirement specification"]
    SETTINGS["Document settings<br/>company / copyright / confidentiality<br/>keep generated files<br/>document background threshold"]
    DECIDE{"estimated_rows above<br/>document background threshold?"}
    SYNC["Synchronous generation<br/>inside the request"]
    QUEUE["Queue row<br/>status queued"]
    DOCS[("tm_generated_documents<br/>queued jobs + retained generated files<br/>kind / title / format / status<br/>filename / checksum_sha256<br/>storage_path / storage_destination<br/>keep_file / file_deleted")]
    WORKER["Background document worker<br/>atomic queued → running claim<br/>revalidates owner/project access<br/>and report-plan visibility"]
    BUILD["Document builders<br/>compute report/specification content<br/>in the user's captured time zone"]
    FORMATS["HTML / PDF / CSV / XLSX / DOCX / mailable HTML"]
    STORE["Storage service<br/>non-guessable object key<br/>local or configured durable destination"]
    AUDIT[("audit_events<br/>tm.document.queued / generated<br/>tm.document.exported / downloaded<br/>tm.object_exported (workspace report)")]
    SAFE["safe download response<br/>as_attachment + nosniff + no-store<br/>HTML CSP default-src none"]
    GENDL["generated-document download route<br/>project/plan visibility revalidated<br/>stored bytes read for this authorized response"]
    CLEAN["One-shot default retention<br/>successful download removes bytes<br/>metadata + checksum remain"]
    OUT["Downloaded document<br/>or generated-document detail page"]

    USER --> WSREP
    USER --> PLANREP
    WSREP -->|"workspace export audit"| AUDIT
    WSREP --> BUILD
    PLANREP --> DECIDE
    SETTINGS --> DECIDE
    DECIDE -->|"no / small export"| SYNC
    DECIDE -->|"yes"| QUEUE
    QUEUE --> DOCS
    QUEUE --> WORKER
    WORKER --> BUILD
    SYNC --> BUILD
    BUILD --> FORMATS
    FORMATS -->|"background or retained project bytes"| STORE
    FORMATS -->|"immediate non-retained export"| SAFE
    STORE --> DOCS
    DOCS -->|"completed generated document"| GENDL
    GENDL --> SAFE
    QUEUE --> AUDIT
    WORKER --> AUDIT
    SYNC --> AUDIT
    GENDL --> AUDIT
    GENDL --> CLEAN
    SAFE --> OUT

    classDef actor fill:#dbeafe,stroke:#1e40af,color:#0f172a
    classDef proc fill:#f1f5f9,stroke:#334155,color:#0f172a
    classDef store fill:#fef9c3,stroke:#a16207,color:#0f172a
    classDef guard fill:#dcfce7,stroke:#166534,color:#0f172a
    class USER actor
    class WSREP,PLANREP,SETTINGS,DECIDE,SYNC,QUEUE,WORKER,BUILD,FORMATS,GENDL,CLEAN,OUT proc
    class DOCS,AUDIT store
    class STORE,SAFE guard
```

![Report and export generation flow — rendered copy](Screenshot-Doc/admin/report-export-flow.png)
*(rendered from the mermaid source `Screenshot-Doc/admin/report-export-flow.mmd` —
in the web/GitHub view the interactive diagram renders in place of this image)*

**Historical-result import** follows the same storage path minus the
worker: preview classifies repo results → confirm writes executions,
results, and imported evidence → the same report/evidence views serve
them. Evidence that never reached the repository cannot be recreated
(see User Manual §6).

## 2. Platforms and prerequisites

### 2.1 Linux

- x86-64 Linux with glibc; the package is fully self-contained —
  **no system Python, pip, or network needed at install time**
  (bundled runtime + vendored wheels).
- Root (or sudo) only for system-wide installs under
  `/opt`/`/var/lib`/`/etc` + systemd units. A non-root user can run
  the entire payload with `--no-service-start` and explicit
  `--payload/--data/--config` directories.
- Outbound reachability to your Git hosting for bindings/imports.
- `git` is not required on the host — a pure-Python backend
  (dulwich) handles clone/fetch/checkout.

### 2.2 Windows

- Windows amd64 can host the **controller itself** —
  `arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe` installs
  the same Cheroot portal, embedded Python, and Buildbot 4.3.0 stack
  (master + `to-local` + `to-ssh-dispatcher`) as the Linux packages,
  lifecycle-managed via Scheduled Tasks under
  `%ProgramData%\Arktos Cryosphere` (§5).
- Windows amd64 **execution hosts** install only the bundled Buildbot
  worker — `Arktos-Cryosphere-Buildbot-Worker-Setup-4.3.0-UNSIGNED.exe`
  — downloaded from the installed portal (§6.1).
- **[verified]** The Windows **controller** installer has been run
  interactively on a real Windows host — install, Scheduled Tasks,
  first login, and the finish-page browser launch all verified.
  The remote **worker** `.exe` is compiled and payload-gated in CI;
  its interactive walkthrough is tracked separately. Both installers
  are **unsigned** — expect SmartScreen warnings and plan your own
  signing/trust policy before production rollout.

## 3. Package selection and verification

Download from the GitHub release `2.9.0`:

| Asset | What you use it for — example |
|---|---|
| `arktos-cryosphere-2.9.0-linux-x86_64.tar.gz` | The normal Linux installer package. Example: extract it, then run `install.sh`. |
| `arktos-cryosphere-2.9.0-linux-x86_64.run` | The same Linux payload in one self-extracting file. Example: use it when you want one executable download. |
| `arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe` | The Windows controller installer (§5.1). Example: run it on a Windows Server that hosts the portal. |
| `Arktos-Cryosphere-Buildbot-Sources-4.3.0.tar.gz` | The corresponding source code for the bundled GPL components. Keep it with the release for license compliance. |
| `SHA256SUMS.txt` | The checksum list. Example: `sha256sum -c SHA256SUMS.txt --ignore-missing` proves the download was not corrupted or swapped. It also covers the bundled worker `.exe`. |
| `build-manifest.json` | The build receipt: source commit, dirty flag, tool versions. Example: use it to prove exactly which commit produced the package. |

The Windows Buildbot worker installer
(`Arktos-Cryosphere-Buildbot-Worker-Setup-4.3.0-UNSIGNED.exe`) is
**bundled inside the packages** at `packaging/windows/…` and is
served by the portal as a download (§6.1), next to the matching
corresponding-source archive. It is not published as a standalone
release asset.

Verify before installing **[verified]**:

```bash
curl -LO https://github.com/IT-Space-ltd/TestOrchestrator/releases/download/2.9.0/SHA256SUMS.txt
curl -LO https://github.com/IT-Space-ltd/TestOrchestrator/releases/download/2.9.0/arktos-cryosphere-2.9.0-linux-x86_64.tar.gz
sha256sum -c SHA256SUMS.txt --ignore-missing
# arktos-cryosphere-2.9.0-linux-x86_64.tar.gz: OK
```

The manifest pins the exact source commit and the bundled Buildbot
version (`4.3.0`).

## 4. Linux installation

### 4.1 Requirements

- No licence is required to install or run the application — the
  Arktos Cryosphere application licence is **informational only**
  (§12.4). If you were issued a code (`TO1.…`) and want it recorded,
  pass it via the `TO_LICENCE_CODE` environment variable (never
  logged); it is validated and stored for status display, but a
  rejected or absent code never aborts the install.

### 4.2 Tarball install — step by step **[verified]**

**Step 1 — verify the package.** Download `SHA256SUMS.txt` beside the
tarball and check it before anything runs:

```bash
sha256sum -c SHA256SUMS.txt
# arktos-cryosphere-2.9.0-linux-x86_64.tar.gz: OK
```

**Step 2 — extract and run the installer:**

```bash
tar -xzf arktos-cryosphere-2.9.0-linux-x86_64.tar.gz
cd arktos-cryosphere-2.9.0-linux-x86_64

# interactive — licence prompt is optional (Enter skips it)
sudo bash install.sh

# or unattended, explicit directories, units staged but not started:
bash install.sh \
    --payload /opt/arktos-cryosphere \
    --data /var/lib/arktos-cryosphere \
    --config /etc/arktos-cryosphere \
    --https-port 443 --http-port 8080 \
    --no-service-start --yes
```

Steps 1–2 are represented below by an illustrative current-version
terminal render, not a captured installer log. It shows the valid command
shape, artifact name and unit names; expect the real installer to print
more detail about worker-asset staging, offline venvs, Buildbot
provisioning, unit enablement and readiness:

![Installer transcript — checksum, extraction, install.sh output](Screenshot-Doc/admin/install-transcript.png)

**Step 3 — sign in.** Browse to `https://<host>/` (the installer
prints the local URL). On a fresh install the bootstrap account is
`Admin`/`Admin`:

![Sign-in page](Screenshot-Doc/user/login.png)

**Step 4 — set the real admin password.** The first sign-in is forced
to the password-change form — nothing else is reachable until a
strong password (≥12 chars, mixed case + digit, different from the
bootstrap one) is set:

![Forced bootstrap password change](Screenshot-Doc/admin/install-bootstrap.png)

**Step 5 — confirm the install.** The dashboard loads empty (no
projects or executions yet — expected):

![Fresh install — empty dashboard](Screenshot-Doc/admin/install-dashboard.png)

**Step 6 — create real user accounts.** **Users** lists only the
bootstrap `Admin`; add accounts under **Administration → Settings → Users** (§12.3):

![Fresh install — user list with only the bootstrap Admin](Screenshot-Doc/admin/install-users.png)

**Step 7 — check execution infrastructure.** **Administration → Settings → Workers &
runtimes** starts with no workers/runtimes. In a complete packaged
installation the **Remote worker installers** section serves the pinned
Windows `.exe` and Linux bundle with their SHA-256s (needed for §6).
The source-tree documentation instance honestly shows the missing-asset
warning instead because the renamed 2.9.0 worker packages are build
outputs, not source files; use a complete release package for worker
onboarding.

![Fresh install — empty workers/runtime tables](Screenshot-Doc/admin/install-infrastructure.png)

**Step 8 — verify services.** **Administration → Settings → Health & services** shows
every unit active after a root install; on a `--no-service-start` or
non-root install units show `not installed` until enabled — expected,
not a fault:

![Fresh install — services status](Screenshot-Doc/admin/install-health.png)

What the installer does, in order **[verified — every step observed]**:

1. If a licence code was supplied (`TO_LICENCE_CODE` or the interactive
   prompt), validates it offline (Ed25519) against the bundled
   `release/licence_pubkey.pem` and writes `licence.json` into the
   data dir. A rejected, expired, or absent code logs a warning and
   the install continues — licensing is informational only.
2. Copies the payload (`testorchestrator/`, `wsgi.py`,
   `requirements.txt`, `release/`, `3rdparty/`, `migrations/`,
   `deploy/`, `scripts/`) plus the bundled Buildbot-worker installer
   into `packaging/windows/` — the portal serves it as a worker
   download (§6.1).
3. Creates the offline venv from the bundled Python + vendored wheels.
4. Provisions Buildbot: master, controller-local workers, `master.cfg`,
   `targets.json`, and `secrets.json` (`0600`) under the Buildbot home.
   The REST API password and controller-worker passwords are generated or
   reused there. On first portal boot the values are adopted into the
   encrypted secrets store as system-managed references, so the portal and
   master agree without the administrator copying a token manually.
5. Stages systemd units (`arktos-cryosphere-web`, `-worker`,
   `-buildbot-master`, `-buildbot-local`, `-buildbot-ssh`) under the
   config dir. With root +
   systemd and no `--no-service-start`, they are enabled and started;
   otherwise they are left for manual activation.

Other `install.sh` flags: `--dry-run` prints the plan;
`--service-user` overrides the unit user.

The same illustrative transcript is repeated here as a dev-mode
path reminder. The `/tmp/…` paths in a dev run are the operator-chosen
`--payload`/`--data`/`--config` directories; a production run normally
uses `/opt`, `/var/lib`, `/etc`. Treat the frame as a labeled example,
not as captured installer output:

![Installer transcript — licence check, payload copy, Buildbot provisioning, staged units](Screenshot-Doc/admin/install-transcript.png)

### 4.3 The `.run` self-extracting package

`arktos-cryosphere-<version>-linux-x86_64.run` wraps the same tarball; it extracts and
invokes the installer with the same options. Verify its checksum the
same way, then run it with `bash <file>.run` (or make it executable).
The payload it produces is byte-identical to the tarball's.

### 4.4 First startup and bootstrap **[verified]**

With staged units enabled the flow is automatic. For a manual/
non-systemd start (what a dev or doc install uses):

```bash
export TO_INSTANCE_DIR=/var/lib/arktos-cryosphere
export TO_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
/opt/arktos-cryosphere/venv/bin/python -m testorchestrator db-upgrade   # apply schema migrations
/opt/arktos-cryosphere/venv/bin/flask set-admin-password '<strong-password≥12>'   # headless bootstrap
/opt/arktos-cryosphere/venv/bin/waitress-serve --listen=127.0.0.1:18080 --threads=8 wsgi:app
```

- On a fresh install the first request lazily creates the bootstrap
  `Admin`/`Admin` account. Interactive bootstrap: sign in as
  `Admin`/`Admin` — the app forces a password change before anything
  else. Headless bootstrap: `flask set-admin-password` (≥12 chars)
  sets it and marks setup complete.
- `TO_SECRET_KEY` **must** be stable across processes or sessions
  invalidate on restart — put it in `web.env`.
- `toctl db-upgrade` applies pending Alembic migrations; it is
  idempotent and safe before every start/upgrade.

What a brand-new install looks like at first login is shown step by
step in §4.2 (steps 3–8): sign-in, the forced password change, the
empty dashboard, the user list with only the bootstrap `Admin`, the
empty Infrastructure page and its honest packaged-artifact boundary,
and the Health & services page.

### 4.5 Directory layout **[verified]**

| Path (default / this doc install) | What lives there — example |
|---|---|
| `--payload` `/opt/arktos-cryosphere` | The replaceable program: code, bundled runtime/wheels, `release/` (version, pubkey), and `venv/`. Example: an upgrade can replace this tree without touching your history. |
| `--data` `/var/lib/arktos-cryosphere` | The state you must not lose: `testorchestrator.db`, `certs/`, `licence.json`, `bindings/` worktrees, `imported-evidence/`, `import-staging/`, `remote-runs/`, and Buildbot runtime state. **Back this up.** |
| `--config` `/etc/arktos-cryosphere` | The service wiring: `web.env`, Buildbot `master.cfg` and `secrets.json`, plus staged systemd units. Example: change a port in `web.env`, then restart the service. |
| `data/buildbot` vs `config/buildbot` | `data/buildbot` is what happened at runtime; `config/buildbot` is how the workers are meant to start, including credentials. |

`TO_INSTANCE_DIR` points the app at the data dir; `TO_DATABASE_URI`,
`TO_CERT_DIR` overrides
individual locations.

### 4.6 Ports and network flows

| Who talks to whom | Default port, in plain words | Example | How to change it |
|---|---|---|---|
| Browser → front end (Cheroot) | the public HTTPS port people type in their browser | `https://portal.example.com` uses `443` | `--https-port`/`--http-port` at install; **Administration → Settings → Network & certificates** afterwards |
| Front end → application (Waitress) | an internal, machine-local port — users never see it | `127.0.0.1:18080` | same process; rarely changed |
| Portal → job runner REST | internal channel the portal uses to submit jobs | `http://127.0.0.1:8010` | setting `buildbot_endpoint` — **loopback only** |
| Worker → job runner | the port a worker collects jobs from | `9989` on the master host | setting `buildbot_pb_port`; per-worker password |
| Portal/worker → SSH target | the SSH port of each remote execution host | `22` | `ssh_port` on the target record |
| Worker health | a small status port on each worker | `8092` | `--worker.health-port` (`0` disables) |

Access gates (bootstrap.py): every request must arrive under a
configured host alias (403 otherwise); until setup is complete **and**
`external_enabled` is set, only loopback clients may connect; a
bootstrap session is confined to the password-change form until the
temporary credential is replaced. Set `advertised_base_url` to the
public URL before enabling external access.

### 4.7 Service management and logs

```bash
systemctl enable --now arktos-cryosphere-web arktos-cryosphere-worker \
    arktos-cryosphere-buildbot-master \
    arktos-cryosphere-buildbot-local arktos-cryosphere-buildbot-ssh
journalctl -u arktos-cryosphere-web -u arktos-cryosphere-worker \
    -u arktos-cryosphere-buildbot-master -f
```

- `arktos-cryosphere-worker` runs the dispatch loop
  (`flask worker`); without it, queued executions never dispatch.
- In-app observability: **Administration → Settings → Health & services** (per-service
  status), **Administration → Operational Logs** (application log, export,
  tail), **Administration → Audit** (recorded administrative/security events),
  **Administration → Changelog** (upgrade history).
- The **Restart services** control on Health & services uses the shared
  audited confirmation step and requires a reason of at least ten characters.
  The product refuses the request while executions are active or another
  restart is pending, dispatches only the installation-managed services through
  the platform service manager, and leaves remote workers and their executions
  untouched. Watch the same health page for the helper's writeback result.
- `toctl readiness` probes the health endpoint on the configured port.
- The **Server clock** health card compares the server clock with an
  administrator-configured plaintext NTP host or host:port. The drift alarm
  threshold defaults to 5 seconds and can be adjusted between 0.1 and 86400
  seconds; saving either value requires an audited configuration reason.
  The worker checks the source about every 15 minutes, administrators can
  run an immediate check, and the latest row reports server/source UTC
  instants, signed drift (positive means the source is ahead), round trip
  and reachability errors. Leaving the source empty deliberately disables
  monitoring and the card honestly shows **time not monitored**. A
  transition across the threshold emits a critical operational-log entry.
- The **System alarms** health card is the installation alarm centre. It
  tracks the direct audit-write failure hook and evaluates evidence for
  integrity verification failure, seal failure, an external seal destination outage beyond the configurable
  limit (default 24 hours), clock drift or anomaly, nearly full log storage,
  failing external structured-log output, archive/retention failure and
  unreviewed audit entries older than the configurable limit (default 35
  days). Active alarms also appear in a product-wide banner for
  administrators, and every raise writes a critical operational-log entry.
  Acknowledgement requires a comment and writes an audit record; a persistent
  condition re-raises after the configurable acknowledgement period (default
  24 hours), while a point-in-time occurrence stays resolved after
  acknowledgement unless later evidence occurs. **Evaluate alarms now** runs
  one detection pass, and the settings details control the acknowledgement,
  seal-outage, storage and unreviewed-age thresholds with an audited reason.
  No e-mail or new outbound channel is added. Webhook delivery uses the
  existing durable webhook outbox only for endpoints whose event list contains
  the explicit `alarm` token; project scoping does not apply to these
  installation-level alarm posts.

![Health and services](Screenshot-Doc/admin/health.png)

### 4.8 Uninstall

Stops to take, in order:

1. `systemctl disable --now arktos-cryosphere-web …` (all five units: web, worker, buildbot master, buildbot local, buildbot ssh),
   remove the unit files; stop any manually started
   Buildbot master or worker processes.
2. Remove the **payload** directory — that removes the application
   only.
3. The **data** and **config** dirs contain all state (database,
   evidence, licences, secrets key, credentials). Delete them only if
   you mean to destroy the installation's history; keep them for a
   reinstall or archive them first.

Removing the payload never deletes data; deleting data is always an
explicit separate step.

### 4.9 HTTPS frontend — Cheroot

Since 2.5.1 the HTTPS frontend is **Cheroot, served in-process** by the
`arktos-cryosphere-web` unit — there is no separate web-tier binary or
unit. **Administration → Settings → Network & certificates** manages the certificate,
private key, HTTPS listener port, and the optional HTTP→HTTPS redirect
listener:

- **Certificate changes** apply live (the running process re-reads the
  TLS material — no restart).
- **Listener changes** (ports, enable/disable) are staged through a
  `previous_good` snapshot: the new config is applied, health-checked,
  and rolled back automatically if the portal cannot bind; a restart
  prompt is shown because listener sockets only change on restart.

If the portal does not come back after a listener change, fix
`data/netconf-previous_good.json` values in **Administration → Settings → Network & certificates** or
restore the snapshot — the previous-good config is preserved
across the failed apply.


## 5. Windows installation **[verified]**

### 5.1 Windows controller

Procedure:

1. Download `arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe`
   and verify it against `SHA256SUMS.txt` (`certutil -hashfile <file>
   SHA256` on the Windows host). The installer is **unsigned** —
   SmartScreen will warn; the checksum is the trust anchor.
2. Run it elevated — interactive wizard, or silent:
   `setup.exe /S /D=C:\ArktosCryosphere /PORT=8443 /ADDR=<fqdn>`.
3. The installer stages the payload, provisions Buildbot (master +
   `to-local` + `to-ssh-dispatcher`), creates the five Scheduled
   Tasks, generates `testorchestrator.env` (secrets preserved on
   rerun), and trusts the per-install CA in the machine Root store.
4. Browse `https://<host>:<port>/` and sign in `Admin`/`Admin` — the
   forced password-change flow is identical to Linux (§4.2 steps 3–8).
   The installer also places an **Arktos Cryosphere** shortcut on the
   public desktop (opens the portal in the default browser) and
   offers a finish-page option to launch it directly.

`arktos-cryosphere-2.9.0-windows-amd64-setup-UNSIGNED.exe` installs the
complete controller on a Windows amd64 host — the same product the
Linux packages install:

- **Payload:** the Flask/Jinja2 portal with Cheroot serving HTTPS
  in-process (Waitress on loopback for internal probes), an embedded
  Python runtime, vendored dependencies, and a dedicated `buildbot-py`
  runtime carrying Buildbot 4.3.0 (master) + buildbot-worker +
  paramiko. The bundled remote-worker installer and its matching
  corresponding-source archive ship inside the payload for Admin-UI
  download.
- **State:** `%ProgramData%\Arktos Cryosphere` — `instance\`
  (database/workspace), `buildbot\` (master + worker basedirs,
  `secrets.json`, `targets.json`), `certs\` (per-install CA + leaf),
  `logs\`, `home\`. These directories are ACL-restricted to
  SYSTEM + Administrators. Uninstall retains them by default;
  `/PURGEDATA=1` (or the interactive prompt) removes them.
- **Lifecycle:** five Scheduled Tasks running as SYSTEM and starting
  at boot — `ArktosCryosphereWeb`, `ArktosCryosphereWorker`,
  `ArktosCryosphereBuildbotMaster`, `ArktosCryosphereBuildbotLocal`,
  `ArktosCryosphereBuildbotSSH`. `stop_to.cmd` beside the data dir is
  the supported stop (it reaps orphaned children, which `schtasks
  /End` alone does not).
- **Ports:** HTTPS `:8443` (`/PORT=` overrides at install),
  HTTP redirect `:8080`, Buildbot REST `127.0.0.1:8010` (loopback),
  PB `:9989` for worker attachment.
- **HTTPS trust:** the portal generates a per-install CA on first
  boot; the installer adds `certs\local-ca.pem` to the machine Root
  store so browsers accept `https://<host>:<port>` without warnings.
  If that step fails the installer writes
  `CERT-TRUST-NOT-INSTALLED.txt` with the manual `certutil` command —
  the application runs normally either way.
- **Config:** `%ProgramData%\Arktos Cryosphere\testorchestrator.env`
  carries the generated `TO_*` wiring (paths, ports, Buildbot
  endpoints); `TO_SECRET_KEY`/`TO_INSTALL_ID` are generated once and
  preserved on reinstall.
- **Buildbot provisioning** runs at install time and preserves
  `secrets.json` credentials on rerun — worker passwords and the REST
  credential never diverge from the portal's secret store.
- **Options:** `setup.exe /S /D=C:\Path\To\Install` (silent),
  `/PORT=<n>`, `/ADDR=<name>`; uninstall retains data by default,
  `/PURGEDATA=1` removes it.
- KRE is **not** shipped — install and license Katalon Runtime Engine
  separately, then register it under Administration → Settings → Workers & runtimes.

**Status:** verified on a real Windows host — install, Scheduled
Tasks, provisioning, first login, and finish-page browser launch
all pass (owner-run).

### 5.2 Windows execution hosts

A Windows host can instead join an existing installation as an
execution target only — no controller needed on it:

- The bundled `Arktos-Cryosphere-Buildbot-Worker-Setup-
  <ver>-UNSIGNED.exe` installs the Buildbot worker on a Windows amd64
  host: offline, self-contained (embedded Python + dependencies), no
  preinstalled Python and no KRE/licence required.
- Download it from the installed portal — **Administration → Settings → Workers & runtimes**
  shows the installer and its matching corresponding-source archive
  side by side, each with its SHA-256. Verify the checksum before
  running; the installer is **unsigned**, so SmartScreen will warn.
- The worker authenticates to the controller over outbound PB :9989
  with a per-worker password issued in the Admin UI — no inbound
  portal port on the worker host.
- Full install/register/rotate/uninstall procedure: §6.1.

## 6. Execution targets — installation and operation

All execution targets are managed in **Administration → Settings → Workers & runtimes →
Execution targets** — add, edit, test, enable, disable, drain, and
remove without controller files, commands, or restarts. Three types:

| Type | What it is, in plain words | Where the job runs — example |
|---|---|---|
| `local` | The worker built into the controller itself (`to-local`). | On the portal host — useful for small or trusted jobs. |
| `buildbot-worker` | A Windows or Linux machine with the worker installer on it. It connects outward to the controller over PB. | On that remote machine — for example the Windows QA PC in the test lab. |
| `ssh` | A host the controller reaches over SSH/SFTP. No Arktos Cryosphere worker is installed there. | On the SSH host — for example a Linux machine that already has KRE installed. |

Remote workers dial **outbound** to the controller's Buildbot PB
listener — nothing needs to be reachable *inbound* on the worker
host, but the **controller must accept inbound TCP 9989**. The
Windows controller installer adds firewall rules for it (and for
the portal ports) automatically; on a Linux controller behind
`ufw`/`firewalld` open it yourself, e.g. `sudo ufw allow 9989/tcp`.
If a worker installs cleanly but the target stays at `Awaiting
registration`, a blocked 9989 is the first thing to check.

In a complete packaged installation, the **Remote worker installers**
table at the bottom of the page serves both offline worker packages —
the Windows `.exe` and the Linux bundle — each with its pinned Buildbot
version and SHA-256. The source-tree capture below shows the same
infrastructure page without those build artifacts; the missing-asset
warning is deliberate and prevents a source checkout from masquerading
as a complete release package:

![Infrastructure — empty worker and runtime tables](Screenshot-Doc/admin/install-infrastructure.png)

Disabling or removing a target never silently redirects its queued or
running work to another target — pinned runs fail visibly.

### 6.1 Windows Buildbot worker

1. In **Administration → Settings → Workers & runtimes**, click **Download Windows worker
   installer** — the portal serves the exact bundled
   `Arktos-Cryosphere-Buildbot-Worker-Setup-<ver>-UNSIGNED.exe` and
   shows its version and SHA-256; verify the checksum after download.
   (The installer is **unsigned** — Windows SmartScreen will warn.)
2. **Add execution target** → type *Buildbot worker* and declare
   `windows/amd64` (or the correct Windows architecture) in OS/arch. The
   credential page shows the generated worker name and one-time password
   once — record both; the password is stored encrypted and cannot be
   retrieved again.
3. On the Windows host run the installer (offline — no preinstalled
   Python needed; it does not install the controller and bundles no
   KRE/licence). Its configuration page asks for three values:
   - **Controller Buildbot PB endpoint** — the hostname or IP of the
     controller machine plus port `9989` (e.g.
     `arktos-cryosphere.local:9989`). This is *not* the `https://`
     portal URL — the worker dials outbound to the Buildbot master's
     PB listener, not to the web portal.
   - **Worker name** and **one-time password** — the pair generated
     by step 2.
   The installer registers a Scheduled Task
   (`ArktosCryosphereBuildbotWorker`), starts it immediately, and
   adds a Startup-folder shortcut that shows a notification-area
   (tray) icon at user logon — right-click offers **Start** /
   **Stop** / **Quit** (Quit only closes the icon; the worker keeps
   running under its Scheduled Task). The icon carries a small
   status dot at its bottom-right corner: **green** when the
   installation's worker process is alive across the session boundary
   (the tray uses system-wide process evidence first — this says
   nothing about master connectivity), **red** when it is not, and
   red with a "status check failed" note only when neither that
   process inventory nor the fallback Scheduled Task query can be
   read. The tooltip and the first menu line spell out
   "Running" / "Not running", so colour is never the only cue. The
   indicator refreshes every two seconds while the tray is open.
4. The target shows `Awaiting registration` until the worker connects
   over PB :9989, then lists discovered runners/runtimes. Install
   output is logged to
   `%ProgramData%\Arktos Cryosphere\buildbot-worker\setup-worker.log`.
5. Reinstall over an existing install preserves worker identity (no
   duplicate target); uninstall removes the Scheduled Task, the tray
   autostart shortcut, and does not touch KRE or unrelated files.

   ![Remote worker installers section in the source-tree documentation instance](Screenshot-Doc/admin/worker-installers.png)

   *In a complete release package this section lists the bundled offline
   installers and every row ships its SHA-256. The current source-tree
   capture shows the explicit missing-package warning because renamed
   worker installer binaries are generated release artifacts, not files
   present in the documentation checkout.*

### 6.2 Native Linux Buildbot worker

1. Fetch `Arktos-Cryosphere-Buildbot-Worker-<ver>-linux-x86_64.tar.gz`
   from **Administration → Settings → Workers & runtimes → Remote worker installers** (the
   same row block as the Windows `.exe`, shown with its SHA-256 —
   verify before running). The bundle is fully offline:
   `install_linux_worker.sh` + `bb-wheels/` (pinned
   buildbot-worker closure for python 3.10–3.12) + `get-pip.py`
   (ensurepip fallback). No PyPI access is needed on the worker host.
2. Create the target record (**Add execution target** → *Buildbot worker*,
   with OS/arch such as `linux/amd64`) and record the generated worker
   name + one-time password.
3. Extract on the worker host and run:
   `sudo ./install_linux_worker.sh --master <portal-host>:9989
   --name <worker> --passwd-file <file> [--user to-worker]
   [--home /opt/to-buildbot-worker] [--data /var/lib/to-buildbot-worker]`.
   It creates a dedicated `to-worker` system account, a venv from the
   host python3 (≥3.10; `--online` is available only if you choose to
   use PyPI instead of the bundled wheels), installs the pinned
   buildbot-worker, writes `to-buildbot-worker.service`, and starts it
   — the worker registers outbound; no inbound portal port needed.
4. Uninstall: `systemctl disable --now to-buildbot-worker`, remove the
   unit, and delete `$HOME`/`$DATA` explicitly — workspaces are never
   removed implicitly.
5. Registration, credentials, runner discovery, and capacity are then
   managed from the Admin UI (rotate the secret with **Issue
   password**; drain before maintenance).

   ![Add execution target — Buildbot worker type selected](Screenshot-Doc/admin/runner-new-worker.png)

   *The **Add execution target** form with **Buildbot worker**
   selected — name, target type, OS/arch, workspace root, slot count.*

   *The generated per-worker password appears **once** on the dedicated
   credential page after **Manage ▾ → Issue password** — copy it into the
   installer immediately; it is stored only encrypted and is never placed in
   browser session flash storage.*

   ![install_linux_worker.sh --help output](Screenshot-Doc/admin/worker-install-help.png)

   *The offline installer is self-documenting — `--help` prints the
   usage, every flag, and the uninstall steps.*

### 6.3 Agentless Linux SSH target

The remote host needs **only** `sshd` and the test runtime — no
installed worker, agent, or listener. The controller-side
`to-ssh-dispatcher` worker (bundled `paramiko`) does exec over SSH and
artifact collection over SFTP.

1. **Add target** → *Agentless Linux SSH*. Fields: display name, host,
   port (default `22`), SSH username, credential (a SecretRef — use a
   restricted, dedicated account and an isolated run directory),
   remote working directory, runner/runtime paths, per-host
   concurrency.
2. First connection pins the host-key fingerprint — **Approve host
   key** in the UI after verifying it out-of-band. Later key changes
   are rejected until an administrator re-verifies.
3. **Test SSH Connection** runs staged checks — reachability →
   host-key → authentication → workdir permissions → SFTP → runner
   prerequisites — and reports which stage failed without revealing
   secrets. Saving or testing never installs software or launches a
   test.
4. Dispatch honours the runner specification (never a free-form
   command). Disconnects reattach to the same remote run — logs and
   exit status are recovered without relaunching. Cancellation is
   reported `CANCELED` only after the remote process tree is confirmed
   dead; otherwise the UI shows cancellation could not be confirmed.

### 6.4 Register a KRE installation on a target

**Register existing KRE installation** binds a runtime to a target
(see §12.2). For remote runtimes select the target in the runner
picker — the executable path is verified *on that host*, never on the
controller.

### 6.5 Worker authentication and secrets

Every remote worker authenticates with a per-worker PB password; SSH
targets authenticate with a stored key/password credential. Both are
kept as SecretRefs in the encrypted secret store — never in runner
rows, logs, build properties, or exported configuration. Rotating or
replacing a stored secret never reveals the current value.

### 6.6 Node.js browser runtimes (Playwright / Cypress)

Register **Playwright Test** or **Cypress** as a runtime kind on any
Buildbot worker (Windows/Linux) or agentless Linux SSH target. Runs
stage the project under `build/src` and invoke
`npx playwright test --reporter=junit` or `npx cypress run` —
results upload through the same Reports/ pipeline and normalize
into TestResult rows. Cypress emits per-spec `junit-[hash].xml`
files so later specs cannot overwrite earlier reports.

**Prerequisites on the target host** (pre-provisioned — nothing is
bundled into the packages or worker installer):

- Node.js (and `npx` on PATH, or set the runtime's executable path)
- the project's Playwright/Cypress dependencies
- the required browsers and system dependencies — for Playwright
  `npx playwright install --with-deps` once per host
- a writable remote workspace (SSH targets)
- the target's service/SSH account must be able to launch Node.js
  and the browser and write results

The framework can be a project dependency — no global install, no
separate Playwright/Cypress agent. On SSH targets nothing is
installed on the host beyond those prerequisites; the controller's
dispatcher reaches it over SSH and retrieves results over SFTP.

**Connectivity is not reachability.** A connected worker or a
working SSH session proves only that the *target* is reachable —
not that the browser on that host can reach the application under
test. Use **Check runner readiness** on the Infrastructure page:
it runs a probe on the same target, account and transport the real
run uses, and reports Node.js/framework/browser versions and —
when an application URL is supplied — whether the browser can reach
it. Readiness installs nothing, runs no tests, and never echoes
secrets; results persist on the runtime row (Playwright and Cypress
are checked separately — a host can be ready for one and not the
other). Typical failures and where to fix them:

| Symptom | Where to fix |
| --- | --- |
| `node`/`npx` missing | Install Node.js on the **target** host |
| framework version "not detected" | Add `playwright`/`cypress` to the project deps on the target |
| browser launch fails | `npx playwright install` / verify browser on the target |
| `app_url UNREACHABLE` | Network/firewall between target host and the app under test |
| SFTP errors (SSH targets) | Enable the SFTP subsystem and a writable workdir on the host |

Browsers are validated against each framework's supported set —
Playwright: `chromium`, `firefox`, `webkit`; Cypress: `chrome`,
`firefox`, `edge`, `electron`, `chromium`. An unsupported value
fails the launch rather than being substituted.


### 6.7 Robot Framework runtime

Register **Robot Framework** as a runtime kind (`robot`) on any
Buildbot worker (Windows/Linux) or agentless Linux SSH target.
Configure the runtime's **executable path** as the target's Python
interpreter — a venv `bin/python` (POSIX) or `Scripts\python.exe`
(Windows) is the recommended form. Execution is pure argv
(`python -m robot`): no Bash, no PATH, no activation scripts, and
paths containing spaces are safe. Runs stage the project under
`build/src` and produce `Reports/junit.xml` (shared normalizer)
plus native `output.xml`, `log.html`, `report.html` and the console
log — all uploaded as artifacts on pass *and* fail.

**Prerequisites:** Robot Framework and the project's required
Python libraries must be installed in the selected target's Python
environment. Any required browsers, drivers, or external tools must
also be available to the execution account. Tests run on the
target, which must be able to reach the system under test and write
reports and artifacts. No separate Robot Framework agent is
required. There is no portal browser selector for Robot — browser
configuration belongs to the Robot project and its libraries.

Run forms expose a project-relative suite file or directory plus
optional `--test`, `--suite`, `--include`/`--exclude` tag fields.
Robot exit codes classify explicitly: 1–249 is the failed-test
count, 250–252 are usage/data/configuration problems, 253 is
interruption, 255 internal — an invalid invocation is never shown
as ordinary test failures, and a missing `junit.xml` can never
pass as a zero-test run. Suite-level parallelism uses Pabot
(`--processes=N`) when the optional dependency probed
`opt_pabot=ok` on the target. Custom listeners and keyword-level
browsing are out of scope for the current adapter.

**Check runner readiness** probes — under the real execution
account — the configured interpreter, Robot version, configured
required-library imports, workspace write access, and application
reachability (external tools when configured). Checks that cannot
run report as *not checked*; nothing is installed and no tests run.

**Interruption and recovery differ by transport and by what was
lost.** On agentless SSH targets the remote run is detached
(`run.sh`/`run.pid`): losing the SSH *session* mid-run lets the
dispatcher reconnect, reattach to the same run, and collect its
results — the CLI was launched exactly once in the tested scenario
(bb:259). A Buildbot **master restart** aborts worker-side runs
instead: the in-flight build is cancelled, the worker kills the
running CLI, and the run is not resumed or automatically relaunched
— partial artifacts are retained and the run requires resubmission
(tested: bb:279, one launch). A master restart also cancels any
in-flight SSH *dispatch step*; in that case the detached remote run
may complete unobserved and its results are abandoned (bb:278 —
verified leaving only leftover files, no active process). Plan long
browser runs accordingly and keep the master reachable during
executions.

### 6.8 pytest runtime

Register **pytest** as a runtime kind (`pytest`) on any Buildbot
worker (Windows/Linux) or agentless Linux SSH target — the same
transport contract as Robot. Configure the runtime's **executable
path** as the target's Python interpreter (`venv/bin/python` on
POSIX, `Scripts\python.exe` on Windows); execution is pure argv
(`python -m pytest`), so there is no Bash, PATH, or activation
dependency and paths containing spaces are safe. Runs stage the
project under `build/src` and invoke
`python -m pytest --junitxml Reports/junit.xml -q`; the JUnit
report feeds the shared normalizer while console output and
project evidence upload as artifacts on pass *and* fail.

**Prerequisites:** pytest and the test project's Python
dependencies must be installed in the selected target's Python
environment (a project venv is the recommended form), and the
execution account must be able to write the workspace and reach
the system under test. `pytest-xdist` is optional: when the
readiness probe finds it on the target, the run form's parallel
mode can add `-n=N`; without it, parallel dispatch is rejected
up front rather than silently sequential.

Run forms expose `-k` (keyword expression) and `-m` (marker
expression) fields. There is no portal browser selector for
pytest — browsers or drivers belong to the test project and its
fixtures, exactly as with Robot. A missing `junit.xml` can never
pass as a zero-test run.

**Check runner readiness** probes — under the real execution
account — the configured interpreter, pytest version, xdist
availability, workspace write access, and application
reachability (when configured). See §12.6 for the full
step-by-step.

### 6.9 KRE licensing

**Who does what.** Arktos Cryosphere does not license, activate or
validate KRE. Katalon does that, and the licence belongs to your
Katalon organization account. The adapter is *connect-only*: it
registers an existing KRE installation and invokes it — it never
installs, downloads, upgrades or licenses KRE
(`testorchestrator/adapters/kre.py`).

**KRE's side** (per Katalon's documentation — see links): with
online activation, KRE authenticates with a Katalon API key and
checks the licence each time it starts; a licence allows one
active session at a time, so the KRE machine needs outbound HTTPS
on port 443 to Katalon.
[Activate Licenses — Katalon Docs](https://docs.katalon.com/katalon-studio/get-started/activate-licenses) ·
[Katalon Runtime Engine](https://katalon.com/katalon-runtime-engine) ·
[KRE won't activate with my API key (forum)](https://forum.katalon.com/t/katalon-runtime-engine-kre-wont-activate-with-my-api-key/195385)

**Arktos Cryosphere's side.**

- **Supported setup (all topologies):** store the KRE API key as a
  `runtime`-kind secret under **Administration → Settings → Credentials**, then select it as
  the runtime's **Credential reference**. The value is held encrypted
  in the secrets store, is never displayed back, and never travels in
  Buildbot properties, run specs, logs, argv (except KRE's own
  invocation — see the residual-risk note), reports, or exports.
- **How the key reaches the target:** per execution the portal
  resolves the reference into a per-run `0600` staging file and
  delivers it over the transport already in use — Buildbot
  `FileDownload` as `.to_kre_cred` at the build root on remote PB
  workers (a step-removed path from the exec workdir), SFTP as
  `run.cred` inside the per-run workdir on SSH targets, and a direct
  staged file on controller-local workers. Each delivery is isolated
  per execution id, outside the source archive and artifact
  collection, and removed by the cleanup path on success, failure,
  timeout, and cancel — the SSH kill batch wipes it even when the
  remote process group is being terminated. Nothing needs to be
  copied to a worker or SSH host by hand, and replacing a disposable
  worker requires no credential re-provisioning.
- **How it reaches KRE:** the run argv invokes a target-native
  launcher staged per execution — `kre_cred_exec.sh` under `sh`
  (POSIX) or `.to_kre_cred_exec.ps1` under `powershell -File`
  (Windows) — so no helper-specific Python is required on any
  target. The launcher validates the file (regular non-symlink file,
  owner-only, no group/other bits, narrowly-shaped token), rejects a
  pre-supplied `-apiKey` (exactly one credential source), starts KRE
  with `-apiKey=<value>` in the child's argv — the only mechanism
  KRE offers — and byte-scrubs the value out of the child's merged
  output before step capture or portal collection can see it. On
  POSIX, KRE shares the launcher's process group so Buildbot's step
  kill and the SSH group kill both terminate the whole engine tree
  (and a pid-directed signal kills the tree recursively); on
  Windows a kill-on-close Job Object plus `taskkill /T` removes it.
  The staged launcher's sha256 is recorded per run as provenance.
  `run_invocation` additionally scrubs a `user:pass@` embedded in a
  remote WebDriver URL the same way.
- **Legacy mode:** the runtime's `credential_file` field — an
  operator-placed `0600` file on the target — remains supported for
  compatibility. It is no longer required on any topology; prefer
  `credential_ref`, which needs no manual file placement and
  survives worker replacement.
- **Concurrency rule:** per execution target,
  `capacity_limit = min(max_slots, license_slots)` — the declared
  hardware slots and the **License slots** field set on the runner
  in Administration → Settings → Workers & runtimes. A floating KRE licence is consumed
  per concurrent session, so dispatch never exceeds the declared
  seat count *on that runner*. This is per-runner: there is no
  cross-machine licence pool and no global seat ledger.
- **Failure handling:** failures classify by actual cause — a real
  KRE activation/licence rejection is `error_kind='license'`; the
  credential helper's own failures (missing credential file, missing
  KRE executable, bad file mode — its `kre_cred_exec:` messages) are
  `error_kind='config'`, never a licence verdict, because the licence
  was never reached; missing helper/interpreter or staging problems
  are `infrastructure`; KRE project/suite complaints ("Test suite
  '…' not found", "cannot find project") are `config`; timeouts and
  kills are `infrastructure`. The run reports as a normal **failure**
  with that kind recorded. Arktos Cryosphere shows it; it does not
  retry around it and cannot repair the Katalon side.

**Licensing modes.** A KRE runtime declares a
**Licensing mode** — `online` (default; everything above applies),
`offline`, or `private`:

- **offline** needs no API key. KRE verifies machine-bound `.lic`
  files under the *execution account's* `~/.katalon/license`
  (Linux `/home/<u>/`, Windows `%USERPROFILE%`) on every run —
  remember the account matters: Katalon's machine ID binds to the
  OS user (a Windows worker running as SYSTEM has a different
  machine ID than an interactive admin). Two provisioning options:
  - **Managed:** store each genuine Katalon-issued `.lic` file's
    contents as a `license`-kind secret, list the names in the
    runtime's **Offline license secrets** field. Per run, TO
    delivers a restricted pack and installs each file as
    `to-<sha>.lic` `0600` — we only ever write `to-*` names (your
    own `.lic` files are never overwritten or removed), record them
    in a `.to_managed` ledger, and they persist across runs. Scope
    grants apply to license secrets exactly like runtime secrets.
    One `.lic` = one concurrent offline session: n parallel runs
    need n license secrets listed.
  - **Operator-provisioned:** leave the list empty and place the
    `.lic` files on the target yourself. The readiness probe
    reports what is actually present (`license_dir`,
    `license_files`, `exec_user`) without attempting activation.
- **private** is online activation against your own license server:
  credential required plus the **Private license server URL** field,
  emitted as `-serverUrl=<url>` (KRE v8.3.5+). An empty URL fails
  config — it never silently falls back to the public service.
- **Katalon organization ID** is optional for online/private mode and
  required when the licence is assigned to a specific Katalon
  organization. Enter the numeric organization ID in the runtime;
  Arktos Cryosphere emits it as `-orgID=<id>`. It is configuration,
  not a secret.
- **No hybrid execution mode:** a runtime uses exactly one
  mechanism; hybrid *deployments* run online- and
  offline-configured runtimes side by side. Delivery failures carry
  `to_license:` markers (transport/permissions → `infrastructure`,
  content/ownership → `config`); KRE's own offline verdict ("no
  Katalon Runtime Engine … license available") classifies
  `license`. Design detail: `docs/kre-licensing-modes.md`.

**Separate from Arktos Cryosphere's own licence.** The
Arktos Cryosphere licence is an offline Ed25519-signed code checked
against `release/licence_pubkey.pem` (§12.4) — informational only,
and unrelated to the Katalon licence.

**Process-list exposure (residual risk).** The only confirmed
mechanism KRE offers for the activation key is the command line,
so the key is visible in the child's argv to **any local user on
the runner host** for the process lifetime — this is broader than
the service account itself:

- **Linux:** `/proc/<pid>/cmdline` is world-readable
  (`-r--r--r--`) — every local account, not just same-UID, can
  read it unless `/proc` is mounted with `hidepid=1` (hides other
  users' `/proc/<pid>` entries) or `hidepid=2` (also hides them
  from `/proc` listings; recommended). Note `/proc/<pid>/environ`
  is owner-only — an environment-variable channel is strictly
  safer than argv on Linux.
- **Windows:** command lines are likewise enumerable by local
  users (WMI `Win32_Process.CommandLine`, `Get-CimInstance`,
  Process Explorer/`tasklist /v`) — there is no per-user argv
  hiding; a process argument is not a secret channel.
- **macOS:** `ps`/sysctl exposes argv to other local users as
  well; treat argv as public on every supported OS.

It never lands in logs, artifacts, audit or exports (redaction
above) — the exposure is limited to live local process inspection.
The code already supports injecting an environment variable
(`env_extra`), so if Katalon documents a non-argv mechanism for
your KRE version it should be adopted — on Linux env is strictly
safer than argv.
Recommended host hygiene on every runner:

- run the worker under a **dedicated service account** — keeps
  KRE's argv inside one account's process set;
- **no shared interactive users** on runner hosts — any local
  login can read the argv while KRE runs;
- on Linux mount `/proc` with **`hidepid=2`** where possible —
  the only mechanism that actually hides other users' argv;
- **rotate the API key** on a schedule and immediately when an
  owner leaves or a host is retired.

**Administrator checklist.**

- API key is valid and belongs to the organization that owns the
  licence (use a placeholder such as `<KATALON-API-KEY>` in
  runbooks — never a real key).
- The runner can reach Katalon on outbound 443, including through
  any configured proxy.
- **License slots** on each KRE runner does not exceed the
  licensed concurrent sessions.
- Treat the key as a secret: keep it out of logs, exports,
  screenshots and tickets. The dispatch layer redacts it from
  captured output, but a key pasted into suite scripts or bug
  reports is outside that protection.
- Rotate keys when their owner leaves.

**Troubleshooting order** (see also §10): if a run fails at
activation, check the KRE log, then the key, then the network
(outbound 443 / proxy), then the organization ID — then whether
another machine is consuming the same licence's session.
Arktos Cryosphere cannot repair a revoked or expired key, a blocked
network, or a licence in use elsewhere.


## 7. Security and administration

### 7.1 Users and roles **[verified]**

**Administration → Settings → Users**: the full-width user directory
shows identity, role, status, display time zone and project access in
aligned columns. Use the page toolbar to create users with role Admin /
Test Manager / Tester / PO and a temporary password (≥12 chars, must be
replaced at first sign-in), or to import accounts from a connected SCIM
directory. Creation and password reset use the shared audited confirmation
step with a reason of at least ten characters. Row actions reset passwords
or open the Manage disclosure for
deactivation, deletion and lawful-erasure pseudonymisation. Passwords are
argon2-hashed; a session-version counter invalidates sessions on
credential change.

![User administration](Screenshot-Doc/admin/users.png)

### 7.1a Project access (membership)

Authorization is **role AND membership**: a non-Administrator sees
and may act only inside explicitly assigned projects. Administrators
reach every project through the role — no assignment exists (or is
needed) for them.

- New non-Administrator users start with **no projects** (the Users
  page flags `none — needs assignment`); new projects are likewise
  unavailable to non-administrators until assigned.
- Manage assignments from either side of the same list:
  **Administration → Settings → Users → user → Edit (Project access)** with search,
  select-all/clear, and the user's role displayed; or
  **Project → Access** with the inverse user/role matrix.
- Membership **never grants capabilities beyond the role** — a
  Tester with project access still cannot reach admin surfaces.
- Changes take effect on the user's **next protected request** —
  live sessions and API tokens included; already-running tests are
  not killed. Pending (queued-but-unlaunched) work is rechecked at
  the dispatch boundary: if the submitter lost membership, was
  deactivated, or the API token was revoked, the execution fails
  with `error_kind=access` and an audit row instead of launching.
- **Schedules created by a user keep that user's identity**: once
  their membership is removed, pending scheduled runs block at
  dispatch the same way — they never become anonymous system jobs.
  An Administrator can re-own or disable the schedule.
- User-owned API tokens cannot exceed the owner's *current* role and
  membership: a `run`-scope token minted by a Tester keeps working
  only while that Tester is active and assigned; the effective
  project list is the token's scope ∩ the owner's assignments,
  evaluated per request.
- Every grant/revoke is audited (`user.project_access`) with actor,
  affected user, and before/after assignment lists. Assignments are
  part of the database and therefore included in backup/restore.
- **Upgrade note**: users with an explicit prior project list keep
  it; users who previously had unrestricted (empty) scope see an
  empty scope after upgrade until an Administrator assigns
  projects — nothing is silently re-granted.

### 7.1a Roles in detail

| Role | Label in the UI | What they can do — example |
|---|---|---|
| `admin` | Admin | Everything, including users, secrets, runtimes, and system settings. Example: add a worker or reset a password. |
| `test_manager` | Test Manager | Manage projects, plans, suites, and schedules; run tests; set `deps_prepare`. They cannot administer users, secrets, or system settings. Example: create a nightly regression schedule. |
| `tester` | Tester | Run tests, view results, and manage their own assignments. Example: start a suite and read its report. |
| `po` | PO (product owner) | Mostly read-only project visibility, reports, and evidence. Example: check whether release coverage is green. |

All four roles may open the About page. Role checks are enforced
server-side on every request — hiding a button in the UI is never
the enforcement. The check reads the role from the authenticated
session, never from a form field or a parameter, so crafted input
cannot bypass it. Every administrative mutation writes an audit
event (who, what, when).

Operational rules: users are never hard-deleted while they own
history — deactivate instead, preserving the audit trail. There is
no self-service password reset (no mail integration); an admin
performs resets. Every person must have their own account —
the audit trail is only meaningful when actions map to individuals.

### 7.2 Secrets **[verified]**

**Administration → Settings → Credentials** stores user-supplied `git`
(HTTPS token / SSH key) and `runtime` (KRE licence / invocation secret)
values, plus system-managed Buildbot orchestration and per-worker PB
passwords. Values are encrypted at rest with a key held *outside* the
database (`secret.key` in the instance dir — protect and back it up),
are never re-displayed, never logged, and never exported; bindings,
runtimes and runners reference them by name only. System-managed rows
are provisioned by the platform and protected from manual deletion.
Non-system credentials additionally carry authorization-scope grants:
a grant may restrict use by project, runtime and runner, and dispatch
checks the grant before credential material is delivered.

![Credentials — names only, values never shown](Screenshot-Doc/admin/secrets.png)

### 7.3 Worker authentication

Buildbot uses two distinct credential families; neither is an interactive
user password:

1. **Controller API credential.** The portal authenticates to the
   loopback-only Buildbot REST API with the system-managed credential
   referenced by the persisted `buildbot_credential_ref` setting. The
   resolved value exists only in the encrypted secrets store and the
   master's protected `secrets.json`; it is not shown in the UI.
2. **Per-worker PB password.** Every remote Buildbot-worker target has a
   deterministic worker name and its own password reference. Create the
   target first, then use **Issue password** under Manage. The plaintext
   password is shown once; copy it into the worker installer or worker
   configuration immediately. Reissuing generates a new password, updates
   the master configuration, and makes the old password unusable after
   the reconfiguration is applied.

SSH targets do not use a Buildbot password on the remote host. They use
the SSH private-key credential reference configured on the target, plus
the administrator-pinned host-key fingerprint. Host-key approval is a
separate deliberate step after **Test connection** displays the key.

![Infrastructure target rows and credential state](Screenshot-Doc/admin/infrastructure.png)

### 7.4 File permissions and TLS

- The installer writes `credentials`, `server.yaml`, `licence.json`,
  `secret.key`, and certs with owner-only modes (0600/0700 dirs) —
  keep them that way; the units run as a dedicated `arktos-cryosphere`
  user with `ProtectSystem=strict` and explicit `ReadWritePaths`.
- TLS terminates in Cheroot using certs under `data/certs` (or
  `TO_CERT_DIR`); **Administration → Settings → Network & certificates** can generate or
  import a certificate; listener changes use staged apply +
  rollback. The Waitress app binds loopback only — it is never meant
  to face the network directly.
- The generated local CA and leaf are issued as
  "Arktos Cryosphere Local CA" / "Arktos Cryosphere". Installations created before the
  2.9.0 rename keep their existing "TestOrchestrator"-named
  certificate — it remains fully valid (the name of a private local
  CA is cosmetic; trust comes from importing the CA certificate, not
  from its name). Nothing breaks and nothing is regenerated behind
  your back: the identity rolls over to the new name the next time
  you deliberately regenerate or replace the certificate in
  **Network & certificates**.

![Network & certificates](Screenshot-Doc/admin/network.png)

### 7.5 Logging and sensitive data

Application logs (Administration → Operational Logs) avoid secrets by
construction — credential values are redacted **before persistence**,
so local rows, CSV exports and the optional structured output share
the same redaction (passwords, tokens, API keys, private/signing/
licence keys, client secrets, credentials, authorization/cookie/
bearer values). Audit events record administrative actions (logins,
config changes, deletions) without payloads.

**Structured audit records and mandatory reasons (2.9.0)** — every new
audit row carries a gap-free sequence number, UTC time, stable actor id
with a display-identity snapshot, a fixed event-catalogue code, object and
project correlation, outcome/source, and request/session or API-token
identifiers. Changed-field values are retained without truncation; oversize
values are linked by hash and secret-shaped values are redacted before
persistence. The audit page and CSV export visibly mark pre-upgrade rows as
**legacy, pre-chain**; those rows are preserved unchanged. Audit rows are
read-only through the product interfaces, and opening or exporting the audit
trail is itself audited.

Deletions, result corrections, workflow status changes, role and membership
changes, module switches, configuration changes, retention actions, baseline
deletion and administrator overrides require a reason of at least ten
characters. Browser actions collect the reason in a shared confirmation step
that explains the consequence and supports keyboard cancellation; without
JavaScript a no-script inline form of the same fields remains available, and
server-side validation remains authoritative. Alarm
acknowledgement comments use the same deliberate confirmation pattern.
**Administration → Settings → Audit settings** shows the fixed
catalogue and lets an administrator require reasons for additional events;
fixed baseline entries cannot be removed. Users who already appear in the
audit trail are deactivated rather than hard-deleted. A lawful-erasure
pseudonymisation action is available for those users and is itself audited;
the same administrator-only operation is exposed as
`POST /tm/api/v1/users/{user_id}/pseudonymise` with a mandatory reason.
Audit rows made through legacy automation API or ingestion tokens retain
the token id and, where the token has a user owner, the owning individual's
stable actor id in addition to the token label.

**Tamper-evident audit integrity chain (2.9.0)** — migration writes a
documented `audit.chain_started` record that seals the complete pre-chain
legacy range with a SHA-256 content hash. Every subsequent audit record
carries a SHA-256 hash over its canonical content plus the preceding record's
hash; the hash uses stable identifiers and event content, not display names,
so lawful-erasure pseudonymisation does not rewrite or invalidate history.
The canonical format version is embedded in the starting record and must not
be changed in-place.

Seals are written daily and on demand from **Administration → Settings →
Audit settings**. A seal records the last chained sequence number, chain-tip
hash, UTC timestamp and covered record count. It is always persisted in the
database. Administrators can additionally configure an absolute JSON-lines
file path in the **External seal anchoring** card; each seal is appended with
an fsync and mode-0600 permissions where the operating system supports them.
Put that file on independent storage with object-lock, immutability or
equivalent organisational control when wholesale-replacement detection is
required. The product setting implements the separate-file anchor type; it
does not itself claim an object-storage or external-log-receiver integration.
Leaving the path empty is supported but explicitly shown as **external
anchoring not configured** on the health page, because database-only evidence
cannot detect wholesale replacement of the chain.

The verification engine recomputes the chain and validates database and
external seals daily, on demand, and automatically after restore and upgrade.
On-demand verification is started in the background from Audit settings,
from **Test Management → Audit reviews** for authorised reviewers, or through
the REST API. Scheduled, restore and upgrade verification is performed by the
background worker rather than blocking interactive users. A completed report
states either `verified` or the exact first failing sequence number and the
failure nature (`changed content`, `missing record`, `broken link` or `seal
mismatch`); failures also write a critical operational-log alarm condition.
The audit event created for a seal or verification necessarily belongs to the
next chain segment rather than the seal/verification being written.

SQLite databases use triggers that reject update and delete operations on the
audit evidence tables. PostgreSQL migrations install equivalent triggers and
also issue the nominal `PUBLIC` revocation; deployments must still operate
the application with least-privilege database roles that have no audit-table
UPDATE/DELETE grants, because ownership and role layout are customer-specific
and PostgreSQL owners/superusers cannot be made tamper-proof by application
SQL alone. Lawful-erasure pseudonymisation is the only permitted identity
update and is limited to the separate display-snapshot columns; audit events,
linked oversize values, seals and verification reports are immutable.

Audit CSV/JSON/PDF exports state the integrity status current at generation
time. CSV and JSON machine-readable exports include metadata outside the row
payload; the PDF repeats host system name, stable installation instance
identity, product/version, exact filters, generator, generation time and
integrity status in the header and uses a canonical fixed-width SHA-256
footer. Because a file cannot contain the hash of its own
final bytes, the printed PDF hash is calculated over the deterministic file
with that fixed-width digest zero-filled; the footer explains the offline
verification procedure. The completion audit event records the exported
file's canonical SHA-256 hash. Inline and background exports follow the same
rule; the exported rows themselves remain a bounded snapshot and do not
include the completion event written after the file is produced.

**Periodic audit review (2.9.0)** — Administrators and Test Managers can open
a scoped review from **Test Management → Audit reviews**. A review scope uses a
start/end instant and may be narrowed by project, plan, build or event
category; critical-only review uses configurable critical-event groups such
as deletions, role changes, result corrections, failed sign-ins, exports,
restores and retention actions. Entries are
reviewed in time order with stable sequence, chain linkage, actor identity
and object context. Reviewers can flag rows as auditable exceptions with an
owner and mandatory comment. Completion requires an immutable electronic
signature and an explicit result: no exceptions, exceptions noted, or
follow-up required. Entries generated by the reviewer count toward scope but
are intentionally not covered by that review; a different reviewer must cover
them. Review rows, covered-entry links and exception records are immutable.

The exceptions register preserves open and resolved exceptions. Resolution is
administrator/test-manager governed, requires a mandatory resolution comment
and an electronic signature, and never rewrites the original exception. The
coverage dashboard reports uncovered audit records, oldest uncovered age and
date/project gaps. The health alarm **Unreviewed audit entries over limit** is raised when
the oldest unreviewed record exceeds the configured review-age threshold and
clears only when real coverage evidence changes; acknowledgement alone does
not suppress the underlying condition. Project settings can additionally
require complete audit review before closing a build; the closure validation
then refuses while entries in the build's audit scope remain uncovered.

Project members can inspect a record's audit history from the record-history
tab on test cases, requirements, plans, builds and executions. The tab exposes
object/child audit rows with user/time/action/before-after evidence, stable
ordering, filtering and pagination. System-level authentication,
configuration and user-management entries are deliberately not projected into
ordinary project record history.

**Operational evidence log integrity and retention (2.9.0)** — operational
entries carry stable sequence numbers, product instance/version identity,
fixed event codes, outcome, actor and request correlation, truncation markers
and full-message hashes. Authentication, configuration, storage and
audit-system entries, plus critical entries in any other operational category,
form independent per-category SHA-256 chains. Every chain begins with the
documented `operational.chain_started` event. That starting record is evidence:
its details record the chain scope, bootstrap reason, pre-chain row count and
legacy-range hash. Verification requires it and refuses to treat an ordinary
zero-linked row as a chain head. Live rows and verified open archives are
recomputed together; structurally unchained pre-chain rows must reproduce the
starting record's legacy-range hash and count, while sequence- or hash-bearing
rows can never be laundered into that legacy range.

Operational seals and verification follow the same background model as the
audit chain. Administrators use the retention page to write seals or start
verification without blocking users; Administrators and Test Managers can
also start and inspect verification from **Test Management → Audit reviews**
or the REST API without receiving access to the administrator-only live log.
A verified result means the reconstructed chain and seals matched; a failure
reports the exact first failing sequence and its nature.
When **external anchoring not configured** is shown, internal inconsistencies
are still detected but wholesale replacement of both chain and seal evidence
cannot be proven. One residual boundary is explicit: complete destruction of
an ordinary-category chain before any seal or surviving archive evidence
exists is indistinguishable from that category never having seen a critical
chained event. The four fixed security categories fail closed because their
documented heads are required even when empty. Use the shared external seal
anchor and periodic seals where total-loss detection is required.

Operational-log retention is configured per category on the operational-log
retention page, independently of project artifact cleanup. New installations
default to 365 days; authentication, configuration, storage and audit-system
retention cannot be lowered below 365 days or below configured finite
audit-trail retention, while the audit trail itself defaults to no automatic
removal. Upgraded installations keep the old value as a reviewed-pending
migration input until an administrator confirms the posture with a reason.
Removal is archive-first: expired operational or audit rows are written as
open JSON Lines with a manifest, exact row inventory and SHA-256 checksum
sidecars, read back and verified, and only then removed with the count,
sequence range and archive reference recorded in the audit trail. A legal
hold blocks all operational-log and audit-trail removal. Archive failures
leave the original rows in place.

### Fixed audit-event catalogue

The event code is stable integration and validation evidence; legacy event
labels remain only as compatibility detail. The fixed mandatory-reason column
is the non-reducible baseline. Administrators may additionally require a
reason for any other catalogue code, but cannot remove or weaken a baseline
entry. Some catalogue entries are reserved for audit-system capabilities specified
for the same release series; they are fixed now so incremental implementation
does not need incompatible event renames.

| Event code | Audited event | Fixed mandatory reason |
|---|---|---|
| `audit.alarm_acknowledged` | audit or log alarm acknowledged | — |
| `audit.chain_started` | audit integrity chain starting record | — |
| `audit.clock_anomaly` | server clock moved backwards or audit time was clamped | — |
| `audit.configuration_changed` | audit configuration changed | yes |
| `audit.exported` | audit trail exported | — |
| `audit.integrity_verified` | audit integrity verification performed | — |
| `audit.operational_log_read` | operational log read | — |
| `audit.review_created` | audit review scope created | — |
| `audit.reviewed` | audit review completed | — |
| `audit.exception_flagged` | audit exception flagged in a review | — |
| `audit.exception_resolved` | audit exception resolution signed | — |
| `audit.sealed` | audit seal written | — |
| `audit.signature_applied` | electronic-signature event recorded | — |
| `audit.signature_failed` | electronic-signature attempt refused or failed | — |
| `audit.signed_printout_read` | signed-record printout read | — |
| `audit.trail_read` | audit trail read | — |
| `auth.lockout` | sign-in was refused by lockout or rate limiting | — |
| `auth.password_changed` | password or bootstrap password changed | — |
| `auth.session_timeout` | session expired or timed out | — |
| `auth.signin.failure` | interactive or SSO sign-in failed | — |
| `auth.signin.success` | interactive or SSO sign-in succeeded | — |
| `auth.signout` | user signed out | — |
| `auth.sso_linked` | SSO identity linked | — |
| `auth.sso_unlinked` | SSO identity unlinked | — |
| `result.corrected` | execution result corrected | yes |
| `result.deleted` | execution result deleted | yes |
| `result.imported` | execution result imported | — |
| `result.recorded` | execution result recorded | — |
| `security.admin_override` | administrator override performed | yes |
| `settings.changed` | configuration or settings changed | yes |
| `settings.module_switched` | module switched on or off | yes |
| `settings.retention_changed` | retention configuration changed | yes |
| `settings.secret_changed` | secret metadata or value changed without storing the secret | yes |
| `settings.storage_changed` | storage or destination configuration changed | yes |
| `system.backup_created` | backup created or validated | — |
| `system.backup_restored` | backup restore attempted or applied | — |
| `system.operation` | other audited system operation | — |
| `system.retention_swept` | retention sweep or removal action performed | yes |
| `system.storage_migrated` | storage migration performed | — |
| `tm.attachment_deleted` | attachment deleted | yes |
| `tm.attachment_uploaded` | attachment uploaded | — |
| `tm.baseline_created` | baseline created | — |
| `tm.baseline_deleted` | baseline deleted | yes |
| `tm.link_changed` | external object link created, changed or removed | — |
| `tm.object_changed` | test-management object edited or otherwise changed | — |
| `tm.object_copied` | test-management object copied | — |
| `tm.object_created` | test-management object created | — |
| `tm.object_deleted` | test-management object deleted | yes |
| `tm.object_exported` | test-management object exported | — |
| `tm.object_imported` | test-management object imported | — |
| `tm.object_status_changed` | workflow or lifecycle status changed | yes |
| `tm.relation_changed` | object relation created or removed | — |
| `tm.version_adopted` | newer object version adopted | — |
| `tm.version_created` | immutable object version created | — |
| `tm.version_locked` | immutable object version locked | — |
| `user.api_token_created` | API token created | — |
| `user.api_token_revoked` | API token revoked | — |
| `user.changed` | user account or profile changed | — |
| `user.created` | user account created | — |
| `user.deactivated` | user account deactivated | yes |
| `user.deleted` | user account without audit footprint hard-deleted | yes |
| `user.membership_changed` | project or module membership changed | yes |
| `user.pseudonymised` | audit identity pseudonymised for lawful erasure | yes |
| `user.role_changed` | user role changed | yes |

**Exports** — **Administration → Audit** offers CSV, JSON and PDF audit
exports. **Administration → Operational Logs** offers CSV and JSON Lines.
Test Managers use the export panels on **Test Management → Audit reviews**
for audit CSV/JSON/PDF and operational-log CSV/JSON Lines because the system
audit-reading and live operational-log pages themselves remain
administrator-only. Every export covers **all records matching the current
filters** (never just the rendered page),
against a fixed UTC cutoff, in stable order, UTF-8 with headers and
spreadsheet-formula protection where applicable. Audit and operational-log
exports are governed by the same audit/log-export capability in the fixed
permission matrix (Administrator and Test Manager). Exports up to
`logs_export_inline_max` stream directly; larger ones run as background jobs
with a status page and a time-limited
(mode-0600) download. Job access is re-checked at download time;
non-administrator exporters can access only jobs they created. Above
`logs_export_max_rows` the request is refused — narrow the filters. Nothing
is ever silently truncated, and every request, completion/failure and
download is itself audited (filters, count, actor, export id — never exported
content).

**External logging** — an optional vendor-neutral JSON output feeds
one schema-versioned NDJSON event per record to a rotating file
(`logs_json_*` settings / `TO_LOGS_JSON_*` env) or stdout
(`logs_stdout_enabled`), ready for a customer-managed collector.
See `docs/external-logging.md` for the schema, rotation/retention
bounds, delivery guarantees, and the reference OpenTelemetry
Collector configuration (`deploy/otel-collector.example.yaml`).
The database stays authoritative; sink failures are counted, never
hide audit records, and never affect test dispatch. Undelivered external
copies retry through a bounded store-and-forward buffer; when that cap is
full the overflow is visibly counted while the authoritative database rows
remain intact. Raw framework
stdout/stderr is not forwarded — execution output stays in the run
evidence download.


### 7.5 User administration actions

**Reset password** on the users page expands an aligned row panel and
issues a new initial password for the account — communicate it out of
band; the user must replace it at first sign-in. Reset, deactivate, delete
and pseudonymise use the shared audited confirmation step with a mandatory
reason. Deactivate, delete and pseudonymise are deliberately grouped under
the row's **Manage** action. **Save project access** on the user-access
page applies the per-project grants for the selected user — project
visibility updates immediately.

## 8. Backup, restore, and upgrades

> **Backend boundary:** the in-product restore is currently supported on
> the SQLite backend only. PostgreSQL backup/restore must use the verified
> database-native `pg_dump`/`pg_restore` workflow until the in-product
> PostgreSQL restore chain is implemented and release-verified. In-product
> backup *creation* remains available on every backend.

### 8.1 What to back up

| Path | Why you need it — example |
|---|---|
| `data/testorchestrator.db` | The database: Orchestrator and Drumlin content, executions, results, users, settings, and import bookkeeping. Without it, history is gone. |
| `data/` (the rest) | Evidence files (`imported-evidence/`, `remote-runs/`), Drumlin local attachments/generated documents/baselines, `licence.json`, `certs/`, `secret.key`, and binding worktrees. Example: without `secret.key`, stored credentials cannot be decrypted. |
| `config/` | `web.env`, Buildbot credentials, and `master.cfg`. Example: without these, services cannot start with the same wiring after a restore. |

> **Invoking toctl on a packaged install:** no `toctl` binary is on
> PATH. Run it as a module with the installed venv interpreter:
> `sudo PYTHONPATH=/opt/arktos-cryosphere /opt/arktos-cryosphere/venv/bin/python -m testorchestrator.cli backup --to <dir>`
> (substitute `recover`, etc.). **SQLite/WAL caution:** since 2.8.0, ``recover`` automatically deletes
``-wal``/``-shm`` siblings of any database it restores when the archive
itself does not carry them — foreign write-ahead logs from a different
epoch can otherwise shadow the restored database and replay phantom
state. Restores into a directory that already contains a live database
remain an operator-initiated overwrite: stop the services first. The
original caution: restore the
> database as a consistent triplet (`testorchestrator.db` plus any
> `.db-shm`/`.db-wal` from the same backup) — never mix files from
> different epochs; quiesced backups (services stopped) contain no
> live WAL and are the safe default.

`toctl backup --to <dir>` produces `backup-<timestamp>.tar.gz` of the
instance dir + cert dir (atomic: `.part` renamed on success; newest
N retained) **[verified]**. For a hot backup of the SQLite file use a
consistent method — `toctl backup` while the app is stopped, or
SQLite's own `VACUUM INTO`/`.backup` for a quiesced copy.

`toctl recover --from <archive> --into <dir>` restores into a
separate location **[verified]**: the archive is unpacked beside the original so
you can diff/migrate before swapping it in. Restored users/settings
come back as they were — recovery never reactivates a bootstrap
credential. The complete end-to-end restore procedure — including
what a DB-only backup cannot recover — is §16.

### 8.2 Upgrades

Upgrades are in-place and data-preserving: the installer merges the
new payload, `db-upgrade` applies additive migrations, and stored
data — executions, evidence, settings, credentials, schedules,
workspaces — is never deleted.

Procedure:

1. `toctl backup` first.
2. Stop services.
3. Install the new package (new payload dir, or the same `--payload`
   — the installer merges; stale files from removed components are
   cleaned by name only).
4. `toctl db-upgrade` — additive migrations only. For the 2.9.0 evidence-chain
   upgrade, plan a maintenance window before running it. The installer prints
   the same warning before migrating: the documented reference measurement is
   15 minutes for a 5,000,000-row SQLite audit table, while the measured
   release rehearsal completed in about 3.6 minutes on the documented host.
   Customer hardware, database engine and row shape differ, so rehearse on a
   backup copy where the database is unusually large.
5. Start services; verify `toctl readiness` and spot-check history.

**Recovery precautions.** There is no automatic DB downgrade —
restoring a backup taken *before* the upgrade is the rollback path,
and replacing binaries does not roll the schema back. Upgrades never
delete executions, evidence, settings, or credentials; if a
post-upgrade check shows missing history, stop and restore rather
than re-migrating.

### 8.4 Upgrade from 2.6.0 to 2.7.0 — step by step

An upgrade replaces the program files and migrates the database. Your
data — projects, results, secrets, users — stays where it is. Read the
whole sequence once before you start; the first time, plan an hour.

**Step 0 — backup first.** Stop the services and take a backup
(§8.1). Do not skip this. If anything below surprises you, the backup
is the way back.

```bash
sudo systemctl stop testorchestrator-web testorchestrator-worker \
    testorchestrator-buildbot-master testorchestrator-buildbot-local \
    testorchestrator-buildbot-ssh
# check nothing survived — the list must be empty:
systemctl list-units --type=service --state=active 'testorchestrator-*'
toctl backup --to /var/backups/testorchestrator
```

![Terminal showing the backup command completing with the archive name](shots/ad-upgrade-01-backup.png)

**Step 1 — verify the new package.** Download the 2.7.0 tarball and
`SHA256SUMS.txt` next to it. Check before anything runs:

```bash
sha256sum -c SHA256SUMS.txt
# testorchestrator-2.7.0-linux-x86_64.tar.gz: OK
```

**Step 2 — extract and install over the existing directories.** Use
the **same** payload, data and config directories as the running
install. The installer detects the existing installation, keeps your
data and secrets, and stages the new program files:

```bash
tar -xzf testorchestrator-2.7.0-linux-x86_64.tar.gz
cd testorchestrator-2.7.0-linux-x86_64
sudo bash install.sh --yes \
    --data /var/lib/testorchestrator \
    --config /etc/testorchestrator
```

![Terminal showing the upgrade install completing](shots/ad-upgrade-02-install.png)

The installer protects you here: before it copies anything it stops
every running `testorchestrator-*` service itself, and if any process
still uses the program directory afterwards, it refuses to install and
tells you exactly which process to stop. Nothing is written in that
case — re-run the same command after stopping the process it names.
Stopping the services yourself in step 0 is still the right procedure:
the installer's stop is the safety net, not the plan.

You should see the installer finish without errors, and the release
file shows the new build:

```bash
cat /opt/testorchestrator/release/release.json
```

**Step 3 — check for leftover processes.** Before starting the new
services, make sure nothing from the old install is still running —
an old process sharing the job queue is a data-integrity risk:

```bash
ps aux | grep -iE 'testorchestrator|buildbot' | grep -v grep
```

Expected: **no output** — everything stopped in step 0. If anything is
listed, stop it before continuing.

**Step 4 — start the services.**

```bash
sudo systemctl start testorchestrator-buildbot-master \
    testorchestrator-buildbot-local testorchestrator-buildbot-ssh \
    testorchestrator-worker testorchestrator-web
```

**Step 5 — verify the migration.** Open the portal and sign in. Check
the things that matter to you: projects present, runtimes listed,
execution history visible. The database migrates automatically on
first start — the first start can take a minute longer than usual.

![The portal dashboard after upgrade with existing projects visible](shots/ad-upgrade-03-portal.png)

**Step 6 — re-probe the runtimes.** Open **Administration → Settings → Workers & runtimes**.
Runtimes re-check themselves; watch the states return to
`ready-execution`. If one stays `missing-dependency`, open it — the
message names what changed.

> **Common mistakes — upgrading**
>
> - Skipping the backup because "it is a small upgrade". The backup
>   takes minutes; a broken database takes days.
> - Installing into **different** directories: that creates a second,
>   empty installation instead of upgrading the first. Use the same
>   paths as the running install — check the existing service unit
>   files if unsure.
> - Starting services before old processes are gone (step 3): two
>   generations sharing one queue corrupts run state.

### 8.5 Upgrade across the 2.9.0 operational rename **[code/CI]**

The 2.9.0 installer renames the operating-system identity while keeping
the stable data interfaces described in §14 (`TO_*` variables and
`testorchestrator.db`). Take the normal pre-upgrade backup first (§8.1).
The renamed-package behavior is:

- **Linux:** the installer stops active current and legacy units before
  writing. Canonical default directories move from
  `/opt/testorchestrator`, `/var/lib/testorchestrator` and
  `/etc/testorchestrator` to `/opt/arktos-cryosphere`,
  `/var/lib/arktos-cryosphere` and `/etc/arktos-cryosphere`;
  compatibility symlinks remain at the old paths. If both old and new
  real directories exist, the installer refuses the ambiguous migration
  instead of choosing data to discard. Custom layouts are preserved as
  operator-owned and are not moved automatically. Legacy system unit
  files are unregistered and the five `arktos-cryosphere-*.service`
  units are staged.
- **Windows controller:** when no renamed `%ProgramData%\Arktos
  Cryosphere` tree exists, the installer moves the legacy
  `%ProgramData%\TestOrchestrator` tree there, ends and deletes the
  `TestOrchestrator*` Scheduled Tasks, registers the
  `ArktosCryosphere*` replacements, replaces firewall rule and desktop
  shortcut names, and removes the legacy uninstall-registry entry after
  writing the `ArktosCryosphere` entry. If both data trees exist, the
  renamed tree is authoritative and the legacy tree is left for operator
  review.
- **Windows remote worker:** the worker installer likewise moves the
  canonical legacy worker state only when the renamed worker state does
  not exist, registers `ArktosCryosphereBuildbotWorker`, and removes
  legacy task, shortcut and uninstall registrations.

After either upgrade, verify the new units/tasks, portal sign-in,
execution history, worker connectivity and one non-destructive probe
before declaring the migration complete. Retire legacy compatibility
symlinks, the obsolete Linux account, or leftover ambiguous legacy trees
only after the operator confirms nothing outside the installer still
references them. This section is source/CI evidence, not a packaged
platform rehearsal: do not claim the renamed installer migration as
operationally accepted until the release acceptance evidence for the
rebuilt packages is reviewed and any defects found there are resolved.

## 9. Evidence and storage maintenance

### 9.1 Ownership

Evidence lives under managed roots inside the instance dir:
`remote-runs/<exec-id>/`, `imported-evidence/<exec-id>/`, and each
execution's recorded `report_dir`. A directory is **owned** by the
execution that created it; several executions may reference the same
imported tree.

### 9.2 What deletion removes

Deleting an execution queues: removal of its published remote report
copy → the DB row → its *owned* local directories, in that order —
the filesystem cleanup runs only after the DB delete commits.
Shared/referenced directories are skipped deliberately.
`remove_owned` is traversal- and symlink-confined: nothing outside
the managed roots is touched.

### 9.3 Evidence export (optional)

**Administration → Settings → Infrastructure → Git — evidence export
repository** configures an optional Git destination for
explicitly-requested evidence pushes. Export is never automatic —
local artifact storage is authoritative and works fully without it.
Only whitelisted kinds (`junit`, `log`, `screenshot`, `html`) plus
execution snapshots are exportable, under
`TestOrchestrator/projects/<id>/executions/<id>/`; users, secrets,
sessions, keys, and audit data are never written to the export.
Pushes are fast-forward/merge only — a conflicting remote surfaces an
honest error rather than being force-pushed. HTTPS remotes use a
named Secret (`user:pass` content); SSH relies on the host
ssh/agent — credentials are never embedded in URLs or logs.
`restore_definitions` can read exported project definitions back.

### 9.4 Import staging

Preview checkouts live under `import-staging/<session>/`. They are
kept while retryable candidates remain (so failed imports can be
re-confirmed) and cleaned when the batch finishes; stale staging from
interrupted sessions is reaped on the next preview.

### 9.5 `toctl evidence-prune` **[verified]**

```bash
TO_INSTANCE_DIR=/var/lib/arktos-cryosphere \
  /opt/arktos-cryosphere/venv/bin/python -m testorchestrator evidence-prune          # dry run (default)
  /opt/arktos-cryosphere/venv/bin/python -m testorchestrator evidence-prune --apply  # delete
```

Output is JSON with `dry_run`, `orphans`, `removed` and a nested
`tm_storage` integrity report. Dry run lists managed directories no live
execution references and deletes nothing; TM downloaded-document cleanup
is explicitly skipped in the dry-run report. `--apply` removes only those
listed orphans — directories referenced by any execution are never
listed. Storage inspection is otherwise plain `du`/`find` under the
managed roots.

## 10. Troubleshooting

Quick-reference symptoms; the fuller incident matrix with
diagnostic commands is §21.

| What you see | First check — with an example |
|---|---|
| `403` immediately after install | Host allowlist — browse the configured alias, not a bare IP; or loopback-only gate still on (setup incomplete / `external_enabled` unset). |
| `licence … warn` at install | Code expired/not-yet-valid (UTC dates), wrong product, or corrupted paste — the code is `TO1.<payload>.<signature>`. Warning only; the install still completes and the app is fully usable. |
| `cannot resolve '<ref>'` on sync/import | Bad ref/branch on the binding, or a shallow worktree missing the object — re-sync. |
| Buildbot REST calls fail or time out | Confirm `arktos-cryosphere-buildbot-master` is active, the loopback REST endpoint in `buildbot_endpoint` matches the master (`http://127.0.0.1:8010` by default), and the system-managed `buildbot-api` credential was adopted. Do not expose the REST port externally. |
| Remote run fails staging the workdir | Verify the target's configured workspace root exists and is writable for the worker account — `Test SSH Connection`/`Test runner` reports the failing stage. |
| Execution `failed` with `Activation failed` in the run log | KRE licence/API key missing on the worker — environment problem, fix on the worker. Full licensing checklist + diagnosis order: §6.9. |
| `rl_status=failed`, log shows `No module named 'reporting_labs'` | The vendored package is missing from the installed payload — reinstall the package (the installer copies `3rdparty/reporting_labs` and aborts loudly if any required payload file is absent), then **Regenerate**; original artifacts are untouched. |
| Import says `staging checkout expired` | Staging was cleaned — rerun the preview; pending candidates were not committed. |
| Node-framework run ends `no result data`, step log shows `bad option: --no-install` or `unrecognized option` | The runtime's executable path points at `node` instead of `npx`. Node-framework runtimes (Jest, Cypress, Playwright) must name **npx** (or the platform shim `npx.cmd`) because dispatch invokes `<exe> --no-install <framework> …` — `node` does not understand `--no-install`. Fix the runtime's executable path; the readiness probe tests this exact invocation shape and reports `exec_invocation=incompatible` when misconfigured. |

## 10A. Status screens — what healthy and unhealthy look like

Every screen below names what you should see, what it means, and what
to do when it differs. Browser screens come from the seeded disposable
2.9.0 documentation instances; unhealthy states are staged deliberately,
and terminal frames are labelled illustrative renders rather than live
shell transcripts.

### 10A.1 The infrastructure page

**Administration → Settings → Workers & runtimes** is the machine room overview: execution
targets on top, runtimes below, worker installers at the bottom.

![The infrastructure page with one healthy target and its runtimes](shots/ad-status-infra-ok.png)

Healthy looks like this: every target shows **online** in green, every
runtime shows a readiness state. If a target shows **offline** in grey,
the worker machine is down or cannot reach the controller — check that
the host is up and that TCP 9989 is open on the controller (§6).

![The infrastructure page with one target offline](shots/ad-status-infra-offline.png)

### 10A.2 Runtime probe states

Each runtime carries one state. Read them like traffic lights:

| State | What it means, in plain words | Example of what you see | What to do |
|---|---|---|---|
| `checking` | the server is testing the runtime right now | a spinner next to the runtime | wait a minute, reload |
| `ready-discovery` | the tools exist, so tests can be listed — but running them is not yet proven | a Jest runtime that can scan but has not run a proof test | for node frameworks: everything is fine except the final execution proof |
| `ready-execution` | the probe passed and a small proof run really worked | green state in the runtime list | nothing — this is the good state |
| `missing-dependency` | a tool the framework needs is not installed | "npx not found — install Node.js" | read the message on the runtime — it names exactly what is missing and how to install it |
| `failed` | the probe itself could not even run | a red state with a probe log | open the runtime detail — the probe log is attached |

![A runtime in the ready-execution state](shots/ad-status-runtime-ready.png)

![A runtime in the missing-dependency state with the message visible](shots/ad-status-runtime-missing.png)

A common one: `exec_invocation=incompatible` on a node framework means
the runtime executable points at `node` instead of `npx` — see §10.

### 10A.3 Worker online and offline

A **buildbot-worker** target is online when its worker process on the
remote host is connected. The connection is outbound from the worker,
so online does not prove anything about inbound firewalls on the
worker — it proves the worker service runs and can reach the
controller.

![Worker target online with the connected-since time](shots/ad-status-worker-online.png)

![Worker target offline](shots/ad-status-worker-offline.png)

Offline checklist, in order:

1. Is the host up? (ping / remote console)
2. Is the worker service running? (`systemctl status` on Linux,
   Services on Windows)
3. Can the host reach the controller on TCP 9989?
4. Did the controller restart with a different PB port or address?

### 10A.4 Service status on Linux

```bash
systemctl status arktos-cryosphere-web arktos-cryosphere-worker \
    arktos-cryosphere-buildbot-master arktos-cryosphere-buildbot-local \
    arktos-cryosphere-buildbot-ssh
```

![Terminal showing all five services active and green](shots/ad-status-systemd-ok.png)

Healthy: all five `active (running)`. If one is `inactive` or
`failed`, `journalctl -u <name> -n 50` shows why.

### 10A.5 Service status on Windows

On Windows, Arktos Cryosphere runs through **Scheduled Tasks**. Open
**Task Scheduler** (type `taskschd.msc` in Start) and look in **Task
Scheduler Library**. The task names start with `ArktosCryosphere`.

Healthy: `ArktosCryosphereWeb`, `ArktosCryosphereWorker`, and
`ArktosCryosphereBuildbotMaster` show **Running**. The two Buildbot
worker launcher tasks may show **Ready** after they have started their
background worker processes. You can also check the same state in
PowerShell:

![PowerShell showing the Arktos Cryosphere tasks, listening ports, and portal ping](shots/ad-status-winsvc-ok.png)

If a task is stopped, right-click it → **Run**. If it stops again,
open **Event Viewer → Windows Logs → Application** and look for the
task or service name.

## 11. Documentation fixture boundary for worker and execution frames

The 2.9.0 overhaul images do **not** claim a licensed third-party test
run. Populated infrastructure, execution and report frames come from
disposable seeded documentation instances: worker rows, runtime rows,
result rows, logs and report documents are synthetic examples arranged
so the current interface can be shown safely. They demonstrate where the
portal presents capacity, readiness, state, evidence and provenance;
they are not acceptance evidence that a real Buildbot worker executed
Katalon Runtime Engine, Node.js, Python, Postman, Bruno or GoogleTest.

Terminal renderings are generated examples and are labelled as such in
the Screenshot Index. They show the shape of a healthy command or status
output, using synthetic names and paths. Measure your own installation
with the commands in the runbooks rather than treating those values as
expected capacity or network output.

Licensed KRE execution still requires a valid Katalon licence or API key
on the execution host. Nothing in these frames bypasses that requirement
or substitutes for platform acceptance evidence.

## 12. Runbooks — step by step

Condensed checklists for the most common provisioning tasks.
§6 has the verified long-form worker walkthrough; §7 has the security
detail. These are the same steps, in order, with every required field.

### 12.1 Add an execution target

Administration → Settings → Workers & runtimes → **Add execution target** (Execution targets
card):

1. Pick the type — *Local*, *Windows Buildbot worker*, *Linux
   Buildbot worker*, or *Agentless Linux SSH* — only the relevant
   fields render.
2. For remote workers: record the generated **worker name + one-time
   password** shown once on the dedicated credential page (§6.2);
   it is stored only as an encrypted SecretRef.
3. For SSH: enter host/port/user/credential/workdir, save, then
   **Approve host key** and **Test SSH Connection** until all staged
   checks pass.
4. Enable/disable or drain from the same card — queued and running
   work on a disabled target is never silently redirected.

### 12.2 Register a KRE installation (runtime connection)

1. Install and licence KRE on the execution host.
2. Administration → Settings → Workers & runtimes → the runtime registration form.
3. Choose the execution location: **local** (controller's own worker)
   or **remote**, then pick the target in the runner picker — the
   binding is explicit and validated, never auto-fallback.
4. Enter the KRE executable path *as it exists on that host*, plus an
   optional workspace root / credential reference. Test connection
   verifies it on the target.


### 12.3 Add a user and assign a role

1. **Administration → Settings → Users → Create user**: *Username*
   (unique, ≤64 chars), *Display name*, *Display time zone*, *Role*
   (radio), optional starting *Project access*, *Temporary password*
   (≥12 chars), and an audit *Reason* (≥10 chars).

   ![Create user form — username, display name, role, temporary password](Screenshot-Doc/admin/user-new.png)
2. Hand the temporary password to the user — **first login forces a
   password change** (`must_change_password` is set on every created
   account; there is no way to create a user without it).
3. **Password reset** (same page): requires an audit reason, sets a new
   temporary password, flags the mandatory change again, **and revokes all
   existing sessions** for that user.
4. **Deactivate**: disables the account and revokes its sessions.
   The portal refuses to deactivate the last active Admin — promote
   another admin first.

Role capability summary (enforced server-side on every route):

| Role | What they can author | Can they run and cancel? | Can they administer the system? |
|---|---|---|---|
| **Admin** | create / edit / delete — for example, delete a stale binding | yes | yes — full access |
| **Test Manager** | create / edit — for example, build a release plan | yes | no |
| **Tester** | view — for example, open a suite before running it | yes | no |
| **PO** | view — for example, read release status | no | no |

### 12.4 Licence status (informational)

The application licence is verified **offline** — an Ed25519
signature checked against the public key bundled in the payload
(`release/licence_pubkey.pem`). No phone-home, no licence server.

**The licence does not gate anything.** The application
licence is informational only: installation, startup, login,
projects, dispatch, workers, imports, reports, admin operations, and
the CLI all work with a missing, expired, or invalid licence. The
only user-visible effect of a non-valid licence is the notice
*"This version is not supported"* shown on the login page — login
itself is never blocked, and no other feature is restricted.
Authentication, roles, and project isolation are unaffected.

**At install time:** pass a code via `TO_LICENCE_CODE` (never
logged) or enter it at the optional interactive prompt to have it
recorded; skip it and the install proceeds identically (§4.2).

**In the running portal (view status / record a code):**

1. Sign in as **Admin** → **Administration → Licence** — the page shows the
   current state, every activated licence (ID, customer, validity),
   and the *Add licence* code field.

   ![Licence administration — status, activated licences, add-code field](Screenshot-Doc/admin/licence.png)

2. Paste the licence code (the `TO1.…` string you were issued) into
   the code field and submit.
3. The portal verifies the signature and stores the licence —
   success shows *"Licence activated for `<customer>` — valid
   `<from>` to `<to>`"*; failures show the reason (bad signature /
   malformed code).

**States shown on the page:** `missing`, `invalid`, `not-yet-valid`
(renewal stored, starts later), `valid`, `expired`. When the state is
anything other than `valid`, the login page shows *"This version is
not supported"* until a valid licence is recorded. This is distinct
from the KRE licence (§4.5 of the User Manual): KRE still requires a
valid Katalon licence/API key on the worker, and real KRE activation
failures continue to fail the affected runs.

**Expired and not-yet-valid codes — current behaviour (pending
confirmation).** Activation validates the *signature and format*
of a code, not its validity window: an already-expired code and a
not-yet-valid (future-dated) code are both **accepted and stored**
at activation time — the success message echoes the declared
window ("Licence activated … valid `<from>` to `<to>`"). This is
deliberate for future codes — a renewal can be recorded before its
window starts, and `status()` never lets it displace a currently
valid licence. Stored codes are classified for display by
`status()`: the page shows `expired` / `not-yet-valid` / `valid`
accordingly, and at expiry of the latest code the state becomes
`expired` and the login-page notice reappears — still nothing is
gated. For an expired code, acceptance means it is stored as
history, not that it grants a valid state. This text records the
behaviour as implemented; whether an expired code should be
*rejected* at activation is a product decision pending owner
confirmation — no code change has been made.

---

### 12.5 Connect Robot Framework — step by step (worker + SSH)

**Read this first — the two ways to reach a machine.** Every
framework runtime lives on an *execution target*, and Arktos Cryosphere
reaches that target one of two ways:

- **Buildbot worker** — you install the bundled worker agent on the
  target machine (Windows or Linux). It dials *out* to the controller
  on TCP 9989, so the target needs no inbound ports. Setup: §12.1 +
  §6.1/§6.2.
- **Agentless SSH** — nothing Arktos Cryosphere-side installs on the
  target. The controller's own dispatcher logs in over SSH (Linux
  only), runs the test there, and pulls results back over SFTP.
  Setup: §12.1 + §6.3 — create the target, approve the pinned host
  key, and run **Test SSH Connection** until every stage is green.

Either way, the target must exist and show a healthy status on
**Administration → Settings → Workers & runtimes** before you register any runtime on it.

![Add execution target — SSH fields revealed](Screenshot-Doc/admin/runner-new-ssh.png)

#### 12.5.1 What Robot needs on the target machine

- Python 3.9 or newer (any flavour — system python or a venv; a
  dedicated venv is the recommended form).
- Robot Framework installed *in that interpreter*, plus every
  library the test project imports (SeleniumLibrary,
  BrowserLibrary, requests, your own helper packages…).
- For browser tests: the browser and driver the project's
  libraries expect, installed for the **execution account** (the
  worker's service account, or the SSH login user).
- The machine must be able to reach the system under test and
  write into its workspace directory.

There is no bundled Robot install — provision it yourself on the
target, once, before registering.

#### 12.5.2 On a Buildbot worker — step by step

1. SSH/RDP into the worker machine **as the account the worker
   service runs as** (Linux default `to-worker`, or check
   `systemctl cat to-buildbot-worker | grep User=`).
2. Create a dedicated venv and install Robot + the project deps:

   ```bash
   python3 -m venv /opt/robot-venv
   /opt/robot-venv/bin/pip install --upgrade pip
   /opt/robot-venv/bin/pip install robotframework \
       robotframework-seleniumlibrary    # + whatever the project imports
   /opt/robot-venv/bin/python -m robot --version
   # expect: Robot Framework 7.x
   ```

   On a Windows worker, in an elevated PowerShell:

   ```powershell
   py -3 -m venv C:\to\robot-venv
   C:\to\robot-venv\Scripts\pip.exe install robotframework
   C:\to\robot-venv\Scripts\python.exe -m robot --version
   ```

3. In the portal: **Administration → Settings → Workers & runtimes → Register a test
   runtime**.
4. **Runner type** = `Robot Framework (Python)`.
5. **Name** — a label you will recognise in run dropdowns, e.g.
   `robot-ci01`.
6. **Execution location** = *On another machine* → pick your worker
   in **Remote runner** (e.g. `ci-worker-01`).

   ![Add Runtime (Manual) — remote runner picker](Screenshot-Doc/admin/runtime-new-remote.png)

7. **Executable location** — the interpreter path *as it exists on
   the worker*, e.g. `/opt/robot-venv/bin/python` or
   `C:\to\robot-venv\Scripts\python.exe`. This is the Python binary,
   **not** a `robot` script.
8. **Working directory** — leave empty unless this runtime needs a
   different workspace root than the worker default.
9. **Concurrency** — how many Robot runs may execute in parallel on
   this target (start with `1`).
10. Apply. The runtime appears under its worker's runtime group on
    the Infrastructure page.
11. Click **Check runner readiness** on that runtime row — the
    probe runs *on the worker, as the worker account*, and reports
    the interpreter, Robot version, library imports, and workspace
    writability. Everything green → done.

#### 12.5.3 On an SSH target — step by step

1. Log into the SSH host as the run user (the account you entered
   as *SSH username* on the target — e.g. `to-runner`).
2. Same install as 12.5.2 step 2 — a venv owned by (or readable
   and executable by) the SSH account:

   ```bash
   python3 -m venv /opt/robot-venv          # or ~to-runner/robot-venv
   /opt/robot-venv/bin/pip install robotframework robotframework-seleniumlibrary
   /opt/robot-venv/bin/python -m robot --version
   ```

3. Portal: **Administration → Settings → Workers & runtimes → Add Runtime (Manual)** →
   Runner type `Robot Framework (Python)`, name (e.g. `robot-ssh01`),
   **On another machine** → pick the SSH target in **Remote runner**.
4. **Executable location** = `/opt/robot-venv/bin/python` — the path
   *on the SSH host*, exactly as `to-runner` would type it.
5. Apply → **Check runner readiness**. The probe goes through the
   real SSH/SFTP path — the same session the runs will use — so a
   green check genuinely proves the route end to end.

#### 12.5.4 What a run does with it

When a user picks this runtime on a suite's **Run** form, the
project is staged under `build/src` on the target and
`python -m robot` runs there — `Reports/junit.xml` feeds the
normal result pipeline; `output.xml`, `log.html`, `report.html`
and the console log upload as artifacts. The run form's *Robot
options* fields map to `--test`, `--include`, `--exclude`. If the
readiness probe is green but a run fails at launch, read the run's
log first — Robot exit codes 250+ mean the *invocation* was bad
(suite path, option), not the tests (§6.7).

### 12.6 Connect pytest — step by step (worker + SSH)

The transport setup is identical to Robot (§12.5 preamble — worker
or SSH target registered and healthy on Administration → Settings → Workers & runtimes).
Only what you install and register differs.

#### 12.6.1 What pytest needs on the target machine

- Python 3.9+, recommended as a dedicated venv.
- `pytest` installed in that interpreter, plus the test project's
  dependencies (`pip install -r requirements.txt` of the project,
  or your own list).
- Optional: `pytest-xdist` — only needed if runs should use the
  parallel `-n` option; without it parallel dispatch is refused.
- Workspace writable by the execution account; network access from
  the target to the system under test.

#### 12.6.2 On a Buildbot worker — step by step

1. On the worker host, as the worker service account:

   ```bash
   python3 -m venv /opt/pytest-venv
   /opt/pytest-venv/bin/pip install --upgrade pip
   /opt/pytest-venv/bin/pip install pytest pytest-xdist   # + project deps
   /opt/pytest-venv/bin/python -m pytest --version
   ```

   Windows worker:

   ```powershell
   py -3 -m venv C:\to\pytest-venv
   C:\to\pytest-venv\Scripts\pip.exe install pytest pytest-xdist
   C:\to\pytest-venv\Scripts\python.exe -m pytest --version
   ```

2. Portal → **Administration → Settings → Workers & runtimes → Add Runtime (Manual)**.
3. **Runner type** = `pytest (Python)`; **Name** e.g.
   `pytest-ci01`; **On another machine** → your worker.
4. **Executable location** = `/opt/pytest-venv/bin/python` (or the
   Windows `Scripts\python.exe`) — the interpreter, again.
5. Concurrency, then Apply → **Check runner readiness** (probes
   interpreter, pytest version, xdist presence, workspace write).

#### 12.6.3 On an SSH target — step by step

1. As the SSH account on the target host:

   ```bash
   python3 -m venv /opt/pytest-venv
   /opt/pytest-venv/bin/pip install pytest pytest-xdist
   /opt/pytest-venv/bin/python -m pytest --version
   ```

2. **Add Runtime (Manual)** → `pytest (Python)` → **On another
   machine** → pick the SSH target → **Executable location** =
   `/opt/pytest-venv/bin/python` on *that* host → Apply →
   **Check runner readiness** over SSH.

#### 12.6.4 What a run does with it

Runs invoke `python -m pytest --junitxml Reports/junit.xml -q`
inside the staged project. The run form's *pytest options* map to
`-k` (keyword expression, e.g. `checkout and not slow`) and `-m`
(marker expression, e.g. `smoke`). Parallel mode maps to
`-n=N` and needs xdist probed ok on the target (§6.8). A green
readiness probe + a failed run = look at the run log: it is the
test project or its `-k`/`-m` expression, not the plumbing.

### 12.7 Connect Playwright — step by step (worker + SSH)

Transport setup as in §12.5 preamble. Playwright is a **Node.js**
runtime — the product never installs Node, the framework, or the
browsers: you provision all three on the target first (§6.6).

#### 12.7.1 What Playwright needs on the target machine

- Node.js (LTS) with `npx` on the execution account's PATH — or
  remember the full `npx` path for the runtime field.
- The test project's dependencies — Playwright as a *project*
  dependency is enough (`npm ci`/`npm install` inside the project
  checkout, or a global install if you prefer); no agent needed.
- The browsers: `npx playwright install --with-deps` once per host
  (`--with-deps` pulls the system libraries — run it as the
  execution account; on headless Linux hosts this is the step most
  often missed).
- Workspace writable by the execution account; the target must
  reach the application under test.

#### 12.7.2 On a Buildbot worker — step by step

1. On the worker host, as the worker service account:

   ```bash
   node --version && npx --version        # Node 18+ / 20+ LTS
   cd /path/to/webshop-tests              # the project's checkout/cache dir
   npm ci                                  # or: npm install -D @playwright/test
   npx playwright install --with-deps      # browsers + system deps
   npx playwright --version
   ```

   Windows worker: same commands in PowerShell;
   `npx playwright install` (no `--with-deps` needed on Windows).

2. Portal → **Administration → Settings → Workers & runtimes → Add Runtime (Manual)**.
3. **Runner type** = `Playwright Test (Node.js)`; **Name** e.g.
   `pw-ci01`; **On another machine** → your worker.
4. **Executable location** — the `npx` binary *on the worker*
   (e.g. `/usr/bin/npx`, `C:\Program Files\nodejs\npx.cmd`); leave
   empty to resolve `npx`/`npx.cmd` from the target's PATH.
5. Apply → **Check runner readiness** — reports node/npx version,
   detected Playwright version, browser launch, and (if you set an
   application URL) whether the browser on the worker can actually
   reach it. That last check is the one that catches
   "worker is fine but the app is unreachable from there".

#### 12.7.3 On an SSH target — step by step

1. As the SSH account on the host:

   ```bash
   node --version && npx --version
   cd /path/to/project-cache && npm ci
   npx playwright install --with-deps
   npx playwright --version
   ```

   Headless server + a non-root account: `--with-deps` needs sudo
   for the system packages — run it once with sudo, browsers stay
   usable for the account afterwards.

2. **Add Runtime (Manual)** → `Playwright Test (Node.js)` →
   **On another machine** → the SSH target → executable = the
   host's `npx` path (empty = PATH lookup) → Apply →
   **Check runner readiness** over SSH/SFTP.

#### 12.7.4 What a run does with it

Runs stage the project under `build/src` and invoke
`npx playwright test --reporter=junit` — the run form's **Browser**
field must be a Playwright value (`chromium`, `firefox`, `webkit`)
or *framework default*; KRE-style entries like "Chrome (headless)"
are rejected at dispatch as a config error, which is correct —
pick a framework value. *Parallelism* → `parallel N` maps to
`--workers=N`. JUnit + traces/screenshots/videos upload through
the standard Reports pipeline (§6.6).

### 12.8 Connect Cypress — step by step (worker + SSH)

Transport setup as in §12.5 preamble. Cypress is the second
Node.js runtime — same provisioning model as Playwright (§6.6),
different browser set.

#### 12.8.1 What Cypress needs on the target machine

- Node.js (LTS) with `npx` on PATH.
- Cypress as a project dependency (`npm ci` / `npm install -D
  cypress`) — the Cypress binary cache (`~/.cache/Cypress`)
  populated for the execution account (`npx cypress install` or
  the first `npx cypress verify` does it).
- Linux headless hosts: Cypress's system libraries (libgtk, xvfb
  chain) — the documented distro package list, or the official
  Cypress docker base image as reference.
- A browser Cypress supports on that host: Chrome/Chromium,
  Firefox, Edge, or Electron (bundled).
- Workspace writable; the target must reach the app under test.

#### 12.8.2 On a Buildbot worker — step by step

1. On the worker host, as the worker service account:

   ```bash
   node --version && npx --version
   cd /path/to/project-cache && npm ci
   npx cypress verify          # downloads+verifies the Cypress binary
   npx cypress version
   ```

2. **Administration → Settings → Workers & runtimes → Add Runtime (Manual)** →
   `Cypress E2E (Node.js)` → name e.g. `cy-ci01` → **On another
   machine** → your worker → executable = worker's `npx` path
   (empty = PATH) → Apply → **Check runner readiness**.

#### 12.8.3 On an SSH target — step by step

1. As the SSH account: the same `node`/`npx`/`npm ci`/`npx cypress
   verify` sequence on the SSH host.
2. **Add Runtime (Manual)** → `Cypress E2E (Node.js)` → **On
   another machine** → the SSH target → `npx` path on that host →
   Apply → **Check runner readiness**.

#### 12.8.4 What a run does with it

Runs invoke `npx cypress run` inside the staged project with the
JUnit reporter — per-spec `junit-[hash].xml` files so parallel
specs never overwrite each other's reports. **Browser** must be a
Cypress value (`chrome`, `firefox`, `edge`, `electron`,
`chromium`) or *framework default*. Cypress runs headless on the
target; videos and screenshots upload as artifacts on failure as
the project configures them (§6.6).

## 13. Production deployment checklist

Order of operations for a new production install. Each line links to
the detailed procedure; none of the values below come from the
documentation environment (custom ports and fixture data there are for
screenshots only).

1. **Choose directories** — `--payload` (code, replaceable), `--data`
   (all state — the backup target), `--config` (units, `web.env`,
   Buildbot credentials). Defaults `/opt`, `/var/lib`, `/etc`. §4.5.
2. **Licence code ready** — `TO1.…`, passed via `TO_LICENCE_CODE`.
   §4.1, §12.4.
3. **Install** — checksum the package (§3), run `install.sh` or the
   `.run`. §4.2, §4.3.
4. **Enable services** — copy the staged units, `systemctl
   enable --now` web/worker/buildbot-*; confirm **Health & services**
   shows them installed and running. §4.4, §4.7.
5. **Bootstrap the admin** — `flask set-admin-password` or forced
   first-login change; then create named users. §4.4, §12.3.
6. **Public URL + TLS** — DNS → host, **Network & certificates** →
   set alias + ports, import or generate the certificate, **Apply**,
   verify rollback works. §4.6, §20.4.
7. **Repository access** — project binding + deploy credentials
   (SSH key or token) under **Credentials**. §6, §20.1.
8. **Workers + KRE** — install KRE on execution hosts, license it
   there, register runner + runtime in the portal, verify a live
   heartbeat. §12.1, §12.2.
9. **Backups** — schedule `toctl backup`, test `toctl recover --into`
   once before you need it. §8, §16.
10. **Acceptance run** — queue one suite on the real worker, confirm
    results + evidence + generated report return to the portal.
    §6.6, User Manual §4.

## 14. Configuration reference

Every supported knob — no hypothetical settings. Three layers:
environment variables (process env / `web.env`), persisted settings
(DB `settings` table — the Admin UI writes these), and installer
flags (one-time, at `install.sh`).

### 14.1 Environment variables (set in `web.env` / service unit)

These are the settings the service reads when it starts. You edit them
in `/etc/arktos-cryosphere/web.env`, then restart the web service. Each
row says what the setting is for in plain words, and shows a real
example value you could type.

| Variable | What it does, in plain words | Example value | Secret | Restart needed |
|---|---|---|---|---|
| `TO_INSTANCE_DIR` | The folder where the server keeps all its data (database, uploads, certificates) | `/var/lib/arktos-cryosphere` | no | yes |
| `TO_SECRET_KEY` | The secret stamp the server uses to sign login sessions. If it changes, everyone is logged out. Never share it | `TO_SECRET_KEY=9f2c...` (64 random letters) | **yes** | yes |
| `TO_SECRET_KEY_FILE` | The file that holds the key protecting your stored credentials | `/var/lib/arktos-cryosphere/secret.key` | no (file is 0600) | yes |
| `TO_DATABASE_URI` | Where the database lives. You almost never change this | `sqlite:////var/lib/arktos-cryosphere/testorchestrator.db` | may contain creds | yes |
| `TO_ADMIN_PASSWORD` | The very first admin password, used once at install time. After first login you must pick your own | `<unique-install-time-password>` | yes | first start only |
| `TO_SECURE_COOKIES` | Whether login cookies are only sent over encrypted HTTPS. Keep it `1`; use `0` only on a throwaway dev box | `1` | no | yes |
| `TO_SESSION_LIFETIME_HOURS` | How many hours a login stays valid before you must sign in again | `8` — sign in once per workday | no | yes |
| `TO_WAITRESS_LISTEN` | The internal address the application server listens on, behind the HTTPS front end | `127.0.0.1:18080` | no | yes |
| `TO_TRUSTED_PROXIES` | Which machines are allowed to pass on visitor addresses — usually just the server itself | `127.0.0.1,::1` | no | yes |
| `TO_CERT_DIR` | The folder where the TLS certificate and its private key are stored | `/var/lib/arktos-cryosphere/certs` | no | yes |
| `TO_INSTALL_ID` | A fingerprint the installer writes so the tools can recognise this exact installation | generated — looks like `7f3a…` | no | yes |
| `TO_UPDATE_KEY` | The public key used to check that an update package is genuine | `/etc/arktos-cryosphere/update.pub` | no | per-invocation |
| `TO_SERVICE_UNITS` / `TO_SERVICE_SCOPE` | Which services the **Health → Restart services** button restarts | the five `arktos-cryosphere-*.service` units / `system` on Linux; ArktosCryosphere Scheduled Tasks on Windows | no | yes |
| `TO_LICENCE_CODE` | Your licence code, given once to the installer. It is never written to logs | `TO-LIC-…` | yes | n/a |
| `TO_GIT_BACKEND` | Which git engine the server uses to read repositories. Leave at `dulwich` unless support tells you otherwise | `dulwich` | no | yes |
| `TO_SEED_<ROLE>_PASSWORD` | Passwords for demo accounts on test installs. Never use in production | unset | yes | first start |

### 14.2 Persisted settings (DB — edited in the Admin UI)

These settings live in the database. You change them in the Admin UI —
no file editing, no restart. Each row says what the setting does in
plain words and shows a real example.

| Key | What it does, in plain words | Example value | Where in the UI |
|---|---|---|---|
| `setup_completed` | Marks that the first-run setup is finished. Until then, only the server machine itself can open the portal | `true` after setup | set by the first-password flow |
| `local_host` / `external_host` / `external_enabled` | The names the server answers to, and whether people outside the machine may connect at all | `localhost` / `portal.example.com` / `true` | **Network & certificates** |
| `bind_addresses` / `allowed_hosts` | Which network addresses the server listens on, and which host names it accepts in requests | `127.0.0.1` + `portal.example.com` | **Network & certificates** |
| `advertised_base_url` | The public address written into links the server generates (launchers, exports) | `https://portal.example.com` | **Network & certificates** |
| `https_port` / `http_port` / `http_mode` | The ports people use, and what happens to plain-HTTP visits — normally redirected to HTTPS | `443` / `8080` / `redirect` | **Network & certificates** |
| `internal_app_host` / `internal_app_port` | The internal corner where the real application runs, behind the public front end | `127.0.0.1` / `18080` | **Network & certificates** |
| `certificate_mode` / `certificate_reference` / `certificate_public_metadata` | Which TLS certificate the server uses — its own generated one or one you imported. Only public details are stored here, never the private key | `local` | **Network & certificates** |
| `previous_good_config` / `network_config_version` | The last working network setup, so a broken change can be rolled back. Written automatically — do not edit | `{}` / `3` | automatic |
| `buildbot_endpoint` | Where the portal talks to the job runner, on the same machine | `http://127.0.0.1:8010` | written at install |
| `buildbot_credential_ref` / `buildbot_username` | Which stored credential the portal uses for the job runner. The secret value itself lives in **Credentials**, never here | `buildbot-api` / `to-api` | written at install |
| `buildbot_pb_port` | The port workers use to collect their jobs | `9989` | written at install |
| `reportinglabs_enabled` | Whether executions produce the enhanced report format | `true` | **Reporting** |
| `logs_retention_days` | Legacy pre-2.9 operational-log retention input, retained so upgrades can carry and review the old value. It no longer removes rows by itself; current evidence retention is per category and archive-first | legacy `30` days | migrated value; current controls at **Operational Logs → Retention, archive and legal hold** |
| `logs_export_inline_max` / `logs_export_max_rows` / `logs_export_ttl_minutes` | CSV log exports: small ones download at once (up to 10000 rows), big ones become a background job (hard limit 250000), and the file is kept for 60 minutes | `10000` / `250000` / `60` | **System** / logs |
| `logs_json_enabled` / `logs_json_dir` / `logs_json_max_bytes` / `logs_json_max_files` / `logs_json_buffer_max_events` / `logs_stdout_enabled` | Optional structured NDJSON output for external collectors — off until configured; the retry buffer is bounded (10000 undelivered external copies by default) | `false` / `""` / `10485760` / `5` / `10000` / `false` | env `TO_LOGS_JSON_*` / settings |
| `git_export_repo` / `git_export_credential_ref` / `git_export_ref` | Optional evidence-export target repo + credential ref + branch | `""` / `""` / `main` | **Reporting** |

Unknown keys are rejected (`KeyError`), upgrades never reset these,
and `update()` only accepts keys listed here.

### 14.3 Installer flags (one-time — `install.sh`)

`--payload` / `--data` / `--config` (directories), `--https-port` /
`--http-port` (public listeners), `--service-user` (unit user),
(the public HTTPS tier is Cheroot, in-process — §4.9),
`--no-service-start` (provision only), `--yes` (noninteractive —
still requires `TO_LICENCE_CODE`), `--dry-run` (print the plan),
`--upgrade` semantics: re-running on an occupied port refuses a
fresh install. §4.2.

## 15. Network and authentication matrix

Every connection the system makes, in plain words: who calls whom,
on which port, how they prove themselves, and whether the port must
be reachable from other machines. Example checks included.

| Who talks to whom | Port (default) | How they authenticate | Must other machines reach it? | How to check it |
|---|---|---|---|---|
| people's browsers → the portal | `443` (plus `8080` redirecting) | login session cookie; forms carry a CSRF token | **yes** — this is the one public door | `curl -Ik https://portal.example.com` answers |
| the public front end → the application itself | `127.0.0.1:18080` | none needed — it only listens on the machine itself | never | `curl -s 127.0.0.1:18080/login` on the server |
| portal → the job runner's API | `8010` | a per-install API credential created at install time | **loopback only** — never open it | `curl -u <user>:<pass> 127.0.0.1:8010/api/v2/masters` |
| workers → the job runner | `9989` | each worker has its own password, issued in the Admin UI | yes, but only from your worker machines | the worker log shows `connected` |
| portal → your git repositories | `22` or `443` outbound | a deploy key or token stored in **Credentials** | no — outbound only | press **Sync** on a binding and check the fetched SHA |
| worker → the Katalon engine | none — a local program start | the Katalon licence living on the worker machine | never | run a small smoke suite |
| portal → the evidence export repository | `22`/`443` outbound | the export credential from **Credentials** | no — outbound only | the test button in Reporting settings |

Rules of thumb: only the HTTPS port(s) and the PB port
must be reachable by *other machines*; everything else is loopback
or outbound. Remote workers initiate outbound connections to the controller's
Buildbot PB port; the portal initiates outbound connections to Git,
SSH targets and object storage. No inbound application listener is
needed on a worker host.

## 16. Disaster recovery — full restore

What a complete backup contains (§8.1), expanded into an end-to-end
procedure. **[doc-env — executed: real backup → restored instance
verified below]**

### 16.0 Portal configuration and Drumlin backup & restore

Administration → Settings → Backup & restore produces one encrypted
`.tobackup` per backup. Format v2 contains the restorable product
configuration and the complete Arktos Drumlin `tm_*` database table set —
module settings, projects, specification and requirement versions, plans,
builds, execution rows, attachments metadata, copy/link/intake history and
related state — with exact object identities and execution sequence values.
It also embeds checksum-verified bytes for live attachments, generated
documents and object-stored baselines that use the default local product-data
destination. Orchestrator execution history/evidence, audit/validation
history, live process state and host-specific files remain outside the
archive. Drumlin objects on separately configured mounted or object-storage
destinations are recorded as metadata but their bytes are not embedded;
protect those destinations with filesystem backup, object versioning or
replication.

Administrator-only, recent re-authentication required, every action audited.
The archive is AES-256-GCM with a scrypt-derived key from a user passphrase
(min 12 chars, never stored or logged — unrecoverable if lost); the
secret-store key travels inside the encrypted payload so restored credentials
decrypt on the new host. Fresh installs restore via a one-time, local,
time-limited setup token (`<instance>/.restore-setup-token`, 0600, 1 h)
before setup completes — no unauthenticated network restore. Restores are
staged (upload → validate → preview → confirm → apply → verify), applied in
one database transaction in foreign-key-safe order with automatic
pre-restore safety backup, and revoke all restored sessions and API tokens.
Pre-coverage format-v1 backups remain restorable; in replace mode existing
Drumlin rows are carried forward rather than silently deleted. Full format,
exclusions, compatibility rules and the clean-machine reinstall procedure:
`docs/backup-restore.md`.

### 16.1 What to capture

- `data/` **entirely** — `testorchestrator.db` (+ `-wal`/`-shm`),
  `licence.json`, `secret.key`, `certs/` (0700/0600 — preserve modes),
  `imported-evidence/`, `remote-runs/`, `bindings/`, `buildbot/` state.
- `config/` — `web.env`, `buildbot/secrets.json`, `master.cfg`.
- **Not needed**: `payload/` — rebuild by reinstalling the same
  package version.

**DB-only backup is not enough**: without `secret.key` every stored
credential (repository tokens, KRE refs) is unreadable; without
`licence.json` the licence record is gone; without `certs/` the
private keys are gone; without `imported-evidence/`/`remote-runs/`
the evidence files referenced by history are missing (rows survive,
files 404).

### 16.2 Consistency

Stop `arktos-cryosphere-web` (or use SQLite's online backup
— `conn.backup()`, which is what `toctl backup` does internally
with `VACUUM INTO`-class consistency) before copying the `.db`.
WAL files must be checkpointed or copied together.

### 16.3 Restore procedure (tested)

```bash
# on the SOURCE — live-safe DB backup
python3 -c "import sqlite3; s=sqlite3.connect('data/testorchestrator.db'); \
            d=sqlite3.connect('backup.db'); s.backup(d)"
tar -czf to-backup.tar.gz --exclude='testorchestrator.db*' data/ config/

# on the TARGET — same-version package installed (§4.2), services stopped
toctl recover --from to-backup.tar.gz --into /var/lib/arktos-cryosphere
# or manually: unpack, restore modes (certs/ 0700, *.key/credentials 0600)

TO_INSTANCE_DIR=/var/lib/arktos-cryosphere venv/bin/python -m testorchestrator db-upgrade
```

**What must change when the host/URL differs**: `web.env`
(`TO_INSTANCE_DIR`, `TO_SECRET_KEY`), `buildbot/master.cfg` + the
`buildbot_*` settings if the master
moved, `advertised_base_url` + `external_host` for a new DNS name,
and the Cheroot listener/certificate settings under **Network &
certificates** (§4.9). If `TO_SECRET_KEY` differs, every user session
is invalidated — nothing else breaks.

**Worker reconnection**: remote Buildbot workers reconnect outbound to
the configured controller PB host/port automatically. Update that
host or port in each worker's local configuration only when the
controller moved, then restart the worker service. Runner records and
per-worker password references come back with the database; a worker
that stayed up through the outage reconnects when the master returns.

### 16.4 Verified restore evidence

The documentation environment was backed up live (SQLite online
backup + file copy), restored into a second instance dir, and booted
against the same package: sign-in, full execution history, release
scope, and licence state all present — **no reconfiguration needed
when only the directory location changed**.

![Restored instance — execution history intact](Screenshot-Doc/admin/dr-restored-executions.png)

![Restored instance — release + scope intact](Screenshot-Doc/admin/dr-restored-release.png)

## 17. Storage lifecycle and capacity

Every folder in the data directory has a different job. Some you must
never touch, some the server can rebuild by itself, and some are
temporary. This table tells you which is which, in plain words.

| Folder or file | What it is, in plain words | Can I delete it? | How it is cleaned up |
|---|---|---|---|
| `testorchestrator.db` | the database — everything the server knows: projects, runs, users | **never** — deleting it loses everything | shrinks only through the backup/vacuum flow |
| `licence.json`, `secret.key`, `certs/` | the licence, the master key, and the certificates. Example of the worst loss: without `secret.key` every stored password becomes unreadable forever | **never** | does not grow; needs no cleanup |
| `bindings/` | local copies of the connected git repositories | you can — the server re-downloads them on the next sync — but it wastes time | rebuilt by re-sync |
| `imported-evidence/` | result files you imported from outside | only through the prune tool | `toctl evidence-prune` removes orphans only |
| `remote-runs/` | the working files of executions | only through the prune tool | evidence-prune for orphans; folders a run still uses are kept |
| `import-staging/` | half-finished imports — temporary by design | yes, abandoned ones expire on their own | automatic expiry, see §9.4 |
| `buildbot/` | the job runner's own bookkeeping | no — managed by the job runner itself | managed by master |
| `workspaces/` (on worker) | scratch folders for runs in progress — temporary | yes, but only folders of runs that already stopped | worker-side housekeeping |
| `payload/reporting-labs/gen-*/` | regenerated report output — a new folder per regeneration | old generations only | automatic pruning, see §9 |
| service logs (`journald`, `data/*.log`) | diagnostic logs — what the services did | rotate, don't delete the active one | journald rotation; the in-app operational evidence log uses per-category archive-first retention |

Automatic: archive-first operational-log retention after administrator
review, report-generation pruning, import-staging expiry.
**Manual**: evidence orphans (`toctl evidence-prune` — dry-run
first), worker workspaces, OS log rotation.

![Data-dir footprint on the doc install](Screenshot-Doc/admin/storage-layout.png)

![`toctl evidence-prune` dry-run output](Screenshot-Doc/admin/evidence-prune.png)

Backup ≠ export ≠ pruning: backup preserves *everything* for
restore; export publishes selected evidence to a repo; pruning
*deletes* unreferenced files. Don't prune to "save" a backup.

## 18. Worker maintenance and failure recovery

| You want to… | Supported procedure — example |
|---|---|
| take a worker offline safely | Click **Drain** on its runner row. New work stops; work already running finishes. Then stop the worker process. Example: drain before patching Windows. |
| restart a worker during an active execution | The portal holds the lease while heartbeats continue. If the lease expires, the execution becomes **`UNKNOWN`** — it is never silently run twice. Inspect it and rerun manually. `UNKNOWN` still holds the runner capacity slot until resolved. |
| restart the Buildbot master | Buildbot state is durable under the Buildbot home. Workers reconnect when the master returns; running executions follow the same lease/interruption evidence rules and are never silently duplicated. |
| clean up a stale registration | A stopped worker shows an old last-seen heartbeat (over about two minutes means not live). Nothing is auto-purged — edit or delete the runner record deliberately. |
| recover from interrupted result transfer | The worker keeps the run directory. Results stay `UNKNOWN` or `running` until transfer finishes or the lease expires — a partial transfer is never marked passed. |
| replace a worker host | Drain → decommission → register the new runner (§12.1), reusing `kre=<label>` so runtimes rebind automatically. |
| update the worker | Run the new bundled installer over the existing install. Identity and credentials are preserved, so no duplicate target appears. |
| decommission a worker | Drain → stop → delete the runner record → remove the host's credentials file and `workspaces/`. Re-issuing the worker password revokes the old one after reconfiguration (§12.1 step 2). |

Not implemented: automatic worker updates, auto-drain on version
mismatch, re-dispatch of `UNKNOWN` executions — each is a manual,
audited decision by design.

### 18.1 Retry policy after worker loss

When a worker connection drops mid-run, Buildbot resubmits the
buildrequest automatically — Arktos Cryosphere does not allow an
uncontrolled relaunch. Before any retry build runs, the `prep` step:

1. **Counts the attempt** in a per-execution ledger
   (`.to_exec_attempt_<id>` in the builddir) and enforces the
   configured policy — `retry_enabled` (default true) and
   `max_attempts` (default 3, counting the original launch), settable
   per run in `run_config`.
2. **Resolves the prior attempt**: the recorded exec pid is checked
   against `TO_EXEC_ID` in `/proc/<pid>/environ`. A matching orphan is
   terminated and its death is **confirmed** (procfs gone) before the
   build proceeds. A live pid whose marker mismatches or is
   unreadable blocks the build — no relaunch while the original
   attempt's liveness is unresolved.
3. **Blocks** with `TO_RETRY_BLOCKED` (exit 70) on any violation:
   the execution becomes `UNKNOWN`, keeps its reservations, and
   appears on the **Reconciliation** queue — never a silent relaunch,
   never a freed slot.

**Warning — retries can repeat side effects.** Stopping an
interrupted attempt cannot undo test actions it already performed
(releases created, emails sent, records written, external systems
mutated). A retried run may execute some or all of those actions
again. For suites with non-idempotent side effects, set
`retry_enabled: false` in the run configuration — an interrupted
attempt then always lands on Reconciliation for a human decision
rather than re-running automatically.

**Windows workers never auto-relaunch.** Confirmed-termination of an
orphaned prior attempt cannot be implemented safely on Windows (no
`/proc` environ contract), so automatic retry is *disabled* there by
policy — enforced twice: the exec spec forces
`retry_enabled=false / max_attempts=1` regardless of run_config, and
the Windows `prep` step (PowerShell attempt counter,
`.to_exec_attempt_<id>`) exits 70 with `TO_RETRY_BLOCKED` on ANY
attempt > 1. An interrupted Windows run therefore becomes `UNKNOWN`
with reservations held — reconcile it in the portal; the interrupted
process may need manual termination on the worker host. This is a
deliberate fail-closed choice, not a missing feature.

## 19. Credential and certificate lifecycle

Every secret the system uses, where it lives, and what replacing it
looks like — in plain words, with examples.

| Secret | Where it lives | How you replace it | Does anything need a restart |
|---|---|---|---|
| Repository deploy key or token | in **Credentials**, encrypted under the master key | edit the credential; repositories pick it up at the next sync — example: rotate a leaked git token in one place and every binding heals | no |
| Buildbot worker PB password | encrypted in the secrets store and materialized only into the master's protected `secrets.json`; the runner row stores the reference | **Infrastructure → Manage → Issue password** — copy the one-time plaintext to the worker; the old password stops working when Buildbot reconfigures | worker reconnects with the new password; no portal restart |
| Buildbot controller API credential | encrypted secrets-store row referenced by `buildbot_credential_ref`, materialized into the master's protected `secrets.json` | system-managed rotation/repair flow; do not paste it into user credentials or documentation | Buildbot master reconfigures; no manual edit of `secrets.json` |
| Katalon licence / API key | either a scoped `runtime` credential in the encrypted store or a legacy credential file on the target, depending on the runtime configuration | rotate the referenced credential or replace the target-side file according to the configured licensing mode | the next run picks it up; already-running jobs are not rewritten |
| TLS certificate | `data/certs/` plus the certificate settings | **Network & certificates** → generate or import → Apply — if the new setup breaks, it rolls back to the last working one by itself | applies in stages, no manual restart |
| `TO_SECRET_KEY` | `web.env` | only if you accept that everyone is logged out at once — example: after a suspected leak | web |
| `secret.key` | `data/secret.key` — **the master key for every stored secret** | there is no rotation — losing it means typing every credential in again, so it must be in every backup | n/a |

After a restore: every stored secret returns intact **only if**
`secret.key` was backed up — the DB alone cannot decrypt them.

### 19.1 Private-repository access — three separate auth contexts

Each is configured and consumed separately — do not conflate them:

| Stage | Where you configure it | How it is used — example |
|---|---|---|
| Portal-side git operations (binding sync, case/suite listing) | a stored `user:token` SecretRef for HTTPS, or host SSH configuration | Only the portal backend uses it. Example: press **Sync** and the portal fetches the repository. |
| Worker-side source checkout | `git_ssh_key_path` on the runtime — a path **on the worker** | The worker uses that local key for its SSH checkout. The key material never crosses the wire. |
| Evidence publishing | `publish_repo_url` plus the publish credential on the portal | The portal writes, reads back, and deletes a probe before publishing real evidence. |

Worker-side prerequisites — the portal cannot provision the deploy
key. The administrator must:

1. Install a keypair on the **worker host** and authorize its public
   key on the repository host (deploy key / SSH access).
2. Supply the key's on-worker path as `git_ssh_key_path` in the run
   configuration — the spec references the *path*, never the material.
3. Keep the repository host in the worker's `known_hosts` — SSH host
   verification stays ON.

Rotating the key material at the same path is invisible to the portal
— re-verify after rotation; the worker is the source of truth for key
validity. Portal-side secret-rotation coverage does NOT extend to
worker key changes.

Verification semantics: "source binding resolved" proves **portal**-side
access only — remote capability additionally requires an `ssh://` /
`git@host:` binding, an eligible worker, and a verified engine on it;
the worker launch-verifies its own access. The publishing write probe
is a *verification* operation (marker ref created/read/deleted) — an
execution's evidence export is a different, later operation.

## 20. Version and upgrade matrix

Each row is one upgrade path that was really tested, not just planned.
"Verified" means the exact steps were executed against the release
package and the outcome was recorded.

| Upgrade path | Platform | How it was proven | What the database migration did | What you should know |
|---|---|---|---|---|
| fresh → 2.5.1 | Linux | **[verified]** fresh install plus same-version reruns, network listener apply and rollback | migrations apply cleanly; running them twice is safe | re-running the installer keeps your job-runner credentials, `web.env` secrets, certificates and network settings |
| 2.5.1 → 2.6.0 | Linux | **[verified]** real 2.5.x data upgraded: 7 migrations applied, every pre-existing row preserved | new columns for runtime kinds, user timezones, resource/queue/CI-API | a backfill bug (`notified_at`) was found and fixed during this verification (`docs/acceptance-2.6.0.md`) |
| 2.6.0 → 2.6.0 | Linux | **[verified]** same-version reinstall: services stopped, package re-run; program files replaced, everything else preserved | none needed | the standard patch/refresh path |
| 2.6.0 → 2.7.0 | Linux | **[verified]** production-like cell, real seeded data: users, projects, credentials and repository bindings all preserved, stored secrets decrypt after the upgrade, zero stray processes. The first pass caught and fixed a real defect: a service missing from the documented stop list survived and blocked the copy — the installer now defends itself | schema migrates automatically on first start | the installer stops services itself and refuses to write while anything still uses the program folder — see §8.4 |

Rules for future upgrades: **back up `data/` first** (§16).
Re-running the installer on the same directories performs the
in-place upgrade; running an app directly from an **extracted
tarball root** is *not* an install. Rollback = restore the
pre-upgrade backup; there are no downgrade migrations.

## 21. Incident runbooks

Symptom → first checks. Exact commands/paths, no database surgery.

Each row is one problem. Read the steps left to right — each arrow is
the next thing to check when the one before looks fine.

| What you see | What to check, step by step |
|---|---|
| The portal does not open at all | is the web service running: `systemctl status arktos-cryosphere-web` → its recent log: `journalctl -u arktos-cryosphere-web -n 50` → is the port it should listen on free → are the certificates in `data/certs` still valid |
| A worker does not appear in the list | is its process alive on the worker machine → can it reach the controller Buildbot PB host/port configured in the worker service → is its worker name/password correct → does the master log show an unauthorized or duplicate login → read the worker log and use **Test** on the runner row |
| A job sits in `queued` forever | is dispatch held for licensing (**Administration → Licence** — the held queue needs a licence plus **Resume dispatch**) → is there a live worker whose label matches, for example `kre=<label>` → are the worker's slots full (concurrency on runner + runtime) → does the schedule's overlap policy block it |
| Katalon stops before any test runs | is the executable path correct **on the worker** → are file permissions right → `Activation failed` means the worker's own Katalon licence is missing → the remote run log shows the exact exit |
| Run finished but results are missing | look in the worker's run directory → transfer errors in Buildbot master/worker logs → the `remote-runs/` evidence folder → the execution row state (`UNKNOWN` means the transfer chain broke) |
| reportingLabs report generation fails | `report_status` on the execution → the generation log → does `import reporting_labs` resolve from `payload/3rdparty/` → is the `reportinglabs_enabled` setting on → is the input evidence actually present |
| An import cannot be confirmed | the candidate row's state → has the staging checkout expired → is a per-item decision waiting (duplicate/ambiguous) → importer errors in the operational log |
| The disk is filling up | measure first: `du -sh data/*/` → expired candidates in `import-staging/` → workspaces on workers → old report generations `reporting-labs/gen-*` → journald size → `toctl evidence-prune` dry-run before any real prune |
| Everyone gets `403` | are people browsing the configured host name instead of a bare IP — `allowed_hosts`; the loopback-only gate is on until `setup_completed` + `external_enabled` |
| Everyone is logged out after each restart | `TO_SECRET_KEY` is unset or changed — pin one fixed value in `web.env` |
| Executions show `UNKNOWN` | the run outlived its lease — read the run log, verify what happened on the worker, then rerun deliberately; the slot frees once you resolve it |

## 22. Secrets, credentials and scope settings

### 22.1 What the secret store is

Credentials — API keys, passwords, tokens — live in the **secret
store**, encrypted at rest, never written to logs, never returned to
the browser after saving. Forms that reference a secret store only
the secret's **name**; the value is write-only through the UI.

### 22.2 Scope settings

Each secret carries a **scope** declaring where it
may be used — for example only for git repository access, or only
for SSH dispatch. Scope enforcement happens **at association time**:
when you attach a secret to a binding, runtime or target, the product
checks the secret's scope allows that use and refuses mismatches with
a clear message.

Secrets created before scope enforcement existed carry a `migration_pending` marker until
an admin reviews and saves their scope. They keep working meanwhile —
migration never breaks existing associations — but the admin UI lists
them for review.

### 22.3 Operating rules

1. **Never** paste secrets into test data, environment files, or any
   repository content — artifacts collect repository content and the
   exposure scan treats secret-shaped strings as fatal.
2. Rotate credentials by editing the secret in place — associations
   follow automatically, no re-wiring needed.
3. Prefer separate secrets per purpose over one powerful secret —
   scopes make misuse structurally impossible.
4. Audit events cover secret creation, edit and association — review
   them periodically.

---

## 23. Dependency preparation (`deps_prepare`) — security and operation

### 23.1 What it is

Node.js framework tests (Jest, Postman/Newman, Bruno) usually need
their npm dependencies installed before the test tool can run.
**deps_prepare** is the controlled step that installs them with
`npm ci` on the execution target, before the test tool starts.

### 23.2 The security trade-off — read this first

`npm ci` runs **without** `--ignore-scripts`. Dependency install
scripts (`preinstall`/`postinstall` and friends) execute on the
target with the worker's privileges. This is deliberate — many
legitimate packages require their install scripts — and it means:

> **Enabling deps_prepare for a repository means trusting that
> repository's entire dependency tree with code execution on the
> runner.**

The controls around that risk:

| Control | What it does, in plain words — example |
|---|---|
| Role gate | Only a **test manager or admin** can set or change `deps_prepare`. Example: a tester cannot turn dependency installation on for a run. |
| Audit event | Every preparation writes an audit event **including the lockfile hash**. Example: you can prove afterwards exactly which dependency tree was installed. |
| Lockfile required | Preparation is refused without `package-lock.json`; npm ci without a lockfile is never attempted. Example: commit the lockfile, then rerun. |
| Timeouts | The step is bounded — default 600 seconds, adjustable per run as `deps_timeout`; the ssh/buildbot hard caps still win. |
| Explicit failure | If preparation is off and dependencies are not vendored, the run fails with a clear message instead of a confusing downstream error. |
| Vendored exception | If `node_modules` is committed in the repository, no install runs at all. This is deliberate: vendored dependencies are reviewed repository content. |
| Schedule visibility | The schedule form shows the deps_prepare state, so a scheduled run does not hide whether installation will happen. |

### 23.3 Where it applies

- **Dispatch (running tests):** deps_prepare defaults ON for node
  framework runs.
  `deps_prepare=false` in the run config turns it off for that run.
- **Native Jest collection:** runs the same preparation, because the
  collection executes the framework tool which needs the dependencies.
  Collection is already the approved repo-code execution path — but
  note it runs **only on an explicit admin action** from the framework
  project page, never on automatic rediscovery and never from a
  schedule. The same role gate, audit event, timeout and lockfile
  controls apply.
- **Static discovery and import preview:** never prepare, never
  install, never execute — they are parse-only, always.

### 23.4 Operating guidance

1. **Prefer vendored `node_modules`** for high-assurance environments:
   commit the dependencies, disable deps_prepare, and no install
   scripts ever run.
2. **Pin your lockfile review** into the repository workflow — the
   audited lockfile hash is only useful if lockfile changes are
   reviewed before merging.
3. **Treat runner hosts as exposed** to the dependency tree: keep
   them isolated, without access to production systems or
   credentials. See the hardening chapter.
4. **Watch the audit log** for `deps_prepare` events; an unexpected
   lockfile hash means the dependency tree changed.

### 23.5 Troubleshooting

| What you see | Why it happened | What you do — example |
|---|---|---|
| `deps_prepare requires a lockfile` | The repository has no `package-lock.json`. | Commit the lockfile (`npm install` writes it) or vendor `node_modules`. |
| `deps_prepare is off` failure | Preparation is disabled and the repository does not vendor dependencies. | Enable it for the run as a test manager/admin, or vendor dependencies. |
| preparation timeout | The dependency tree is large or the network is slow. | Raise `deps_timeout` for the run, or vendor dependencies. |
| audit event shows wrong lockfile hash | The lockfile changed upstream. | Review the lockfile diff before allowing further runs. |

---

## 24. KRE licensing modes — and the licensed-key exposure statement

### 24.1 The three modes

A Katalon Runtime Engine (KRE) runtime declares its licensing mode
explicitly. The mode is set on the runtime connection and cannot be
left ambiguous:

| Mode | What it means, in plain words | What you configure — example |
|---|---|---|
| `online` | Katalon checks the licence over the internet, against Katalon's own server | the API-key credential stored in **Credentials** |
| `offline` — shown in the UI as **offline — machine-bound .lic** | the engine uses real licence files Katalon issued for that machine — no internet needed | the `.lic` files placed on the runner itself — no API key at all |
| `private` — shown in the UI as **private — API key + private license server** | the engine asks *your own* licence server instead of Katalon's | the server address, e.g. `https://licenses.example.com`, plus its credential |

Runtimes created before licensing modes existed migrate to `online`
unchanged — their behaviour is identical.

### 24.2 Licensed-key exposure statement

> **Security notice — read before deploying licensed cells.**
>
> During the 2.7.0 acceptance cycle a Katalon license key was exposed:
> it appeared in test artifacts processed by the pipeline. The key is a
> **floating license** and could not be rotated — rotating it would
> invalidate every existing Katalon installation using it.
>
> Consequently:
>
> - Current builds ship a **dispatch pre-flight guard** that blocks any
>   execution that would present the licensed key on a target, before
>   anything is staged — the exposure cannot recur through the product.
> - The **licensed acceptance cells were not run** in that historical
>   acceptance cycle: the SSH-credentialed cell, the POSIX
>   private-license-server cell, and the two-session overlap cell remain
>   **blocked by owner decision** in the documented lineage. This is not
>   live licensed-KRE acceptance evidence for 2.9.0.
> - Any deployment that needs live KRE execution must resolve the
>   license exposure with Katalon first — the guard stays in place
>   regardless.

### 24.3 Configuring offline mode — step by step

1. Obtain `.lic` files from Katalon for the machines that will run KRE.
2. Copy them to the runner host — the exact directory depends on the
   KRE version; check Katalon's offline-activation documentation.
3. In Administration → Settings → Workers & runtimes, edit the KRE runtime and set **Licensing
   mode** to `offline`.
4. Save. The readiness probe re-checks the runtime; offline mode does
   not require an API key, so the key field is not consulted.

**What if it doesn't work:** probe failures in offline mode are almost
always missing `.lic` files or wrong file permissions on the runner —
check the probe output on the runtime page before anything else.

### 24.4 Private license server

Set the mode to `private` and fill in the license server URL. The URL
must be HTTPS in production. The readiness probe validates against
your server; a self-signed private server certificate must be trusted
by the runner host's certificate store — the product does not probe
around certificate validation.

---

## 25. System operations pages — control reference

### 25.1 Backup

The backup page offers **Create & download** for administrators. It builds
one encrypted `.tobackup` archive containing product configuration, the
Arktos Drumlin database table set and bytes for Drumlin objects on the
default local product-data destination, then downloads it in one step. The
passphrase encrypts the archive and cannot be recovered later. The page shows
the row count for every included section, the exclusion list and a prominent
warning when Drumlin bytes reside outside the default local destination.
**Upload & validate** decrypts and authenticates an archive without restoring
it: format and size bounds, AEAD integrity, section/file checksums, Test
Management completeness and version compatibility. Always validate an archive
before trusting it as your restore source.

### 25.2 Restore

The validation preview lists the archive sections and row counts. **Apply
restore** replaces the restorable configuration and Arktos Drumlin content in
one database transaction; the pre-restore state is itself backed up
automatically first when replacing an existing installation. Restore revokes
restored sessions and bearer credentials, marks infrastructure for renewed
verification, and writes restore evidence. It does not rewrite immutable
audit, validation or Orchestrator execution history. *Common mistake:*
restoring while executions are active — the product refuses replace mode in
that state; wait for them to finish or cancel them first.

### 25.3 Operational logs, evidence retention and log export

The operational logs page is the administrator-only read-only view of
structured component events. It filters by every severity (`debug`, `info`,
`warning`, `error`, `critical`), component, category (`system`, `dispatch`,
`execution`, `report`, `worker`, `auth`, `config`, `storage`, `audit-system`),
message text and date range. Rows show the local time with zone plus sequence
number, fixed event code and correlation context; rows predating the evidence
chain are visibly marked **legacy, pre-chain**. Live tail is optional and the
CSV/JSONL export actions cover all rows matching the current filters, never
only the rendered page.

**Retention, archive and legal hold** opens the evidence-log control page.
Use it to configure per-category retention and the archive destination,
confirm upgrade-carried retention with a reason, enable or disable legal
hold, inspect verified archive batches and failures, write chain seals, start
background integrity verification, and inspect structured-output buffering
against its configured cap, overflow drops, last success and delivery
errors. The chain-start and verification rules — including the documented
`operational.chain_started` head and the external anchoring limitation — are
described in §7.5 and `docs/external-logging.md`.

The separate log export page downloads a diagnostics bundle — logs,
configuration with secrets redacted, versions — for support. The bundle
never contains secret values.

### 25.4 Reporting and retention settings

The reporting settings page carries the system-wide retention
defaults: `retention_artifact_days` (how long run artifacts are
kept) and `retention_metadata_days` (how long execution records are
kept — always ≥ artifact days, since metadata is the index to the
evidence). **Save settings** applies them; projects can override
per-project (§B.1). Empty means the system default.

### 25.5 Secrets administration

The secrets page lists secret names — never values. **Store
encrypted** saves a new secret: name, kind, value (write-only).
**Save scope** records where the secret may be used (§8.2) — secrets
created before scope enforcement existed show `migration_pending` until their scope is
reviewed and saved here.

### 25.6 Runtime wizard

The runtime wizard walks runtime creation step by step: kind,
transport, executable, framework selection. **Save runtime** creates
the connection; the readiness probe starts automatically after.
*Common mistake:* pointing the executable at the framework
entry-point (`/usr/bin/pytest`) instead of the interpreter for
Python-family runtimes — the edit form validates this and explains
the correct value.

For **KRE (desktop engine)** runtimes the wizard also carries the
licensing fields (§24): the licensing mode (`online`, `offline`,
`private`), the credential reference, the private license server URL
when applicable, and the **Katalon organization ID**. Enter the
numeric organization ID when — and only when — the licence is
assigned to a specific Katalon organization; the runtime then emits
`-orgID=<id>` on every activation. The same fields are editable later
on the runtime edit form, so a licence reassignment does not require
recreating the runtime.

The advanced runtime editor stores the chosen framework in the
`runtime_kind` field. The exact choices shown in the picker are:
**KRE (desktop engine)**, **Playwright Test (Node.js)**, **Cypress E2E
(Node.js)**, **Robot Framework (Python)**, **pytest (Python)**,
**Behave BDD (Python)**, **GoogleTest (C/C++)**, **Postman (Newman /
Postman CLI)**, **Bruno (bru CLI)**, and **Jest (Node.js)**.

### 25.7 Initial setup

The setup steps run on first boot: admin creation, network,
verification. **Run verification** re-checks the step's requirements
and reports exactly what is missing — a green verification per step
is required before the system serves traffic.

### 25.8 About

**Administration → About** appears directly after **Licence** in the
Administration sidebar and opens the product, company, version and build
information as a full page. The page gives a concise explanation of the
Cryosphere, Drumlin and Firn names and shows whether each module is
currently switched on or off. That sidebar entry is the canonical
navigation location and is not duplicated in the user menu; `/about`
itself remains an authenticated all-role page.

There is deliberately no separate About card under **Administration →
Settings → General**. The legacy `/system/about` address redirects
administrators to the canonical shared About page rather than exposing a
separate settings-specific page. About is informational only and does not
alter licensing or module availability.


### 25.9 Validation support

**Administration → Settings → Validation** is the administrator-only system
evidence hub. The system-information panel shows the running product version
and build/source revision, database type and version, schema revision,
Python/runtime platform, enabled module states and the SHA-256 hash of the
current canonical configuration baseline. Record these values in the customer
validation file for the exact installed build.

**Verify installation now** checks every file listed in the build-generated
`release/installation-manifest.json` at the same relative path in the
installed payload. `pass` means every listed file exists and matches its
SHA-256 checksum; `fail` lists missing or mismatched payload files; `error`
means the manifest itself is unavailable or invalid. Instance data, logs,
certificates, backups, uninstaller-generated files and customer-created files
are deliberately outside the payload manifest. The manifest is checksum
evidence, not a separately signed manifest: verify the outer release package
checksum obtained through the controlled release channel before installation.
Every verification run creates immutable evidence and a pass/fail audit event.

**Download validation pack** produces a zip containing the shipped intended-use
statement, functional-specification context, pre-filled audit/signature/log
risk assessment, installation and operational verification procedures,
traceability matrix, release-impact classification, known issues, third-party
component inventory, supplier statement, ALCOA+ mapping and changelog, plus a
generated current event catalogue and the automated-test-by-requirement index.
The focused automated validation regression source and its machine-readable
traceability index ship under `tests/` in the release payload. They are release
evidence and controlled regression source; re-running them requires a
disposable test environment with the test-runner dependencies and must never
be run against production data.

Configuration baselines are exported from the same page. A baseline is a
canonical JSON snapshot of service, module, integration, audit and
validation-relevant product configuration; secret/credential payload values
are not serialized. Download the JSON for retention, then after an upgrade or
controlled configuration change compare either the stored baseline or an
uploaded baseline file with the current configuration. The comparison is
audited and lists every added, removed and changed scalar by table, row and
field. Treat every difference as validation impact to review, even when the
difference is an expected upgrade default.

Periodic review generation accepts the review start and end. The printable
report contains current users and roles, audited user/role/access changes,
configuration changes, signature counts by meaning, audit-review coverage,
audit and operational-log integrity verification history, alarms with their
acknowledgement/resolution detail, backup/restore events and open exceptions.
Event sections are evidence, not a truncated screen preview; choose a period
appropriate to the installation volume. The report is immutable once generated
and can be signed once with the fixed **Reviewed** meaning after fresh
re-authentication. The signature panel and printout show signer, UTC time,
meaning, optional comment, content hash and authentication method.

Every successful restore creates a restore evidence report in the restore
transaction. It records mode, actor, time, backup creation time, backup product
version/schema revision, restored and skipped sections and warnings. Automatic
post-restore chain verification is asynchronous: the report first shows
`pending`, then the background verification result is attached terminally.
Do not file the report as complete while it remains pending.

The same validation operations are exposed to administrators through the
versioned REST API and generated OpenAPI document; browser and API flows use
the same service and write the same audit evidence. These controls support the
customer validation procedure; they do not claim regulatory certification.

---

## 26. Quick-start — first installation in thirty minutes

For a first evaluation on a single Linux host:

1. **Verify the package.** Download the tarball and its `.sha256`
   file; run `sha256sum -c` — it must print OK. Never install an
   unverified package.
2. **Extract** into a scratch directory and run
   `sudo sh install.sh --yes` inside it. Defaults: payload
   `/opt/arktos-cryosphere`, data `/var/lib/arktos-cryosphere`.
   For custom locations use `--data`/`--config` — existing data is
   always preserved (in-place upgrade is the same command).
3. **Check the services.** `systemctl status arktos-cryosphere-web` —
   all units active. The installer prints the exact unit names.
4. **Open the portal** at the configured address and complete the
   setup steps — each needs a green **Run verification** (§25.7).
5. **Create the first admin**, sign in, and set the network
   configuration if the portal must be reachable from other machines
   (§B.23 — validate certificates before applying).
6. **Register a runtime.** For a first evaluation the local worker
   is already there; the runtime wizard (§25.6) adds framework
   runtimes. Readiness probes run automatically.
7. **Hand over to the users** — the User Manual quick-start takes
   them from sign-in to their first run in fifteen minutes.

*What if it doesn't work:* the three most common first-install
problems are port already in use (change ports in network config),
certificate mismatch (validate before applying — §B.23), and a
runtime probing failed because the framework tool is missing on the
host (the probe output names the exact missing executable).


---

## 27. 2.8.0 installation, upgrade, and payload verification notes

The supported distribution contains the Linux tarball and `.run` installer,
the unsigned Windows controller installer, corresponding Buildbot source
archive, checksums, manifests, licenses, and release notes. Verify every
download against the published `SHA256SUMS.txt` before installation.

The final 2.8.0 artifacts were installation-verified through the intended
paths with these required properties:

- installed identity reports version `2.8.0` and the final build revision;
- existing `web.env` / `testorchestrator.env`, Buildbot `secrets.json`,
  `targets.json`, and the instance secret key are preserved;
- the database migrates only through the Alembic chain;
- web, worker, Buildbot master, and embedded workers start and reconnect
  after a controlled restart;
- the Windows embedded Python runtime includes the required pywin32 modules;
- a bounded real execution completes and its artifact hashes validate.

The Windows installer is **unsigned**. Expect SmartScreen/unknown-publisher
warnings. Verify the SHA-256 hash; do not disable operating-system protections
or treat the package as publisher-signed.

For replacement installation, stop the controlled services first. The
installer refuses to overwrite a busy payload tree and refuses unsafe
downgrade/replacement when the active database cannot be assessed. Preserve
the rollback copy and configuration backup until the replacement has passed
service and execution smoke checks.

## 28. Runner capacity and framework project-root operation

A runner's **maximum slots** control how many concurrent Buildbot slots it may
use. Editing the value in the portal updates the generated Buildbot target
configuration; you do not edit generated `targets.json` by hand. After changing
capacity, open the infrastructure page and confirm the runner row shows the new
value. Running executions are not killed merely because capacity is reduced;
new dispatch obeys the generated configuration.

![Runner capacity on the infrastructure page](shots/ad28-infrastructure-capacity.png)

Python-framework discovery and execution use the configured **framework
project root**, not merely the repository checkout root. This matters for
nested pytest, pytest-bdd, and behave projects. If tests are discovered but
cannot run, check that the same relative root is configured, exists in the
checked-out revision, and is readable on the selected runner. Paths containing
spaces or non-ASCII characters are supported; do not rename them as a
workaround.

## 29. SSO, LDAP, and Active Directory administration

Open **Administration → Settings → SSO & authentication** to configure providers.

![SSO and authentication administration](shots/ad28-sso-providers.png)

### 29.1 Provider types

- **OpenID Connect** — issuer, client ID, client-secret reference, preset,
  and claim mapping.
- **SAML 2.0** — SP-initiated login with IdP SSO URL, entity ID, signing
  certificate, and assertion validation. IdP-initiated unsolicited responses
  are rejected in v1; persistent NameID is required.
- **LDAP / Active Directory** — LDAPS server, bind identity, search base,
  user attribute, directory type, certificate trust, and optional group-to-role
  mapping.

Store passwords and client secrets through the secret store references offered
by the UI. Do not place secret values in description fields, notes, screenshots,
or ticket text.

### 29.2 LDAP/AD configuration procedure

1. Create the provider disabled.
2. Enter the LDAPS host, port, base DN, user attribute, and search-bind secret
   reference. Use a least-privilege search identity; it needs directory search,
   not domain administration.
3. Configure certificate trust explicitly. Hostname verification remains
   enabled; the certificate name or SAN must match the host users connect to.
4. Save and use the provider's test/search action. Confirm expected users and
   groups are found before enabling login.
5. Configure group-to-role mapping only after confirming the exact group DNs
   or identifiers used by the directory.
6. Enable the provider, then test a positive login, wrong-password rejection,
   disabled-account rejection, a user outside the mapped groups, and recovery
   after a controlled directory outage.
7. Only consider enforce-SSO after break-glass administrator access and all
   required user mappings have been verified.

Unknown-CA and hostname-mismatch failures are expected rejection behavior, not
connectivity bugs. Do not solve them by disabling validation. An unreachable
directory must fail within the bounded connection timeout; investigate network,
firewall, or directory health rather than repeatedly retrying logins.

2.8.0 release acceptance covered the final LDAP/AD behavior through the Linux
product path. A separate Windows-hosted LDAP smoke is an accepted coverage gap
and is **not** claimed as passed.

## 30. PostgreSQL database operations

Open **Administration → Settings → Database** for backend status and the supported PostgreSQL
workflow.

![Database administration](shots/ad28-database.png)

The workflow is deliberately staged:

1. **Configure** the PostgreSQL connection and TLS mode. The password is stored
   in the secret store and redacted from the page and logs.
2. **Test connection** and correct host, port, certificate, authentication, or
   database-name errors before continuing.
3. **Initialize** the target through the real Alembic migration chain. A
   populated, unmanaged, or incompatible target is refused rather than
   overwritten.
4. **Migrate SQLite data** only after a current backup. The copy enters
   maintenance mode, copies tables in dependency order in one transaction,
   verifies row counts, and realigns integer sequences. Failure rolls back and
   preserves diagnostics without exposing the password.
5. **Activate** PostgreSQL explicitly only after migration verification. The
   SQLite source is preserved; it is not deleted by activation.
6. Restart the services through the supported mechanism and verify portal
   health, worker connectivity, migration revision, and a bounded execution.

PostgreSQL backup and restore must use PostgreSQL-native tools appropriate to
the deployment. Do not treat the preserved SQLite file as a PostgreSQL backup.
If activation fails, keep maintenance mode in place, preserve both databases,
and follow the rollback/runbook instructions rather than manually editing rows.

## 31. Object-storage artifact stores

An object-storage artifact store keeps **result file bytes** durable after a
worker workspace is removed. Execution state, parsed results, artifact
metadata, checksums, and store references remain in the Arktos Cryosphere
database. Git publication is a separate optional publication path and never
replaces primary artifact storage.

### 31.1 Behavior and validation boundary

New writes go to the project's first **active**, non-retired destination. Keep
exactly one destination active for a project unless you have deliberately
verified the ordering you want. A newly saved or edited destination affects
**new executions only**; historical artifacts keep their recorded destination
and object key.

Object keys are execution-scoped and idempotent:

```text
<optional-prefix>/<project-id>/<execution-id>/<attempt>/<artifact-relative-path>
```

Writing the same execution again uses the same key, so a retry overwrites the
same object instead of creating duplicates. After upload the size is checked;
downloads also verify the recorded SHA-256 before content is served. Object
retrieval is staged through a bounded temporary file under the instance — not
in a report directory — and the temporary file is removed after the response.

| Provider choice | Protocol used | Validation boundary |
|---|---|---|
| Amazon S3 | S3 API through the approved bundled `boto3`/`botocore` dependency; standard AWS endpoint unless an advanced endpoint override is set | **[code/CI]** implemented and dependency-gated; live AWS provider acceptance is **not** claimed in this manual |
| Microsoft Azure Blob Storage | Azure Blob REST API with account-key Shared Key or SAS authentication — **not** S3 endpoint substitution | emulator-level acceptance was performed with Azurite during development; live Azure acceptance is **not** claimed |
| Google Cloud Storage | Cloud Storage XML interoperability endpoint through the S3 machinery, path-style, with HMAC `access_key:secret_key` credentials | **[code/CI]** implemented; live Google Cloud acceptance is **not** claimed |
| Other (Manual) | Explicit S3-compatible endpoint, bucket, addressing, region, credential reference, and optional custom CA | **[doc-env]** current 2.9.0 UI frames use a synthetic endpoint; historical SeaweedFS/MinIO probe evidence is documented as lineage, not universal compatibility proof |

The release-lineage S3 simulation is **SeaweedFS 4.55**. It is a useful
S3-compatible stand-in because it can run isolated on loopback with a disposable
CA and synthetic credentials. Passing SeaweedFS does **not** prove every object
service, every AWS feature, or every vendor-specific authentication policy.

The 2.8.1 regression additionally validated the manual S3-compatible
provider end-to-end against **MinIO** (`RELEASE.2025-09-07`, loopback,
TLS with a disposable CA configured through the custom-CA field): store
probe write/read/delete, activation upload of all execution artifacts
into execution-scoped keys, size+SHA-256 object verification, and — after
the local staging copy was deleted — durable download through the portal
with exact checksum equality.

### 31.2 Prerequisites

Before opening the project storage form:

1. Create the bucket or container in the object service. Arktos Cryosphere does
   not create buckets, change bucket policy, or manage object-storage accounts.
2. Give the credential the minimum permissions needed for object write, read,
   and delete in that bucket/prefix. Do not use cloud administrator keys.
3. Ensure the Arktos Cryosphere host can reach the endpoint over HTTPS. The
   certificate hostname/SAN must match the endpoint hostname.
4. If the endpoint uses a private or disposable CA, copy the CA **public
   certificate bundle** (PEM) into an administrator-approved artifact root on
   the Arktos Cryosphere host. The CA private key does not belong there.
5. Store the credential in **Administration → Settings → Credentials**. The
   artifact-store backend resolves the reference by secret **name**; the secret
   kind label is not parsed as an object-storage protocol. Use the user-managed
   secret kind your organization assigns to opaque service credentials. For
   S3-compatible storage and Google HMAC interoperability the stored value must
   be exactly `access_key:secret_key`; for Azure use the account key or SAS
   token required by the selected authentication mode. Never paste the value
   into the project storage form.

![Object-storage destination rows showing the masked credential reference](shots/ad28-storage-s3-secret.png)

In the current 2.9.0 documentation instance the seeded reference is
`docs-s3-credential`. The row displays only the masked reference; the value is
never displayed after saving.

### 31.3 Field reference — S3-compatible storage

Navigate to **Projects →** open the project **→ Results & Artifacts → Add
storage**. Select **Object storage (cloud)**, then choose the provider. For an
S3-compatible simulator or service choose **Other (Manual)**.

| Field | Documentation example | Operational notes |
|---|---|---|
| Display name | `Documentation object storage` | A UI label only; use a name operators recognize. |
| Endpoint | `https://s3.example.invalid` | HTTPS endpoint of the S3-compatible service. Do not embed username/password in the URL. `.invalid` is deliberate documentation syntax — replace it with your real endpoint. |
| Bucket | `arktos-evidence-docs` | Must already exist and be writable by the credential. |
| Key prefix | `manual-capture` | A prefix **inside the bucket**, not a local filesystem path. Use a prefix per system, environment, or tenant when sharing a bucket. |
| Region | `eu-central-1` | Required by some implementations for request signing. Use the value required by the service. |
| Credential reference | `docs-s3-credential` | Secret-store **name**. The resolved S3 value must be `access_key:secret_key`. Never paste the secret value here. |
| Path-style addressing | enabled in the example | Path-style uses `https://endpoint/bucket/key`. Leave it off when the service requires virtual-host style `https://bucket.endpoint/key`. Many loopback/compatible services are easier to reach with path-style because `bucket.localhost`-style names do not resolve. |
| Custom CA bundle | `/var/lib/arktos/evidence/tls/example-ca.pem` | Required only when the endpoint certificate chains to a private/disposable CA. TLS verification is always on; this chooses **which** CA is trusted, never whether verification happens. The path must be inside an approved artifact root. |

For **Amazon S3**, enter the bucket and region, optional key prefix, credential
reference, optional endpoint override, and optional custom CA. If the reference
is blank, the underlying AWS SDK default credential chain may apply; make this
an explicit deployment decision rather than an accident. For **Google Cloud
Storage**, the endpoint, path-style addressing, and region are pinned by the
interoperability implementation; provide the bucket, optional prefix, and an
HMAC credential reference. For **Azure**, use the Azure endpoint, container,
authentication mode, and matching account-key or SAS credential reference — do
not enter an S3 endpoint.

![Manual S3-compatible object-storage form filled with synthetic example values](shots/ad28-storage-s3-form.png)

![Credential reference, path-style addressing, custom CA, scope, and test/save controls](shots/ad28-storage-s3-advanced.png)

### 31.4 Step-by-step configuration and validation

The following procedure is current for 2.9.0. The screenshots use synthetic
names and an intentionally non-routable `.invalid` endpoint in a disposable
seeded instance; they demonstrate the exact controls without exposing a real
service or credential. Historical release-lineage network probes against
SeaweedFS, Azurite, and MinIO remain evidence for the backend protocol path,
but they are not the source of these 2.9.0 UI frames.

1. In the object service, create the bucket or container and a least-privilege
   credential with write, read, and delete permission in the intended prefix.
2. Open **Administration → Settings → Credentials**, choose **Store
   credential**, enter a reference name such as `docs-s3-credential`, store the
   value, and save. Confirm the value format required by your provider before
   leaving the page; it cannot be displayed afterward.
3. Open **Projects →** the target project **→ Results & Artifacts**.
4. Choose **Add storage → Object storage (cloud)**.
5. Select the provider. Choose **Other (Manual)** for an S3-compatible service
   that is not one of the named cloud providers.
6. Enter the display name, endpoint, bucket, optional prefix, region required
   by the service, credential reference, addressing mode, and optional custom
   CA bundle. The form shows **Step 3 — Access scope**: the destination is
   scoped to the open project, and only that project's new executions write to
   it.
7. Click **Test connection**. This probes the **unsaved** form values: bucket
   reachability, authentication, temporary object write, read-back/content
   verification, and temporary object delete. It does not save the destination,
   create the bucket, or alter existing artifacts. Correct every red row and
   test again; do not save a destination you cannot validate unless you are
   deliberately staging configuration and understand that new writes may fail.
8. If the checklist passes, re-enter or retain the same values and click **Save
   destination**. Saving validates again and then records the destination.
9. Confirm the destination row shows the expected provider, endpoint/bucket
   summary, masked credential reference, validation timestamp, and intended
   active/inactive state. Use **Activate** or **Deactivate** deliberately —
   the first active non-retired row is the effective destination for new writes.

![Saved object-storage destination row with validation timestamp and masked reference](shots/ad28-storage-s3-test.png)

10. After the next real execution, open the execution detail page and download
    one stored artifact. The download path verifies the recorded SHA-256 before
    serving content. If you inspect the bucket externally, object keys must
    start with the configured prefix followed by the project/execution/attempt
    path. Do not edit those objects outside the product.

![Destination list showing local and object storage states](shots/ad28-storage-s3-saved.png)

Successful outcome: the checklist passes, the save message says validation
passed, and the destination is available for the project's new executions. The
temporary probe object is deleted. If activation is intentional, the row becomes
the effective target for new writes; historical artifacts remain in their
original destination.

### 31.5 TLS, credential scope, and access control

- TLS verification cannot be disabled in the artifact-store backend. A custom
  CA bundle changes the trusted issuer only; hostname and chain validation
  still apply.
- `http://` endpoints are refused by default. The insecure-endpoint override is
  a test-only configuration escape hatch and is not a production procedure.
- The CA bundle path must resolve inside the administrator-approved local
  artifact roots. This prevents a project form from turning the storage backend
  into an arbitrary local-file probe.
- The destination is scoped to the project shown in **Step 3 — Access scope**.
  Only that project's new executions write there. Project/edit authorization is
  therefore part of the security boundary: do not grant storage-edit rights to
  users who should not choose where evidence is written.
- The credential value remains centralized and masked. Object-store
  resolution does not add a separate object-storage-specific secret-scope
  enforcement dimension beyond the project destination boundary. Compensate by
  using dedicated least-privilege keys per bucket/prefix, restricting project
  edit access, protecting secret names as operational metadata, and rotating
  keys when scope is uncertain.
- Secret rotation is done in the credential store. A blank credential field on
  destination edit means “keep the existing reference”; entering a different
  name changes the reference. Existing object keys do not move.

### 31.6 Validation errors and troubleshooting

| Symptom or message | Likely cause | Correct action |
|---|---|---|
| `Amazon S3 requires a bucket` / `S3-compatible storage requires a bucket` | Bucket omitted | Enter the existing bucket name; the product does not create it. |
| `Azure Blob requires a service endpoint and a container` | Required Azure field missing | Enter the Blob service endpoint and container; do not use the manual S3 provider for Azure. |
| `GCS interoperability requires a credential reference` | HMAC reference omitted | Store `access_key:secret_key` in the secret store and enter its name. |
| `unknown storage provider` | Forged or unsupported form value | Use one of the four displayed providers. |
| `non-TLS S3 endpoint refused` | Endpoint starts `http://` | Use HTTPS. Do not use the test-only insecure override in production. |
| `CA bundle ... is outside the approved local roots` | CA path is not under an approved artifact root | Move/copy only the public PEM bundle into the approved root and update the field. |
| `CA bundle ... not found` | Wrong path or missing file | Correct the host-local path; verify service account read permission. |
| TLS unknown CA / certificate verify failed | Endpoint chains to a private/disposable CA not trusted by default | Supply the correct CA bundle. Do not disable verification. |
| TLS hostname mismatch | Endpoint name does not match certificate SAN | Fix DNS/certificate or use the name covered by the certificate. |
| `credential ... is not configured` | Reference name typo or deleted secret | Create/reselect the correct secret reference. |
| Authentication/AccessDenied/SignatureDoesNotMatch | Wrong key pair, wrong clock, insufficient bucket permission, or wrong addressing mode | Verify the external key permissions and service clock; try the addressing style required by the service. |
| NoSuchBucket / destination reachable fails | Bucket absent or endpoint/account mismatch | Create the bucket in the object service first; verify endpoint and account. |
| Probe times out | Endpoint or network path unresponsive | Fix network/firewall/service health. Storage operations are bounded so a dead destination does not occupy request handling indefinitely. |
| Save succeeds but later upload fails | Credential rotated, bucket policy changed, network outage, or object service loss | Read the destination row's error, re-run **Test connection**, correct the service-side cause, then retry/re-run the execution as appropriate. |
| Download returns a checksum/integrity refusal | Object content changed outside Arktos Cryosphere | Treat it as evidence tampering or corruption. Preserve the object and investigate; do not “repair” by overwriting evidence. |

### 31.7 Backup, retention, and removal implications

- For Arktos Firn artifact evidence, the portal `.tobackup` contains
  metadata, checksums, destination rows, and object references — **not** the
  object bytes. Back up/replicate the bucket or container with
  object-storage-native mechanisms as well. Arktos Drumlin objects on the
  default local product-data destination are the documented exception in
  §16.0; Drumlin objects on separately configured destinations follow the
  same external-backup rule.
- Keep destination configuration and secret-key material restorable. Without
  the database reference, encryption key, credential, bucket, and objects,
  historical evidence cannot be reassembled.
- Provider/object lifecycle deletion outside Arktos Cryosphere can make
  historical artifacts unavailable even though database rows remain. External
  lifecycle policy must match the retention you actually want.
- Arktos Cryosphere artifact retention deletes eligible stored object bytes
  through the destination backend and marks rows expired. Bucket object-lock,
  legal-hold, permission loss, or service errors can make deletion fail; the
  sweep reports partial failures instead of silently claiming success.
- Removing an unreferenced destination deletes the row. Removing a destination
  still referenced by stored artifacts **retires** it: it becomes inactive and
  cannot be reactivated, but its configuration remains so historical objects
  stay retrievable.
- Editing bucket, endpoint, prefix, region, addressing, or CA affects new
  writes and future probes. Existing artifact rows keep their original object
  keys; they are not migrated automatically.
- Do not manually move, rename, or rewrite objects under the prefix. Keys,
  sizes, and hashes are part of retrieval integrity.

### 31.8 Limitations

- One destination is effectively selected for new writes per project. Keep one
  active row; additional rows should be inactive unless deliberately staged.
- The provider/API protocol is immutable after creation. Create a new
  destination rather than converting S3 to Azure/GCS in place.
- There is no bucket inventory browser, bucket creation wizard, IAM policy
  editor, object migration tool, or cloud-provider-specific performance tuning
  UI.
- SeaweedFS/Azurite evidence is emulator/simulator evidence. It validates the
  product workflow and protocol path, not a cloud provider's production control
  plane, availability, or every compatibility edge case.
- Large-object behavior is bounded by the service and the approved runtime
  dependencies; do not use object storage as a workaround for broad checkout
  uploads, which remain prohibited by artifact capture policy.


## 32. CI result-ingestion operations

Projects can accept JUnit results pushed by external CI pipelines (User
Manual §18). This section is the operator side of that channel: what the
security model guarantees, what to monitor, and how to respond when
something looks wrong.

### 32.1 What is exposed

Enabling the feature exposes exactly two unauthenticated-but-token-gated
endpoints on the portal: `POST /api/ingest/results` and
`POST /api/ingest/status`. Everything else — connection creation,
rotation, deletion, client download — sits behind normal signed-in
project-member or administrator authorization. There is no separate
service, port, or worker channel for ingestion; it is the same HTTPS
listener as the portal.

### 32.2 Token lifecycle and storage

- Each CI integration owns exactly one **ingest-scope** API token locked
  to its project. The plaintext is shown once at creation or rotation
  and is never stored — only its SHA-256. There is no recovery path:
  rotation is the only remedy for a lost token, by design.
- Tokens follow the expiry policy described in the system credentials
  documentation; expired and revoked tokens are denied identically and
  every denial is audited.
- Rotation revokes the old token instantly — there is no grace overlap.
  Plan pipeline secret updates accordingly: rotate, then update the CI
  secret before the next build.
- Deleting an integration revokes its token but never touches already
  ingested executions — pushed results are evidence and are not rewritten.

### 32.3 Server-side guardrails

The ingestion endpoint enforces, in this order:

| Guardrail | Limit/behavior | Operator note |
|---|---|---|
| bearer authentication | token must be an unrevoked, unexpired `ingest`-scope credential | denials audited as `api.auth.denied` or `ingest.denied` |
| project binding | the query project must be the integration's own project | cross-project pushes are rejected even if the project id exists |
| system binding | the declared CI system must match the integration's system | prevents a leaked Jenkins token being repurposed for another lane |
| rate limit | 30 calls per token per 60 seconds | a `429` here usually means a misconfigured matrix job looping |
| metadata cap | 16 KiB JSON envelope, required fields `system`, `job`, `build_number` | client-reported values are display data only — never executable |
| result-file cap | 64 MiB XML, 128 MiB total payload | oversized pushes are rejected before parsing |
| idempotent identity | system + job + build number + attempt + project | exact re-push records an `ingest.duplicate` audit and creates nothing |

Pushed content is parsed as JUnit XML only; it is never executed,
never written into a repository checkout, and never interpreted as
configuration. Ingested executions are created already-COMPLETED —
no worker, runner, or queue is involved.

### 32.4 Audit and monitoring

Every lifecycle event is audited: `ci.integration.created`,
`ci.integration.rotated`, `ci.integration.deleted`,
`ci.integration.denied` for unauthorized management attempts, and
`ingest.rejected` / `ingest.duplicate` / `ingest.rate_limited` on the
push path. The integration row itself records the last receipt time,
job, build, and verdict — the project's CI settings page is the first
place to look when a team reports "our pipeline pushes but nothing
arrives".

A sudden burst of `ingest.rejected` rows from one integration typically
means the pipeline snippet was copied across projects (scope mismatch)
or the token was rotated without updating the CI secret. A burst of
`ingest.duplicate` is usually benign — retried pipeline steps re-upload
the same build.

### 32.5 Network and certificate requirements

The pipeline runner must reach the portal HTTPS endpoint and trust its
certificate — the client verifies TLS with normal system trust and has
no insecure-skip option, by design. For portals using the installer-
generated local CA, distribute `instance/certs/local-ca.pem` to the CI
runners (the public certificate only) and point the client at it with
the standard `SSL_CERT_FILE` mechanism, or terminate TLS at a properly
certified reverse proxy. The client never prints the token; pipelines
should still avoid echoing the token file, and the shipped snippets
create it `umask 077` and delete it in the same step.

### 32.6 Live regression evidence

The 2.8.1 regression validated the channel end-to-end on the final
installed Linux build: portal-created Jenkins integration, one-time
token disclosure, client download, genuine pytest-produced JUnit XML
pushed through the `to-ingest.pyz` client with Jenkins-environment
auto-detection, correct outcome aggregation for passing and failing
pushes, idempotent re-push, cross-project and cross-system rejection,
old-token revocation at rotation, new-token acceptance, status-only
reporting, and the audit trail — all with the token value never present
in the database.


---

## 33. Arktos Drumlin administration (2.9.0)

Arktos Drumlin — the test-management module — is integrated in the same
application process and database. It adds browser pages under `/tm`, its
own project and role model, attachments/documents storage use, optional REST
API tokens, background copy/export jobs, and links to Arktos Firn automation
projects. It does not introduce a second service or a second database.

### 33.1 Rollout checklist

Use this order when enabling the module on an existing installation:

1. **Back up first.** The upgrade applies additive Alembic migrations;
   take the normal database and data-directory backup before starting.
2. **Upgrade and start the application.** Migrations run automatically
   on first start. Plan the 2.9.0 evidence-chain migration as a maintenance
   window using the warning in §8.2, then verify the migration chain in the
   application log.
3. **Enable the module** in Administration → Modules / module settings.
4. **Grant access.** Give users Arktos Drumlin access and assign their
   default workspace role. Create project memberships for private projects.
5. **Review module defaults**: project options, review workflow,
   attachment policy, copy sizes, generated-document markings, home
   widgets, watching retention, API policy, tracker/repository/requirement
   source connections, and extension policy.
6. **Choose storage destinations** only after the destination has passed
   its connection test. Existing files remain readable from the original
   destination because every file row records where it was written.
7. **Create or migrate a pilot project**, then verify one complete
   workflow: test cases → requirement coverage → plan → execution →
   report/export → copy preview.

Do not disable the module as a cleanup mechanism. Disabling hides the
workspace and API surface; it does not delete project data or uploaded
files.

### 33.2 Roles, project membership, and permission boundaries

Arktos Drumlin roles are Admin, Test manager, Test designer, Tester, and
Viewer. The fixed matrix is enforced in `testorchestrator/tm/permissions.py` —
do not patch it locally. Project lifecycle state is also permission:
completed and archived projects are read-only, and administrative delete
requires an archived project plus exact-code confirmation.

Private-project membership is enforced before object-level permission.
A non-member receives 404 rather than a permission page so private
project existence is not disclosed. Sharing reports, generated files, or
copy operations cannot widen that boundary. Review-workflow settings can
narrow which roles perform transitions, and plan-level overrides can
narrow plan participation, but neither bypasses membership or lifecycle.

Operational rule: when a user loses access, revoke active API tokens as
well as removing browser access. Token validation rejects deactivated
owners, but revocation makes the operator intent explicit and auditable.

Assignment-notification preferences on user records are limited to in-app or
none. There is no e-mail or other outbound user-notification channel for
Arktos Drumlin assignments or watched changes; legacy stored
in-app-plus-e-mail preferences are presented as in-app until the user record
is saved again.

### 33.3 Module settings reference

Open **Administration → Settings** and use the **Arktos Drumlin** section
for every row in this table. The settings overview groups suite-wide controls
under **General**, test-management controls under **Arktos Drumlin**, and
automation controls under **Arktos Firn**; the left Settings menu uses the
same inventory in nested **General**, **Drumlin** and **Firn** disclosures,
and a module section disappears while that module is switched off. Settings
pages show the same scope in their breadcrumb. The Drumlin home dashboard is
operational and does not duplicate the administration link list.

![Administration settings grouped by General, Drumlin, and Firn](shots/ad29-settings-groups.png)

| Settings page | What it controls | Operational note |
|---|---|---|
| **Project options and priority** | Result precedence for manual vs automated evidence, defaults for new-project feature switches, and priority-class thresholds. | Changing priority thresholds recalculates displayed classes without rewriting stored importance/urgency. |
| **Review workflow** | Whether only Approved cases can enter plans and which roles perform each review transition. | This is a narrowing control. Test the intended state machine with a pilot user before rollout. |
| **Audit review settings** | Review-procedure reference, unreviewed-age alarm limit, and saved critical-event filters. | These controls govern Drumlin audit-review work queues and alarms; they do not weaken the immutable audit trail. |
| **Attachment settings** | Allowed MIME types, maximum upload size, execution-evidence retention days, and the explicit evidence pruning sweep. | Type matching uses content sniffing. The sweep deletes bytes irreversibly after confirmation; metadata remains. |
| **Storage settings** | Destination selection for new attachments and generated documents, tested-destination health, and checksum-verified migration jobs. | Select only tested destinations. Migration is resumable; do not delete source copies outside the verified job. |
| **Copy settings** | Background threshold, maximum objects per operation, default conflict rule, and cross-project status reset default. | Both immediate and background copies use the same atomic transaction. A low threshold gives users visible progress for large jobs. |
| **Document settings** | Company name, copyright, confidentiality statement, background export threshold, and retained generated documents. | Markings appear in document-oriented exports; raw CSV remains machine-oriented. Retained files consume the selected destination. |
| **Home page widgets** | Global optional tester/plan metric widgets on the module-home dashboard. | Widgets aggregate only data the signed-in viewer can already access, including plan-access and assigned-execution restrictions. |
| **Watching** | In-app watched-change feed retention days. | Watching is in-app only; there is no outbound user notification service. |
| **API settings** | REST API enable/disable, default token expiry, and per-token rate limit. | Disabling returns a consistent API-disabled error while retaining tokens for later re-enable or revocation. |
| **Issue tracker connections** | Reusable link-only, generic REST and native Jira/GitHub/GitLab/Redmine/MantisBT/Bugzilla/YouTrack definitions, TLS/private-target policy and credential references. | Credential fields store only the name of a credential managed under System → Credentials, never the secret value. Native capabilities degrade explicitly when unavailable. |
| **Code repository connections** | GitHub, GitLab, Bitbucket and generic Git-web endpoints, optional Arktos Firn binding reuse, and project bindings. | Connections expose links and bounded existence checks; they do not clone or execute repository content in Arktos Drumlin. |
| **Requirement source connections** | Jira, GitHub Issues, GitLab Issues, Redmine and generic REST source definitions. | One-way synchronization starts previewed; inspect the durable run log before enabling unattended operation. |
| **Extensions** | Discovery, compatibility, enablement, configuration and failure threshold for server-installed extension packages. | Extensions run in-process and are trusted administrator-installed code. Unsigned packages are labelled; repeated faults can auto-disable them. |

![Arktos Drumlin module project-option settings](shots/ad29-tm-module-settings.png)

![Audit-review settings](shots/ad29-tm-audit-review-settings.png)

Project-level settings then adapt these global defaults: lifecycle,
feature switches, keywords, platforms, custom fields, inventory,
membership, automation-link mapping, and issue-tracker selection. A
project selects at most one issue tracker connection.

### 33.4 Attachment and generated-document storage operations

The default destination is the product data directory. Object-storage
artifact stores configured in the existing core storage screens can also
serve Arktos Drumlin attachments and generated documents after a successful
connection test.

![Arktos Drumlin storage settings](shots/ad29-tm-storage-settings.png)

Important semantics:

- Destination selection affects **new writes**. Existing rows carry the
  destination identifier and remain readable after the selection changes.
- The storage settings page shows configured-destination health and the
  last storage error. System health performs the live probe; the settings
  page deliberately avoids blocking ordinary rendering on a slow object
  store.
- A migration job copies every selected file, reads it back, verifies the
  checksum, and only then updates the database row. Interrupted jobs can
  resume because old rows remain readable until verification succeeds.
- **Remove old copies after verification** deletes the old object only
  after checksum verification. The migration report lists verified,
  skipped and failed objects; investigate failures before retrying.
- Backup procedures must include both the database and every configured
  file destination. A database-only backup is not sufficient once object
  storage is used.

Outage behavior is deliberately fail-closed for writes. If the selected
destination is unavailable, uploads/generation fail with a visible error;
old downloads continue only when their recorded destination is still
available. Do not point the application at a different bucket/container
as a quick recovery unless it contains the same verified objects.

### 33.5 Copy jobs and background operation

Copy operations are transactional. The wizard always produces a dry-run
preview before confirmation, and history retains the resulting report.
When object count exceeds the configured threshold the operation uses the
existing worker queue. Administrators and authorized users can observe
queued/running/completed state and cancel queued/running jobs.

For cross-project copies, inspect dependency matches before approving
the operation. Keywords, platforms, custom fields, users, statuses, and
automation links are resolved explicitly. Automation links are copied
only when the target project is linked to the same Arktos Firn
automation project; otherwise they are dropped with a warning. This is
intentional and prevents a copied case from silently referencing foreign
automation evidence.

Copying is not a backup mechanism. It creates new current objects in a
target project and stores provenance references; it does not reproduce
the complete immutable execution history of the source project.

### 33.6 Arktos Drumlin REST API

The REST API is disabled until enabled in API settings. Tokens are
personal bearer tokens with the `tmapi_` prefix. Store only user-provided
hashes — the application does the same — and never put tokens in command
lines or logs. Prefer short expiry for automation service accounts and a
rate limit appropriate to expected synchronization traffic.

The API enforces the browser permission model, project state, and
read-only plan state. Validation errors are structured JSON; conflict
responses mean the client must correct the request rather than retry
blindly. Token authentication failures, disabled API access, expiry, and
deactivated owners produce distinct API errors. Endpoint reference and
examples are in `docs/tm/TM_REST_API.md`.

Operational controls:

- revoke tokens when ownership or responsibilities change;
- use the audit log to correlate token creation/revocation and sensitive
  writes;
- treat rate limiting as protection, not as a guarantee that a client is
  well-behaved — clients still need backoff;
- disabling the API does not delete tokens, so re-enabling restores them
  unless they were revoked or expired.

### 33.7 Issue tracker integration

Create reusable tracker connections first, then let projects select at
most one. Link-only connections build issue URLs from a validated
`{issue_id}` pattern. Generic REST/webhook connections use bounded lookup
and create URL templates plus field-mapping JSON.

Credential reference fields contain only names of credentials stored in
the central credential store. For the generic adapter, a `user:password`
credential is sent as Basic authentication; any other credential value is
sent as a bearer token. Rotate the underlying credential centrally; do
not edit secrets into Arktos Drumlin settings.

Tracker outages do not delete local links. The object keeps stored issue
metadata, sync warnings identify stale lookup state, and retry can be
performed after the tracker recovers. Failed/blocked execution results
can link existing issues or create new ones when the user's role permits
it; local links keep execution provenance and are audited.

Native adapters use documented HTTP REST shapes. They do not connect to a
tracker database directly. Project mapping is required before issue
creation: a manager chooses the remote project, issue type and optional
field mapping, and the form performs a test call before saving. Status
synchronization runs through the existing worker scheduler with lookup
caching, rate-limit/backoff metadata and durable warnings. Review
synchronization errors as integration operational data; do not edit the
cached remote status by hand.

Outbound tracker calls verify TLS by default, use bounded timeouts, do not
follow redirects, and refuse private, loopback and link-local targets
unless the administrator explicitly allows a host. Audit records identify
the connection-level operation without credential or per-field secret
material.

### 33.8 Repository and requirement-source operations

Repository connections are link/existence-check endpoints, not a second
Git clone implementation. Prefer reusing an existing Arktos Firn binding
and credential reference where the same server is already configured. A
generic Git-web host needs a file URL template when it does not use the
common `blob/<ref>/<path>` shape. Existence checks are user-triggered and
bounded; a failure is reported for that link without making the case page
unavailable.

Requirement-source synchronization is one-way. The first run must be
previewed and confirmed before unattended operation can be enabled. Treat
the preview as a snapshot: if the source or binding configuration changes,
generate a fresh preview rather than confirming stale data. Every run
stores counts and per-item outcomes. Changed remote items create new
requirement versions; removed or closed items become Obsolete and are
never deleted; local links, keywords, custom fields, relations and
attachments are not overwritten. If a run fails, the partial apply is
rolled back and the error remains in the run log.

Both integration families reuse the tracker credential, TLS, timeout and
private-target rules. Create dedicated least-privilege API credentials
where the external system supports them.

### 33.9 Watching, templates, baselines, XML, and extensions

Watching is an in-app feed only. Configure retention in Watching settings
(90 days by default); the worker removes older feed rows. The 1,000-watch
per-user cap is intentional. There is no e-mail or outbound notification
channel to configure for this feature.

Text templates are scoped global, project or personal. Global templates
are administrator-controlled; project templates follow the fixed project
permissions; personal templates are user-owned. Deleting or editing a
template never rewrites content already inserted into objects.

Baselines are immutable compressed snapshots with SHA-256 verification on
every read. Choose database or validated object storage in the storage
settings; existing baselines remain readable from their original storage
and can be included in checksum-verified storage migration. Automatic
baseline capture is a per-project option on build close or plan completion.
Deletion is administrator-only and requires a reason because the payload
is otherwise immutable evidence.

XML exchange is project-content interchange, not a backup/restore mechanism.
Imports are schema-validated, entity/DTD hardened, size/depth/element
limited, previewed and atomically applied. Keep the published XSD with the
release when integrating external tools. Mapping profiles use restricted
element/attribute paths only; do not attempt to express executable XPath.
Attachment archives have their own checksum, size and path-safety limits.

Extensions are Python packages installed on the server outside the browser.
They run in-process and therefore require the same trust decision as other
server-side product code. The settings page shows compatibility,
capabilities, unsigned status, faults and enablement. Set the automatic
disable threshold according to operational tolerance; review operational
logs before re-enabling a faulting package. Extension settings belong in
the normal settings store and secrets must remain credential references.
There is deliberately no upload, download or install action in the web UI.
Extension developers must use the versioned service contract in
`docs/tm/Extension-Service-Interface.md`; the minimal installable example is
`examples/extensions/tm_example_extension/`.

### 33.10 Electronic-signature operations

Electronic-signature requirements are per-project options and are off by
default. There is no installation-wide master switch. Project Test Managers
and administrators change them in **Project settings → Electronic signatures**;
the complete action set is also readable and replaceable through the project
settings REST resource. Every change requires a mandatory reason and is audited
with old/new values. Pilot the intended options before broad rollout: once
applied, a signature is immutable evidence and the signed object becomes
subject to the product's non-repudiation restrictions.

Password and directory accounts re-authenticate with their current secret in
the browser or with write-only `signature_password` in the REST API. Browser
SSO accounts must complete a fresh identity-provider login within five
minutes. OIDC signing sends `prompt=login` with `max_age=0` and requires a
fresh `auth_time` claim; SAML signing sends `ForceAuthn` and requires a fresh
authentication instant. If the provider cannot honour or prove either flow,
signing is unavailable for that account and protected actions fail closed.
Bearer-only OIDC/SAML API clients cannot mint browser proof, so they receive
an authentication refusal rather than an unsigned mutation.

Failed ceremonies are audited with the target object context and count toward
the shared login lockout. Secrets are used only for authentication and are
never written to signature rows, audit rows, logs or exports. Signature rows
carry the signer snapshot, UTC instant, meaning, optional comment, exact
object coordinates, content hash, authentication method and request id, and
database update/delete triggers protect them on SQLite and PostgreSQL.
Include the database in every backup/restore evidence plan; there is no
supported edit, move, copy or removal path for a signature.

Plan/build operation needs special attention during rollout. Signed
non-lifecycle plan and build content cannot be edited, adopted or hard-deleted;
even archived-project cascade deletion is refused when it would remove signed
evidence. Automatic baselines created by plan completion or build closure are
signed atomically in the same transition when baseline creation requires a
signature. XML result imports authenticate at confirmation time and sign every
execution created by that atomic import. Automatic Arktos Firn result
projection cannot perform human re-authentication, so it is refused whenever
result recording requires a signature; use the interactive manual-publish
flow. Changed authoritative automated data never rewrites a signed row — it
creates an audited successor correction and leaves the original signature
visible.

### 33.11 Automation links and result precedence

An Arktos Drumlin project can link to an Arktos Firn automation project.
Review the mapping after linking: unmapped inventory items cannot supply
evidence for manual cases, and stale mappings produce warnings rather than
silent success. The precedence setting determines which evidence becomes the
effective result when manual and automated results exist in the same
build. A linked project may override the module default.

Automation remains owned by Arktos Firn. Arktos Drumlin imports and
displays evidence; it does not license KRE, execute automation itself, or
stop remote automation processes. The KRE licensing mode remains an
Arktos Firn runtime concern (§24); Drumlin evidence links neither activate
nor bypass automation licensing. In particular, resolving an automated
`UNKNOWN` result is only a record correction.

### 33.12 Backup, restore, upgrade, and monitoring additions

For backup/restore, add Arktos Drumlin objects and destinations to the
normal runbook rather than creating a separate procedure:

- the encrypted portal backup contains the complete `tm_*` database table
  set: module settings, metadata, immutable versions, execution rows, copy
  jobs/reports, revoked-token history rows, storage state and file metadata;
- it also embeds live attachment, generated-document and object-stored
  baseline bytes that use the default local product-data destination;
- separately configured local, mounted or object destinations still contain
  their object bytes outside the portal archive and require filesystem
  backup, object versioning or replication;
- restore database metadata and external object protection together.
  Restoring only metadata produces broken-file errors; restoring only files
  leaves no permission-checked index. Central audit/validation evidence is
  immutable instance history and is never rewritten by the portal restore.

Monitor copy/export worker jobs, storage migration state, generated
document disk use, evidence pruning, tracker/requirement-source
synchronization, watched-feed retention sweeps, extension faults, and storage
health.

![Operational-log administration and structured-log review](shots/ad29-operational-logs.png)

![Validation support and validation pack controls](shots/ad29-validation.png)

Copy/export jobs are visible in the module; storage migration reports
show counts and per-object errors. A worker outage does not lose queued
job intent, but users will see jobs remain queued until processing resumes.

During upgrades, never hand-edit additive migration state. If a database
was created with an unreleased development migration chain, treat it as a
development database: rebuild it or repair its Alembic stamps explicitly
before upgrade. Production upgrades should start from a released schema
and a current backup.

Two Delta-2 migration behaviors are intentional and should be explained in
upgrade notes: existing case-level keyword assignments are copied onto every
existing case version so keyword reports do not change merely because
keywords become version-scoped, and execution sequence numbers are backfilled
in the closest recoverable historical order. Pre-upgrade ingestion timestamps
were never stored, so historical source execution time is the documented proxy
for that backfill; new rows use their real ingestion time and sequence. Do not
rewrite either backfill manually.

### 33.13 Security notes for module administration

- Never weaken the fixed permission matrix to satisfy a test or support
  request. Use membership and role assignment instead.
- Keep executable and active browser attachment types blocked even if a
  user asks for convenience. Downloads are permission-checked, but file
  content is still user-supplied input.
- Use a dedicated least-privilege object-storage identity where the
  storage backend supports one.
- CSV exports escape spreadsheet-formula control characters. Do not strip
  that escaping in downstream automation.
- Audit events are part of the compliance record. Retention or log
  shipping changes must account for Arktos Drumlin project, copy,
  attachment, token, issue-link, and storage-migration events as well as core
  Arktos Firn events.

---

## Reports operations

Saved report definitions are private by default or shared with all
signed-in users; sharing is never anonymous. Admins can edit or delete any
definition. Runtime project scoping still applies separately for every
viewer.

Expiring share links store only token hashes, require sign-in, expire after
a bounded lifetime, can be revoked, and audit creation, access, denial, and
revocation.

Scheduled report generation produces CSV or XLSX. XLSX output uses native
Excel charts and does not require Chrome or another browser. Generation runs
with the definition owner's **current** project scope when the schedule
fires. If the owner loses project access, output contains only their
remaining visible scope (possibly zero rows); if the owner is disabled,
the run is recorded as failed with an explicit error. Generated files are
retained for the newest ten runs per schedule and a total generated-report
disk cap of 256 MiB; older files expire while run metadata remains. Run
downloads are restricted to the owner and Admins because the contents use
the owner's scope. Text cells beginning with spreadsheet-formula control
characters are escaped before CSV publication so downloads cannot become
executable formulas in spreadsheet applications.

Custom report-builder definitions store only a bounded list of section keys in
the existing definition JSON; no extra schema is required. At generation time
each section is recomputed with the owner's current role and project scope.
Admin-only audit sections are omitted if the owner/viewer is not an Admin, so
sharing a custom definition cannot bypass audit-report authorization.


### Generated scheduled-report retention

Generated files from report schedules are pruned by the worker tick with
admin-configurable limits (Administration → Settings → Reports, storage & retention, defaults in parentheses):

- **Newest files kept per schedule** (30): older files beyond that count
  are deleted.
- **Delete files older than — days** (90): older files are deleted;
  0 disables age-based pruning.
- **Total disk cap — bytes** (2 GiB): when generated files reach this
  total, new scheduled generation pauses and System health shows a warning.
  Files are **never** deleted to make room; raise the cap or remove
  schedules you no longer need. The first transition into the capped state
  is audited.

Pruning deletes only generated files and marks their run rows expired —
saved report definitions and schedules are never touched. Every deletion
writes an audit event naming the schedule, file, and reason (count or
age). Expiry is claimed atomically before deletion, so overlapping worker
ticks cannot double-delete, and a file that cannot be deleted keeps its
run row with a visible error instead of aborting the remaining pruning.
Downloading a pruned file shows a clear explanation rather than a 404.
The Reporting settings page shows current disk use; changes apply at the
next worker tick — nothing is deleted on save.

### Built-in report chart rendering

Scheduled and on-demand report exports use the same Plotly figure definitions
as the Reports UI. PDF and DOCX charts are rasterized on the server by the
built-in Pillow-based renderer using the vendored DejaVu fonts. XLSX uses
native Excel charts where the chart can be represented natively and embeds the
same server-rendered PNG only for chart types without a native Excel
equivalent. CSV remains data-only.

No administrator-installed Kaleido, Chrome, Chromium, Playwright browser, or
runtime browser download is required or supported for report export. There is
no separate chart-rendering setup task and no **Scheduled report chart
rendering** section in System health.

Chart rendering is part of the supported installation. If rendering fails, the
export fails explicitly and the scheduled run is marked failed with the error;
Arktos Cryosphere does not silently substitute a chartless PDF/DOCX. A genuinely
empty report scope receives a distinct no-data statement while the data table
remains authoritative.

The renderer is server-side and deterministic. It uses approved pinned Python
dependencies already present for export (Pillow and font assets), supports the
bar, line/scatter, heatmap, and box figures used by the product, bounds input
sizes, and never interprets chart labels as HTML or scripts. Because no browser
process is launched, browser sandboxing, browser network access, CDN access,
and browser patch management are not part of the production rendering attack
surface.

On-demand PDF export uses pinned fpdf2, Pillow, fonttools, and vendored
DejaVu fonts. On-demand DOCX export uses pinned python-docx and lxml and
produces macro-free documents without external relationships. On-demand XLSX
export uses pinned openpyxl and et-xmlfile; workbooks contain no macros,
always include the canonical data sheet, use native Excel charts where
representable, and escape spreadsheet-formula control characters in text
cells. PDF/DOCX chart images are generated on the server from the canonical
Plotly figure definitions, validated as bounded single-frame PNGs, re-encoded
before embedding, and are not persisted. Browser-supplied chart images are not
part of the export trust path. The fpdf2 LGPL-3.0 license text, exact
corresponding source archive, and permissive license texts for the other
export dependencies are included under `3rdparty/` in the installers.
