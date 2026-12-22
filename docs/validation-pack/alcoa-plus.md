# One-page ALCOA+ mapping

| ALCOA+ principle | Product implementation |
|---|---|
| **Attributable** | Audit rows carry stable user id plus immutable identity snapshot; source distinguishes UI, API, import, worker, scheduler and system. API actions include token id and token owner. Signing requires fresh individual re-authentication and records signer id/printed name, UTC time, meaning and authentication method. |
| **Legible** | Audit review UI, record-history tabs, searchable audit/log screens, human-readable PDF exports, printable periodic review/restore reports and printouts display actor, event, object, time, reason, outcome and signature meaning in the design-system format. |
| **Contemporaneous** | Event time is assigned by the server in UTC inside the same transaction as the business change. Sequence numbers preserve authoritative order even if the host clock moves backwards; clock anomalies and drift are detected/alarmed. |
| **Original** | Audit and operational-log rows are append-only/read-only through all interfaces. Versioned test-management content, immutable executions and original signed results remain preserved; corrections create new records. Database barriers and hash chains protect originals. |
| **Accurate** | Input validation, fixed event catalogue, immutable versioning, installation checksum verification, automated requirement tests, integrity verification and exact first-failure reporting support accurate records. Validation pack scripts let customers verify operation. |
| **Complete** | Changed fields retain full old/new values; oversize values are stored in linked evidence with hashes, never truncated. Audit exports state integrity status and hash. Periodic reports include review coverage, integrity history, alarms, backup/restore events and open exceptions. |
| **Consistent** | One installation-wide audit trail, one fixed event catalogue, UTC storage and consistent local+UTC presentation across screens/exports. Hash-chain sequence ordering is independent of wall-clock irregularities. |
| **Enduring** | Audit retention defaults to no automatic removal. Operational-log retention has floors, archive-before-removal with read-back checksum verification, open JSON-lines archive format and legal hold. Encrypted backups and restore evidence support continuity. |
| **Available** | Administrators can search/sort audit data, export CSV/JSON/PDF, inspect integrity state, download validation evidence, compare configurations and generate printable/signable periodic review and restore reports through UI and REST API. |

Customer procedures remain necessary for account control, training, review rhythm, infrastructure time synchronization, backup custody and periodic-review approval.
