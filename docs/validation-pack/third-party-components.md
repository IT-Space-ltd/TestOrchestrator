# Third-party components

The product's authoritative machine-readable dependency inventory is generated at package build time in the release `*.manifest.json`; licence texts and notices ship under `3rdparty/licenses` and the application's **Third-party notices & licences** page. Corresponding-source archives required by copyleft components ship under `3rdparty/corresponding-sources`.

## Principal component groups

| Group | Use | Distribution notes |
|---|---|---|
| Python runtime and pinned Python packages | Application runtime | Standard Linux packages bundle a pinned Python runtime/wheels; frozen Linux packages use a PyInstaller onedir; the Windows controller embeds Python and pinned win_amd64 wheels |
| Flask, SQLAlchemy, Alembic and related Python libraries | Web application, ORM, migrations | Pinned through `requirements.txt`; licence evidence in notices |
| Cryptography/argon2/passlib-style authentication libraries | Encryption, password and secret protection | Pinned dependency; secret values are not embedded in evidence records |
| Buildbot | Orchestration controller/worker infrastructure | Bundled only in approved builds; corresponding sources are distributed where required |
| reporting-labs vendored component | Enhanced reporting backend | Vendored pinned MIT-licensed component with licence text |
| fpdf2 and report-generation dependencies | PDF/document generation | Pinned/vendored as documented in corresponding-source inventory |
| pytest and its pinned transitive test-only dependencies | Automated validation regression evidence | Test source ships in the release payload; pytest is not a production runtime component and is installed only in a disposable validation environment when the customer chooses to re-run the evidence tests |
| Katalon Runtime Engine | Optional external execution runtime | Customer/operator installed and licensed; never bundled or modified by the product |
| Java runtime | External prerequisite where a customer component needs it | Not bundled in current Linux package |

## Validation use

For release acceptance, verify that the package manifest, notices page and licence/corresponding-source directories are present. Record the exact package SHA-256 and installed build. A discrepancy in installed payload files is detected by the product's installation verification.
