# Python dependency maintenance — 2.9.0

Point-in-time maintenance record generated for the 2026-12-23 dependency
update pass. The authoritative machine-readable pip-audit outputs are
[`dependency-update-2.9.0-pip-audit-runtime.json`](dependency-update-2.9.0-pip-audit-runtime.json)
and
[`dependency-update-2.9.0-pip-audit-dev.json`](dependency-update-2.9.0-pip-audit-dev.json);
release-build pin evidence is
[`dependency-update-2.9.0-osv-build-pins.json`](dependency-update-2.9.0-osv-build-pins.json).

## Method and compatibility rules

- Inventory scope: every exact pin in `requirements.txt`, the five additional
  development entries in `requirements-dev.txt`, the three resolved runtime
  closure wheels explicitly handed over from the security review
  (`psycopg-binary`, `jaraco.functools`, `more-itertools`), and the
  release-build Python-wheel positions: the Buildbot/Buildbot-worker/
  Buildbot-www family driven by the exact `buildbot_worker` pin in
  `build-scripts/assets.json`, plus the exact worker-bootstrap `pip` wheel pin.
  This is 67 audited package positions before cleanup. Generated orchestration
  wheel directories are release-build outputs, not independent lock artifacts.
- PyPI JSON metadata was queried at `2026-12-23T01:53:41.048730+00:00`.
  Candidates were stable, non-yanked releases whose metadata admits Python
  3.12. A release was eligible only when its first uploaded artifact was at
  least seven days old; newer releases were deliberately rejected as
  supply-chain risk even when they contained attractive fixes.
- The product supports Python 3.12 on Linux and Windows. All updated wheels
  in this pass are pure-Python cross-platform wheels. The unchanged native
  `psycopg-binary` pin has cp312 Linux and Windows artifacts; no load-bearing
  framework major update (Flask, SQLAlchemy, alembic, waitress) was available
  or rushed.
- Exact pins were kept. No floating requirement was introduced.

## Applied changes

1. Updated `urllib3` 2.8.0 → 2.8.1. This is security-relevant: upstream
   2.8.1 fixes three high-severity and one medium-severity framing,
   redirect/proxy-header and decompression advisories. The new exact-pin
   pip-audit scan no longer reports urllib3.
2. Updated `idna` 3.21 → 3.22, `boto3`/`botocore` 1.44.21 → 1.45.1 and
   `s3transfer` 0.19.3 → 0.19.4 as compatible bug-fix releases inside their
   existing dependency ranges.
3. Updated the release-build worker-bootstrap `pip` pin 26.3 → 26.3.1.
   This pure-Python patch release supports Python >=3.10, covering the
   supported worker Python 3.10–3.12 range; PyPI wheel SHA-256
   `5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb`.
   Buildbot, buildbot-worker and buildbot-www 4.3.0 were already newest.
4. Evaluated and applied the `python-dateutil` 2.9.0.post0 → 4.0.0 major
   update. The project requires Python 3.12 (upstream now requires >=3.11),
   the application has no direct dateutil import, botocore 1.45.1 explicitly
   accepts `python-dateutil <5`, and the listed breaking change is stricter
   rejection of malformed ISO numeric fields rather than a valid-input API
   migration. A smoke check parsed the same valid ISO timestamp through both
   `dateutil.parser.isoparse` and `botocore.utils.parse_timestamp`.
5. Removed `six` because dateutil 4.x was its final runtime consumer and the
   application does not import it. Pip resolution of the complete runtime
   closure confirms that six is absent.
6. Made the full runtime closure explicit: `psycopg-binary==3.3.10`,
   `jaraco.functools==4.6.0` and `more-itertools==11.2.1` are now exact rows
   in `requirements.txt`. The first was already constrained exactly by the
   `psycopg[binary]` metadata, while the latter two close the Cheroot
   transitive-pinning gap identified in the security review.
7. Restored the missing `defusedxml-0.7.1` wheel to
   `3rdparty/python-wheels/`. The pin existed but the offline wheelhouse did
   not contain it, so a strict offline installation could not reproduce the
   documented requirements. The wheelhouse now exactly matches the resolved
   58-wheel runtime closure with no orphan or implicit wheels.
8. Refreshed licence artifact filenames for updated or previously stale
   package versions, added missing license evidence for Cheroot, Plotly,
   defusedxml and tzdata, and removed six license artifacts because six is no
   longer bundled. Licence file bytes were compared before renames; upstream
   license text did not change for the renamed updated packages.

## Vulnerability scan result

- Runtime exact-pin scan: 58 dependencies, **one remaining known finding** —
  Pillow 13.0.0 `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`. PyPI still has no
  newer Pillow release and the advisory database still lists no fixed version.
  The vulnerable `PIL.ImageMath` divide/modulo operation remains unreachable
  through the reviewed application because the application uses Pillow image,
  drawing and font APIs only. This is an upstream-held residual, not a new
  acceptance of a reachable exploit.
- Development-entry exact-pin scan: 5 dependencies, **no known findings**.
- Release-build exact pins: `buildbot-worker`/`buildbot-www` 4.3.0 and `pip`
  26.3.1 have no OSV findings. `pip-audit` cannot evaluate `buildbot` because
  PyPI's legacy `0.7.11p3` fixed-version metadata is not PEP-440; direct OSV
  review returns only the two 2009 Buildbot 0.7.x XSS records, both fixed in
  0.7.11p3 and not applicable to Buildbot 4.3.0. Evidence and the exact
  manual assessment are in the linked build-pin JSON.
- The urllib3 update removes the prior pin's exposure to the newly published
  2.8.1 upstream advisory set.

## Offline reproducibility evidence

`pip install --dry-run --ignore-installed --no-index --find-links
3rdparty/python-wheels -r requirements.txt` resolved all 58 runtime wheels
entirely from the vendored wheelhouse. `pip install --dry-run
--ignore-installed --only-binary=:all: -r requirements.txt --report` against
PyPI resolved the same 58-wheel closure with no additional implicit package.

SHA-256 digests of newly downloaded wheels were compared independently with
PyPI file metadata before wheelhouse inclusion or, for the non-vendored
worker-bootstrap pip wheel, before accepting the exact build pin:

| Wheel | SHA-256 |
|---|---|
| `boto3-1.45.1-py3-none-any.whl` | `d8fbe5594a579a03c796b0639ee73186c625c7ed631b157294fce5aa7c1d5bc7` |
| `botocore-1.45.1-py3-none-any.whl` | `d833853ec5bf8d2385d2dd5e322082503471c3061e3111bbb610cd42e6f041f8` |
| `defusedxml-0.7.1-py2.py3-none-any.whl` | `a352e7e428770286cc899e2542b6cdaedb2b4953ff269a210103ec58f6198a61` |
| `idna-3.22-py3-none-any.whl` | `31a31af1332d71003834bba75d6ace36b5c68932a27e803d745d3fb0e78988e4` |
| `python_dateutil-4.0.0-py3-none-any.whl` | `a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c` |
| `pip-26.3.1-py3-none-any.whl` | `5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb` |
| `s3transfer-0.19.4-py3-none-any.whl` | `9c2dbe1969cf080cbe1da01a99e96875c790dd4c98cfcc87b6f78a88b7b1d34b` |
| `urllib3-2.8.1-py3-none-any.whl` | `12e17a1ecf5a4b92c85b50e43c624b039033bf0ffadb98f77cd8e53fa57b0435` |

## Held-back updates and follow-ups

- **Pillow:** no fixed release exists upstream; re-check on the next
  maintenance pass. Do not claim the advisory is fixed until that changes.
- **Authlib 1.10.0:** published 2026-12-21, too new under the seven-day rule,
  and its own upgrade guide documents breaking OIDC/OAuth validation changes.
  Re-evaluate with a dedicated SSO regression pass after it ages.
- **SignXML 5.4.1–5.6.1:** all were published between 2026-12-18 and
  2026-12-21, so none satisfies the minimum-age rule. The series includes
  substantial XML-signature/XAdES validation hardening; update only with the
  focused SAML regression evidence once aged.
- **Pygments 2.21.1:** development-only lexer robustness release published
  2026-12-22; hold solely because it is too new.
- **Boto3/botocore 1.45.2–1.45.7 and s3transfer 0.19.5:** newer service
  definition releases exist but are inside the seven-day window; 1.45.1 and
  0.19.4 are the newest eligible versions.

## Per-dependency decision inventory

“Latest eligible” means the newest stable Python-3.12-compatible release whose
first upload was at least seven days old at the inventory timestamp.

| Package | Scope | Old pin | New pin | Latest eligible | Decision / reason |
|---|---:|---:|---:|---:|---|
| `alembic` | runtime | `1.20.1` | `1.20.1` | `1.20.1` | held — already the newest age-eligible Python-3.12 release |
| `argon2-cffi` | runtime | `25.1.0` | `25.1.0` | `25.1.0` | held — already the newest age-eligible Python-3.12 release |
| `argon2-cffi-bindings` | runtime | `26.2.0` | `26.2.0` | `26.2.0` | held — already the newest age-eligible Python-3.12 release |
| `authlib` | runtime | `1.9.11` | `1.9.11` | `1.9.11` | held — 1.10.0 was only 1.2 days old, below the seven-day minimum, and its upgrade guide documents breaking OIDC/OAuth validation and typing changes requiring a dedicated compatibility review |
| `bcrypt` | runtime | `5.1.0` | `5.1.0` | `5.1.0` | held — already the newest age-eligible Python-3.12 release |
| `blinker` | runtime | `1.9.0` | `1.9.0` | `1.9.0` | held — already the newest age-eligible Python-3.12 release |
| `bonsai` | runtime | `1.6.0` | `1.6.0` | `1.6.0` | held — already the newest age-eligible Python-3.12 release |
| `boto3` | runtime | `1.44.21` | `1.45.1` | `1.45.1` | updated in lockstep with botocore — newest age-eligible 1.45.x service-definition release; 1.45.2 through 1.45.7 were still inside the seven-day supply-chain window |
| `botocore` | runtime | `1.44.21` | `1.45.1` | `1.45.1` | updated in lockstep with boto3 — newest age-eligible 1.45.x release; its metadata accepts python-dateutil <5 and urllib3 <3, so both accompanying updates are in range |
| `buildbot` | release-build orchestration | `4.3.0` | `4.3.0` | `4.3.0` | held — already the newest age-eligible Python-3.12 release |
| `buildbot-worker` | release-build orchestration | `4.3.0` | `4.3.0` | `4.3.0` | held — already the newest age-eligible Python-3.12 release |
| `buildbot-www` | release-build orchestration | `4.3.0` | `4.3.0` | `4.3.0` | held — already the newest age-eligible Python-3.12 release |
| `certifi` | runtime | `2026.11.20` | `2026.11.20` | `2026.11.20` | held — already the newest age-eligible Python-3.12 release |
| `cffi` | runtime | `2.1.1` | `2.1.1` | `2.1.1` | held — already the newest age-eligible Python-3.12 release |
| `charset-normalizer` | runtime | `3.5.3` | `3.5.3` | `3.5.3` | held — already the newest age-eligible Python-3.12 release |
| `cheroot` | runtime | `11.1.2` | `11.1.2` | `11.1.2` | held — already the newest age-eligible Python-3.12 release |
| `click` | runtime | `8.5.1` | `8.5.1` | `8.5.1` | held — already the newest age-eligible Python-3.12 release |
| `cryptography` | runtime | `51.0.1` | `51.0.1` | `51.0.1` | held — already the newest age-eligible Python-3.12 release |
| `defusedxml` | runtime | `0.7.1` | `0.7.1` | `0.7.1` | held at current newest release — the version was correct, but its wheel was missing from the offline wheelhouse and has been restored |
| `dulwich` | runtime | `1.2.22` | `1.2.22` | `1.2.22` | held — already the newest age-eligible Python-3.12 release |
| `et-xmlfile` | runtime | `2.0.0` | `2.0.0` | `2.0.0` | held — already the newest age-eligible Python-3.12 release |
| `flask` | runtime | `3.1.3` | `3.1.3` | `3.1.3` | held — already the newest age-eligible Python-3.12 release |
| `flask-login` | runtime | `0.6.3` | `0.6.3` | `0.6.3` | held — already the newest age-eligible Python-3.12 release |
| `flask-migrate` | runtime | `4.1.0` | `4.1.0` | `4.1.0` | held — already the newest age-eligible Python-3.12 release |
| `flask-sqlalchemy` | runtime | `3.1.1` | `3.1.1` | `3.1.1` | held — already the newest age-eligible Python-3.12 release |
| `flask-wtf` | runtime | `1.3.0` | `1.3.0` | `1.3.0` | held — already the newest age-eligible Python-3.12 release |
| `fonttools` | runtime | `4.69.1` | `4.69.1` | `4.69.1` | held — already the newest age-eligible Python-3.12 release |
| `fpdf2` | runtime | `2.9.0` | `2.9.0` | `2.9.0` | held — already the newest age-eligible Python-3.12 release |
| `idna` | runtime | `3.21` | `3.22` | `3.22` | updated — compatible 3.x bug-fix release applying the Bidi Rule to every label and improving malformed-input handling |
| `iniconfig` | development | `2.3.1` | `2.3.1` | `2.3.1` | held — already the newest age-eligible Python-3.12 release |
| `invoke` | runtime | `3.0.3` | `3.0.3` | `3.0.3` | held — already the newest age-eligible Python-3.12 release |
| `itsdangerous` | runtime | `2.2.0` | `2.2.0` | `2.2.0` | held — already the newest age-eligible Python-3.12 release |
| `jaraco-functools` | runtime | `4.6.0` | `4.6.0` | `4.6.0` | pin made explicit — cheroot runtime transitive; already newest age-eligible/Python-compatible release |
| `jinja2` | runtime | `3.1.6` | `3.1.6` | `3.1.6` | held — already the newest age-eligible Python-3.12 release |
| `jmespath` | runtime | `1.1.0` | `1.1.0` | `1.1.0` | held — already the newest age-eligible Python-3.12 release |
| `joserfc` | runtime | `1.8.0` | `1.8.0` | `1.8.0` | held — already the newest age-eligible Python-3.12 release |
| `lxml` | runtime | `6.2.1` | `6.2.1` | `6.2.1` | held — already the newest age-eligible Python-3.12 release |
| `mako` | runtime | `1.4.3` | `1.4.3` | `1.4.3` | held — already the newest age-eligible Python-3.12 release |
| `markupsafe` | runtime | `3.0.4` | `3.0.4` | `3.0.4` | held — already the newest age-eligible Python-3.12 release |
| `more-itertools` | runtime | `11.2.1` | `11.2.1` | `11.2.1` | pin made explicit — cheroot/jaraco.functools runtime transitive; already newest age-eligible/Python-compatible release |
| `narwhals` | runtime | `2.31.0` | `2.31.0` | `2.31.0` | held — already the newest age-eligible Python-3.12 release |
| `openpyxl` | runtime | `3.1.5` | `3.1.5` | `3.1.5` | held — already the newest age-eligible Python-3.12 release |
| `packaging` | development, runtime | `26.4` | `26.4` | `26.4` | held — already the newest age-eligible Python-3.12 release |
| `paramiko` | runtime | `5.1.0` | `5.1.0` | `5.1.0` | held — already the newest age-eligible Python-3.12 release |
| `pillow` | runtime | `13.0.0` | `13.0.0` | `13.0.0` | held — 13.0.0 remains the newest upstream release and the GHSA-rr9w-vmjp-9cg9 scan still lists no fixed version; the vulnerable ImageMath operation is not imported or evaluated by the application |
| `pip` | release-build worker bootstrap | `26.3` | `26.3.1` | `26.3.1` | updated — pure-Python patch release covering the supported worker Python 3.10–3.12 range; 12.8 days old at inventory |
| `plotly` | runtime | `7.2.0` | `7.2.0` | `7.2.0` | held — already the newest age-eligible Python-3.12 release |
| `pluggy` | development | `1.7.0` | `1.7.0` | `1.7.0` | held — already the newest age-eligible Python-3.12 release |
| `psycopg` | runtime | `3.3.10` | `3.3.10` | `3.3.10` | held — already the newest age-eligible Python-3.12 release |
| `psycopg-binary` | runtime | `3.3.10` | `3.3.10` | `3.3.10` | pin made explicit — already resolved exactly by psycopg[binary]==3.3.10, but explicit closure pinning removes reliance on transitive metadata; cp312 Linux and Windows binary wheels exist |
| `pycparser` | runtime | `3.12` | `3.12` | `3.12` | held — already the newest age-eligible Python-3.12 release |
| `pygments` | development | `2.21.0` | `2.21.0` | `2.21.0` | held — 2.21.1 was only 0.4 days old, below the seven-day minimum, even though it contains desirable lexer ReDoS/infinite-loop fixes; development-only dependency |
| `pynacl` | runtime | `1.6.2` | `1.6.2` | `1.6.2` | held — already the newest age-eligible Python-3.12 release |
| `pytest` | development | `9.2.0` | `9.2.0` | `9.2.0` | held — already the newest age-eligible Python-3.12 release |
| `python-dateutil` | runtime | `2.9.0.post0` | `4.0.0` | `4.0.0` | updated — evaluated major release: Python >=3.11 is compatible with the supported Python 3.12 runtime, the application has no direct dateutil import, botocore explicitly accepts <5, the breaking change is stricter rejection of malformed ISO fields, and the release removes the last six dependency |
| `python-docx` | runtime | `1.2.0` | `1.2.0` | `1.2.0` | held — already the newest age-eligible Python-3.12 release |
| `requests` | runtime | `2.34.2` | `2.34.2` | `2.34.2` | held — already the newest age-eligible Python-3.12 release |
| `s3transfer` | runtime | `0.19.3` | `0.19.4` | `0.19.4` | updated — compatible 0.19.x CRT credential/redirect bug-fix release; 0.19.5 was still inside the seven-day window |
| `signxml` | runtime | `5.4.0` | `5.4.0` | `5.4.0` | held — every release newer than 5.4.0 (5.4.1 through 5.6.1) was inside the seven-day minimum-age window; those releases contain substantial XML-signature/XAdES validation changes requiring focused SAML review once aged |
| `six` | runtime | `1.17.0` | `removed` | `1.17.0` | removed — no application import remains and python-dateutil 4.x no longer depends on it; pip resolution confirms it is absent from the 58-wheel runtime closure |
| `sqlalchemy` | runtime | `2.1.10` | `2.1.10` | `2.1.10` | held — already the newest age-eligible Python-3.12 release |
| `typing-extensions` | runtime | `4.16.0` | `4.16.0` | `4.16.0` | held — already the newest age-eligible Python-3.12 release |
| `tzdata` | runtime | `2026.6` | `2026.6` | `2026.6` | held — already the newest age-eligible Python-3.12 release |
| `urllib3` | runtime | `2.8.0` | `2.8.1` | `2.8.1` | updated — 2.8.1 is a security patch for GHSA-rhw4-jf8v-p749, GHSA-8qhf-47q9-4g2j, GHSA-3964-798m-7ccq and GHSA-c576-wqhc-7pm8; it was 7.8 days old at inventory and supports Python >=3.10 |
| `waitress` | runtime | `3.0.2` | `3.0.2` | `3.0.2` | held — already the newest age-eligible Python-3.12 release |
| `werkzeug` | runtime | `3.1.9` | `3.1.9` | `3.1.9` | held — already the newest age-eligible Python-3.12 release |
| `wtforms` | runtime | `3.3.2` | `3.3.2` | `3.3.2` | held — already the newest age-eligible Python-3.12 release |

## Focused implementation feedback

- `tests/test_tm_dependency_maintenance.py`: 5 passed. The tests pin the exact
  updated versions, require explicit closure pins, prove six is absent, and
  require a one-to-one requirements/wheelhouse closure plus licence evidence
  for every vendored runtime wheel, and pin the updated release-build wheel
  versions.
- `tests/test_tm_storage_destinations.py`: 11 passed, including the S3-compatible
  storage upload path under boto3/botocore/s3transfer 1.45.1/1.45.1/0.19.4.
- Import/timestamp smoke: boto3 1.45.1, botocore 1.45.1, idna 3.22,
  requests 2.34.2 and urllib3 2.8.1 imported; valid ISO parsing through both
  dateutil and botocore returned the expected UTC instant; requests resolves
  urllib3 2.8.1.

## External heavyweight verification

Independent verification passed at `2026-12-23T04:19:01+01:00`:

- `py_compile` of `tests/test_tm_dependency_maintenance.py` passed.
- The all-template Jinja parse passed.
- The additive Alembic chain applied cleanly on a fresh SQLite database. This
  row makes no schema migration; the chain check is regression evidence rather
  than validation of a new migration.
- The memory-capped Test Management/module/workspace regression core passed
  **1044 tests in 931.45 seconds**. The 158 warnings were the pre-existing
  deprecation and pytest-collection categories already present before this
  maintenance row.
- The memory-capped SonarLint pass scanned 504 Python files with zero file
  errors, zero Major-or-higher findings and zero findings in the one changed
  Python file. Four scan-wide Minor/Low `python:S7504` diagnostics remain in
  unchanged pre-existing mutation-safe snapshot code in
  `testorchestrator/audit_integrity.py`, `testorchestrator/ingest.py`,
  `testorchestrator/op_log_integrity.py` and
  `testorchestrator/tm/api_routes.py`.

## Remaining caveats

- PyPI release ages, vulnerability results and “latest eligible” decisions are
  point-in-time evidence from 2026-12-23; later upstream releases or advisories
  do not retroactively invalidate this record.
- Pillow remains upstream-held because no fixed release exists; Authlib,
  SignXML, Pygments and newer AWS/S3 releases remain age- or compatibility-held
  for the precise reasons in the inventory rather than overlooked.
- The offline wheelhouse evidence is the repository's Python 3.12 Linux-x86_64
  vendored closure. Updated packages in this pass are pure-Python
  cross-platform wheels; unchanged native dependencies retain their separate
  platform packaging paths.
