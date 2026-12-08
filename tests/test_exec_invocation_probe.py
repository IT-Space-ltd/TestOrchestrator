"""A node-framework runtime misconfigured with `node` as its executable
passes the PATH probes but dies at dispatch with 'bad option:
--no-install' (found in matrix wave-3: jest runs produced no result
data). The probe must test the configured executable with the exact
npx-style invocation shape dispatch uses, and the readiness summary
must name the misconfiguration."""
import os
import stat
import subprocess
import tempfile

from testorchestrator.adapters import nodefw
from testorchestrator.runner_readiness import _summarize


def _run_check(exe, d):
    check = '''XE="%s"
[ -z "$XE" ] && XE=npx
if "$XE" --no-install --version >/dev/null 2>&1; then
  echo "exec_invocation=ok"
else
  echo "exec_invocation=incompatible"
fi''' % exe
    env = dict(os.environ, PATH=d + ":" + os.environ["PATH"])
    return subprocess.run(["sh", "-c", check], capture_output=True,
                          text=True, env=env).stdout


def test_probe_embeds_configured_executable():
    scripts = nodefw.probe_scripts("jest", "", exe="/opt/x/node")
    assert 'XE="/opt/x/node"' in scripts["probe.sh"]
    # default (no exe configured) leaves the template empty -> PATH npx
    scripts = nodefw.probe_scripts("jest", "")
    assert 'XE=""' in scripts["probe.sh"]
    # windows cmd carries the same substitution
    scripts = nodefw.probe_scripts("jest", "", exe="C:\\n\\npx.cmd")
    assert "set XE=C:\\n\\npx.cmd" in scripts["probe.cmd"]


def test_exec_invocation_shape_posix():
    d = tempfile.mkdtemp()
    node = os.path.join(d, "node")
    with open(node, "w") as fh:
        fh.write('#!/bin/sh\nfor a in "$@"; do [ "$a" = "--no-install" ]'
                 ' && { echo "bad option" >&2; exit 9; }; done\n'
                 'echo v24.0.0\n')
    os.chmod(node, 0o755)
    npx = os.path.join(d, "npx")
    with open(npx, "w") as fh:
        fh.write('#!/bin/sh\necho 11.0.0\nexit 0\n')
    os.chmod(npx, 0o755)
    assert "incompatible" in _run_check(node, d)
    assert "exec_invocation=ok" in _run_check(npx, d)
    assert "exec_invocation=ok" in _run_check("", d)  # PATH npx fallback


def test_summarize_names_misconfigured_executable():
    msg = _summarize(
        {"exec_invocation": "incompatible - the configured executable "
                            "'/usr/local/bin/node' cannot consume "
                            "npx-style arguments",
         "node": "v24.0.0", "npx": "11.0.0"}, "jest")
    assert "npx-style" in msg
    # absent marker (older probe output) must not block readiness
    msg2 = _summarize({"node": "v24.0.0", "npx": "11.0.0"}, "jest")
    assert "npx-style" not in msg2


def test_probe_sh_still_posix_clean():
    body = nodefw.probe_scripts("jest", "", exe="/x/npx")["probe.sh"]
    res = subprocess.run(["sh", "-n"], input=body.encode(),
                         capture_output=True)
    assert res.returncode == 0, res.stderr.decode()[:200]


def test_create_execution_pins_binding_sha(app):
    """Reproducibility: a headless caller that omits source_sha still
    gets the binding's synced sha pinned in the snapshot — an unpinned
    execution cannot be reproduced or audited."""
    import json
    from testorchestrator import dispatch as d
    from testorchestrator.execution import (FrameworkProject, GitBinding,
                                            Project)
    from testorchestrator.extensions import db
    with app.app_context():
        p = Project(name="sha-pin")
        db.session.add(p)
        db.session.flush()
        b = GitBinding(project_id=p.id, name="b", url="/x",
                       worktree_path="/tmp/nowhere-sha-pin",
                       last_synced_sha="abc123" + "0" * 34)
        db.session.add(b)
        db.session.commit()
        ex = d.create_execution(
            "u", None, binding=b,
            run_config={"framework": "jest", "native_collect": True,
                        "collect_roots": ["."]})
        assert ex.source_sha == "abc123" + "0" * 34
        snap = json.loads(ex.snapshot_json)
        assert snap["source_sha"] == "abc123" + "0" * 34


def test_probe_versions_come_from_configured_toolchain_not_path(tmp_path):
    """The readiness probe must report the runtime's CONFIGURED
    executable/toolchain, not an unrelated global node/npm/npx first on
    PATH (installed-worker defect: probe showed global npx 10.9.0 while
    configured toolchain was npm 10.2.4)."""
    tool = tmp_path / "tool"
    pathd = tmp_path / "path"
    work = tmp_path / "work"
    for d in (tool, pathd, work):
        d.mkdir()

    def write_exe(path, body):
        path.write_text(body)
        path.chmod(0o755)

    write_exe(tool / "node", "#!/bin/sh\necho v20.99.0\n")
    write_exe(tool / "npm", "#!/bin/sh\necho 10.2.99\n")
    write_exe(tool / "npx", """#!/bin/sh
if [ "$1" = "--no-install" ] && [ "$2" = "jest" ] && [ "$3" = "--version" ]; then echo 29.99.0; exit 0; fi
if [ "$1" = "--no-install" ] && [ "$2" = "jest" ] && [ "$3" = "--listTests" ]; then echo '[]'; exit 0; fi
echo 10.2.99
""")
    # Conflicting global tools first on PATH — must not be reported.
    write_exe(pathd / "node", "#!/bin/sh\necho v999.0.0\n")
    write_exe(pathd / "npm", "#!/bin/sh\necho 999\n")
    write_exe(pathd / "npx", "#!/bin/sh\necho 999\n")

    body = nodefw.probe_scripts("jest", "", exe=str(tool / "npx"))["probe.sh"]
    (work / "probe.sh").write_text(body)
    env = dict(os.environ, PATH=str(pathd) + ":" + os.environ["PATH"])
    res = subprocess.run(["sh", "probe.sh"], cwd=work, env=env,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "TO-PROBE node=v20.99.0" in res.stdout
    assert "TO-PROBE npm=10.2.99" in res.stdout
    assert "TO-PROBE npx=10.2.99" in res.stdout
    assert "TO-PROBE jest=29.99.0" in res.stdout
    assert "999" not in res.stdout


def test_cypress_probe_missing_package_marks_binary_unverified(tmp_path):
    """Before deps_prepare there is no project package for npx to
    resolve; the probe must not convert that into a false 'binary
    unavailable' toolchain verdict."""
    tool = tmp_path / "tool"
    work = tmp_path / "work"
    tool.mkdir()
    work.mkdir()
    for name, version in (("node", "v20.99.0"), ("npm", "10.2.99")):
        p = tool / name
        p.write_text(f"#!/bin/sh\necho {version}\n")
        p.chmod(0o755)
    npx = tool / "npx"
    npx.write_text("""#!/bin/sh
# resolvable as npx itself, but no project cypress package
if [ "$1" = "--no-install" ] && [ "$2" = "--version" ]; then echo 10.2.99; exit 0; fi
if [ "$1" = "--no-install" ] && [ "$2" = "cypress" ]; then exit 1; fi
echo 10.2.99
""")
    npx.chmod(0o755)
    body = nodefw.probe_scripts("cypress", "", exe=str(npx))["probe.sh"]
    (work / "probe.sh").write_text(body)
    res = subprocess.run(["sh", "probe.sh"], cwd=work,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "TO-PROBE cypress=missing" in res.stdout
    assert "TO-PROBE cypress_binary=unverified" in res.stdout
    assert "cypress_binary=unavailable" not in res.stdout
