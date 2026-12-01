# SQLite identity-lifecycle evidence — closure (item 2)

## Verified paths (compatibility conclusion limited to these)
1. Pre-fix-written external identity resolves through the real ORM service
   path (`find_user_by_identity` + `db.session.get(User, ei.user_id)`) on the
   populated, upgraded pre-fix database — round-trip correct both directions
   (substantiated in docs/postgresql-support-policy.md, commit 8214ee75).
2. Repeat-login resolution is covered by identifiable tests:
   tests/test_sso_linking.py::TestSSOLinking::test_repeat_login_resolves_same_user
   plus 4 sibling lifecycle tests — 5/5 pass (sqlite, verified 2026-12-01).

## Unlinking — honest negative finding
External-identity unlinking is NOT a product feature in 2.8.0: no route,
service function, or UI surface unlinks an external identity (verified by
inspection of testorchestrator/system/routes.py and the sso modules).
No unlinking evidence can exist for an unimplemented path; the compatibility
conclusion is therefore limited to provisioning, resolution, and repeat-login.

## Storage-type explanation (retained, corrected)
Pre-fix sqlite files store external_identities.user_id as TEXT inside a
VARCHAR(32)-declared file while post-fix writes use Integer affinity.
SQLite type affinity converts symmetrically on write and read, so all
application access paths behave identically on both file generations.
The declared-type divergence is permanent for pre-fix files but operationally
benign; the single documented exception is raw Python sqlite3 readback,
which no product code path performs.
