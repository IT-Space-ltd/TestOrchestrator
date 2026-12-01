# feature/sso-ldap consolidation mapping — 2026-12-01

## Source commits (feature/sso-ldap, tip 66e726b3)

Only two commits were unmerged; the branch contained NO LDAP implementation
code — dependency preparation only.

### 0b77bc53 — "feat(ldap): pin ldap3 2.9.1 + pyasn1 0.5.1 with hashes, license texts, notices"

Integrated in substance into `c6efd6ec` (feature/2.8.0-backlog):

| branch content | disposition | where integrated |
|---|---|---|
| requirements.txt pins ldap3/pyasn1 | integrated with the SUPERSEDING pin versions from 66e726b3 (ldap3==2.9.1, pyasn1==0.6.5) | requirements.txt — byte-equivalent pins, same hash documentation |
| 3rdparty/licenses/ldap3-LICENSE.txt | integrated byte-identical (verified cmp) | same path |
| 3rdparty/licenses/pyasn1-LICENSE.txt | integrated byte-identical (verified cmp) | same path |
| THIRD-PARTY-NOTICES entries | integrated (root 3rdparty/licenses/THIRD-PARTY-NOTICES.txt) | same file, updated versions |
| packaging/windows/app-payload license files (Flask_Login, Flask_Migrate, alembic, argon2, etc.) | NOT integrated — obsolete: app-payload is a gitignored build artifact regenerated at packaging time; the branch copies pinned versions the current tree no longer uses. Replacement: the current tree's own 3rdparty/licenses files, which the payload assembly consumes | superseded, documented |
| ldap3 LGPL corresponding source | integrated as 3rdparty/corresponding-sources/ldap3-2.9.1.tar.gz (sdist, matching the pinned wheel version) | stronger than branch, which lacked it |

### 66e726b3 — "fix(ldap): pyasn1 to 0.6.5 — 12 unfixed advisories in 0.5.1"

Fully reflected in the integrated pins: pyasn1==0.6.5 with the advisory
rationale preserved verbatim in requirements.txt comments. The branch's
windows-payload notices edit is superseded as above.

## Verification performed before branch deletion

- License texts byte-identical to branch versions (cmp verified).
- Pins byte-equivalent including superseding versions.
- `tests/test_bundle_packaging.py` + `test_git_packaging.py` +
  `test_report_export_packaging.py`: 26 passed, 1 skipped, 1 pre-existing
  environmental failure (stale gitignored windows app-payload artifact —
  untouched by this consolidation, fails identically before it).
- Frozen build (packaging/pyinstaller/app.spec, now collecting ldap3,
  pyasn1, authlib, joserfc, signxml): ldap3 2.9.1 + pyasn1 0.6.5 ship in
  _internal with dist-info; libldap shared library present.
- Frozen smoke test caught and fixed a real defect: /login 500 on
  unmigrated instances (missing sso_providers table) — fixed in the login
  route with regression test.
- SSO regressions: full batch green (83 tests incl. ldap login proofs).

## Conclusion

No required work remains unique to feature/sso-ldap. The branch is
redundant; deletion of local and remote refs loses nothing.
