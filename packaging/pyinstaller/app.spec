# -*- mode: python ; coding: utf-8 -*-
"""Focused frozen build — web app + worker + flask CLI + migrations.
Run: pyinstaller --clean packaging/pyinstaller/app.spec
Output: dist/frozen/testorchestrator/ (onedir, no external python)."""
from PyInstaller.utils.hooks import collect_all, collect_data_files
import os
ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))

datas, binaries, hiddenimports = [], [], []
for pkg in ("testorchestrator", "flask", "flask_wtf", "wtforms",
            "flask_sqlalchemy", "flask_migrate", "flask_login",
            "sqlalchemy", "alembic", "waitress", "jinja2", "mako",
            "werkzeug", "click", "dulwich", "requests",
            "urllib3", "certifi", "charset_normalizer", "idna",
            "cryptography", "cffi", "argon2", "mako.template",
            "itsdangerous", "blinker", "markupsafe", "pycparser",
            "typing_extensions", "fpdf", "PIL", "fontTools",
            "docx", "lxml", "openpyxl", "et_xmlfile",
            "paramiko", "bcrypt", "nacl",
            "ldap3", "pyasn1", "authlib", "joserfc", "signxml"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception:
        pass
# Source-tree package: hook collection skips it — ship data explicitly.
# scripts/to_ssh_exec.py is invoked BY PATH as the agentless-SSH
# dispatcher (sys.executable surrogate) — it must exist as a real file
# under _internal/scripts in the frozen layout.
datas.append((os.path.join(ROOT, "scripts", "to_ssh_exec.py"), "scripts"))
# Distributed ingestion client — served for download at
# /system/integrations/client; pipelines run it with python3.
datas.append((os.path.join(ROOT, "tools", "ingest-client", "to_ingest.py"), "client"))
for src, dest in (("testorchestrator/templates","testorchestrator/templates"),
                  ("testorchestrator/static","testorchestrator/static"),
                  ("testorchestrator/export_assets","testorchestrator/export_assets"),
                  ("migrations","migrations"), ("release","release")):
    p = os.path.join(ROOT, src)
    for f in sorted(__import__("pathlib").Path(p).rglob("*")):
        if f.is_file():
            datas.append((str(f), dest if f.parent == __import__("pathlib").Path(p)
                          else str(f.parent.relative_to(ROOT))))
# Vendored reporting-labs (3rdparty/reporting_labs, traced via
# pathex=[ROOT, ROOT/3rdparty]): non-.py package data must ship
# explicitly — template.html, py.typed, snippets, LICENSE/VENDORED.md.
# .py modules come through PYZ. The runtime bootstrap resolves the
# vendored dir from <root>/3rdparty when it is shipped as data.
for f in sorted(__import__("pathlib").Path(
        os.path.join(ROOT, "3rdparty", "reporting_labs")).rglob("*")):
    if f.is_file() and f.suffix != ".py":
        datas.append((str(f),
                      str(f.parent.relative_to(ROOT))))

a = Analysis([os.path.join(ROOT, "toctl.py")],
             pathex=[ROOT, os.path.join(ROOT, "3rdparty")],
             binaries=binaries,
             datas=datas, hiddenimports=hiddenimports +
             ["testorchestrator.main.routes","testorchestrator.portal.routes",
              "testorchestrator.system.routes","testorchestrator.agent_api",
              "testorchestrator.adapters.reporting_labs",
              "testorchestrator.adapters.kre",
              "testorchestrator.adapters.buildbot",
              "testorchestrator.junit_parse_worker",
              "logging.config","logging.handlers","sqlite3"],
             excludes=["tkinter","matplotlib","numpy","pandas","PyQt5","PyQt6","PySide2","PySide6","IPython","notebook","pytest","playwright"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="toctl",
          console=True)
coll = COLLECT(exe, a.binaries, a.datas, name="testorchestrator")
