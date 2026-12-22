# Release notes and change-impact classification

## Classification scheme

Every release note relevant to validated operation is classified by the customer validation team using these impact classes:

| Class | Meaning | Typical validation response |
|---|---|---|
| No validation impact | Presentation-only, documentation-only or internal refactoring with no behaviour change | Record review; no retest |
| Low impact | Narrow behavioural correction outside audit/signature/log evidence semantics | Review affected requirement; run focused regression |
| Medium impact | Change to workflow, permissions, configuration, import/export, backup/restore, scheduling or reporting | Assess affected requirements; run targeted OQ/regression |
| High impact | Change to audit record content, immutability, hash chain/sealing, signatures, retention, time handling, validation evidence, migration or database schema | Formal impact assessment; update risk assessment/traceability; run affected OQ and regression before production use |

## Release-note review procedure

1. Read `CHANGELOG.md` for the exact version being installed.
2. Assign every user-visible entry to one class above.
3. Check whether configuration defaults or permissions changed; if yes, compare a pre-upgrade configuration baseline after upgrade.
4. Check whether audit/signature/log evidence semantics changed; if yes, treat as high impact even when the change is additive.
5. Record the validation team's approved retest scope in the customer validation system.

## Current validation-relevant release impact assessment

The authoritative release notes are the shipped `CHANGELOG.md`. The validation-relevant feature areas in the current release are classified as follows for initial assessment; the customer validation team remains responsible for approving the final scope against its configured intended use.

| Release change area | Class | Validation impact rationale |
|---|---|---|
| Audit record foundation, event catalogue, identity snapshots, mandatory reasons and atomic audit writing | High | Changes the structure and semantics of compliance evidence and uses additive schema migration. |
| Audit hash chaining, sealing, verification, legacy migration and audit exports | High | Directly affects tamper evidence, migration of historical evidence and verification results. |
| Audit review, exception handling, coverage and signed review completion | High | Affects review evidence and signature-bound regulatory decisions. |
| Electronic signatures and fresh-authentication ceremonies | High | Affects identity proof, object binding, immutable signed content and printout evidence. |
| Operational log chaining, retention, archiving, legal hold and external output | High | Affects retention, completeness, tamper evidence and availability of operational evidence. |
| Alarm detection, acknowledgement and health visibility | Medium | Affects operational monitoring and exception handling but not the structure of existing records. |
| Time-source monitoring, UTC storage and dual local/UTC presentation | High | Affects contemporaneous-evidence interpretation and clock-anomaly evidence. |
| Validation support: system information, installation verification, configuration baselines, periodic review and restore evidence | High | Introduces new validation evidence functions that become part of the validation evidence chain. |
| Browser/REST parity and OpenAPI publication for the above functions | Medium | Changes integration interfaces and permission-relevant access paths without changing evidence semantics by itself. |
| Design-system/layout-only presentation corrections | Low | Presentation can affect review usability but does not alter stored evidence semantics. |

## Current validation-support release content

The validation-support release adds system information, package installation verification, configuration baselines/comparisons, periodic review reports, restore evidence reports, validation-pack download and REST/OpenAPI parity. These are high-impact validation evidence functions when first introduced because they become part of the validation evidence chain, although they do not alter existing audit-record semantics.
