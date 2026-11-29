# Python 3.14 migration audit (documentation only — no implementation)

Status: owner-question assessment, 2.8.0 verification phase. Nothing in this
document is implemented. The product currently pins and tests **Python 3.12**;
Ubuntu 26.04 ships Python 3.14 natively.

## Verdict

Migration is feasible and worth scheduling post-2.8.0, but it is a versioned
migration project with packaging, installer, and dependency-audit stages —
not a configuration change. Mixing it into 2.8.0 verification evidence would
conflate two independent variables, so the 2.8.0 browser-test evidence uses a
purpose-built 3.12 on the verification VM.

## Dependency wheel evidence (spot-checked 2026-11)

Compiled pins probed against PyPI for cp314 manylinux wheels:

| package          | pin     | cp314 wheel |
|------------------|---------|-------------|
| cryptography     | 50.0.2  | yes         |
| Pillow           | 13.0.0  | yes (21 cp314 wheels incl. manylinux x86_64) |
| lxml             | 6.1.3   | yes         |
| cffi             | 2.1.1   | yes         |
| MarkupSafe       | 3.0.4   | yes         |

Most remaining pins (Flask 3.1.3, SQLAlchemy 2.1.8, Werkzeug, Jinja2,
plotly 7.1.0, fpdf2 2.9.0, python-docx 1.2.0, openpyxl 3.1.5, et-xmlfile,
fonttools) are pure Python and carry no abi tag. **Not yet audited:**
argon2-cffi-bindings 26.1.0 (compiled bindings), the Kaleido optional chain
(kaleido 1.5.2, choreographer 1.4.0, logistro 2.0.1, simplejson 4.3.0 —
simplejson has optional C speedups), and **Windows cp314 wheels for every
compiled pin** — Linux-only availability is not sufficient because the
Windows installer matters.

## Known code-level compatibility items

- The suite already emits `DeprecationWarning: The default datetime adapter
  is deprecated as of Python 3.12` in migration tests. 3.14 tightens or
  removes several things 3.12 only warns about; expect a warning-triage pass.
- Python 3.14 changes to be checked against the codebase: template-string
  support (no impact expected), concurrent-interpreter machinery (unused),
  `asyncio` API removals, `sqlite3` adapter cleanup, importlib/zipimport
  changes affecting PyInstaller frozen behavior, and removal of long-
  deprecated `urllib`/`pathlib` spellings. No inventory exists yet — the
  audit stage must grep for the deprecations the 3.12 suite already prints.
- Test infrastructure: pytest and plugin pins must support 3.14.

## Packaging/installer impact

- `scripts/init_env.py` and the Linux installer embed or build a specific
  Python; version assumptions must move together with validation evidence.
- The Windows installer uses the embeddable CPython distro — a new artifact
  class to download, hash-pin, and license-check.
- **PyInstaller** historically lags new CPython releases; the frozen build
  cannot move until upstream support is confirmed, and the frozen optional-
  Kaleido limitation already documented applies equally.
- Hash-pinned artifacts: every changed wheel/installer artifact needs fresh
  PyPI hash verification and license-notice regeneration per the pin policy.

## Proposed stage plan (post-2.8.0)

1. Wheel-availability audit: all ~45 runtime pins + test pins + Kaleido
   chain, Linux **and** Windows, recorded in a table like the one above.
2. Warning inventory: run the full serial suite on 3.12 with
   `-W error::DeprecationWarning` selectively to enumerate what 3.14 breaks.
3. Branch the interpreter, fix what breaks, re-run the full serial suite on
   3.14 with counts reported per suite — acceptance gate: parity with the
   3.12 baseline (1317 passed / 18 skipped / 8 pre-existing browser errors).
4. Installer stage: Linux then Windows fresh install + upgrade evidence on
   clean guests, exactly the 2.8.0 standard.
5. Only then change the documented supported-interpreter matrix; keep 3.12
   supported through the transition release.
