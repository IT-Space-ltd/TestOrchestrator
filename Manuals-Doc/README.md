# Arktos Cryosphere — Manuals

Documentation for **Arktos Cryosphere 2.9.0**. Screenshot provenance includes pre-rename TestOrchestrator 2.8.0 installations; those captures remain labelled by the version that produced them.

| Document | Audience | Contents |
|---|---|---|
| [User-Manual.md](User-Manual.md) | Testers, test managers, product owners, admins | Everyday use: sign-in, projects, repositories, running suites, result import, reports, evidence |
| [Admin-Manual.md](Admin-Manual.md) | Administrators / operators | Installation, configuration, workers, security, backup, upgrade, maintenance, troubleshooting |
| [Screenshot-Doc/Screenshot-Index.md](Screenshot-Doc/Screenshot-Index.md) | Anyone | Index of all captured screens with captions and provenance |

Screenshots were captured on a real Linux install and on a seeded
documentation instance of the 2.8.0 final installation — the index lists each
frame's provenance.
Live-execution captures used a clearly-labelled fixture
KRE; no real secrets appear in any frame.
## Building the PDFs

From a Python environment with `markdown`, `playwright`, `pypdf`, and the
Chromium browser used by Playwright installed, run:

```bash
python Manuals-Doc/build_manual_pdfs.py --repo . --outdir /path/to/output
```

The script regenerates the transient `*.print.html` files, writes versioned
PDFs, validates internal anchors, and adds PDF outline/bookmark entries.
Generated print HTML is intentionally not committed.
