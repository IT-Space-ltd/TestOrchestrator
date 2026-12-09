"""Node.js browser-test runners: Playwright Test and Cypress (§2.6.0).

These are *runtimes*, not transports — dispatch still flows through
the existing Buildbot worker / agentless-SSH paths. What changes vs
KRE is only the rendered argv/env and where reports land:

  - everything runs inside the staged project root via ``npx`` —
    project-pinned dependencies, never bundled with the package;
  - all output is steered under ``Reports/`` so the existing
    DirectoryUpload / SFTP collect path picks it up unchanged;
  - JUnit XML is produced by the frameworks' own reporters and parsed
    by the shared results.parse_junit normalizer.

Prerequisites live on the TARGET host (Node.js + project deps +
browsers) — documented in the Admin manual; the readiness probe in
this module is what verifies them on the selected target under the
same account the run will use.
"""

KINDS = ("playwright", "cypress", "jest")

# Browser names each framework's CLI understands. Anything else is
# rejected before dispatch — never silently substitute (spec §1).
_BROWSERS = {
    "playwright": ("chromium", "firefox", "webkit", "msedge"),
    "cypress": ("chrome", "chromium", "edge", "electron", "firefox"),
    "jest": (),
}


def validate_browser(kind: str, browser: str) -> tuple:
    """(ok, value): empty means 'framework default' — permitted.
    An unknown name is a config error, not a silent substitution."""
    b = (browser or "").strip().lower()
    if not b:
        return True, ""
    if b in _BROWSERS.get(kind, ()):
        return True, b
    return False, (
        f"browser {browser!r} is not supported by {kind} "
        f"(choose from {', '.join(_BROWSERS[kind])} or leave the "
        "framework default)")


def _playwright_args(browser, spec, workers, shard, projects,
                     test_pattern):
    args = ["playwright", "test",
            "--reporter=junit",
            "--output=Reports/test-results"]
    if browser:
        # playwright selects browsers via project names
        args += ["--project", browser]
    for proj in projects:
        args += ["--project", proj]
    if workers > 0:
        args += ["--workers", str(workers)]
    if shard:
        # i/N — the frozen unit assignment for partitioned runs
        args += ["--shard", shard]
    if test_pattern:
        # --grep is a regex over the title path — callers emit it
        # ONLY for natively validated unique titles, anchored.
        args += ["--grep", test_pattern]
    if spec:
        args += [spec]
    return args


def _cypress_args(browser, spec, headed):
    args = ["cypress", "run",
            "--reporter", "junit",
            "--reporter-options",
            "mochaFile=Reports/junit/junit-[hash].xml,"
            "toConsole=false",
            "--config",
            "screenshotsFolder=Reports/screenshots,"
            "videosFolder=Reports/videos"]
    if not headed:
        args += ["--headless"]
    if browser:
        args += ["--browser", browser]
    if spec:
        args += ["--spec", spec]
    return args


def _jest_args(spec, projects, test_pattern, path_pattern, list_tests):
    # --ci: non-interactive, never writes/updates snapshots.
    # --json outputFile is the structured-results contract.
    args = ["jest", "--ci",
            "--json", "--outputFile=Reports/jest.json"]
    if list_tests:
        args += ["--listTests"]
    for proj in projects:
        args += ["--selectProjects", proj]
    if test_pattern:
        # emitted ONLY for natively validated exact selections —
        # -t is a regex over the full name path.
        args += ["-t", test_pattern]
    if spec:
        args += ["--runTestsByPath", spec]
    if path_pattern:
        # jest positional args are regexes matched against test
        # FILE paths — the schedule form's 'test path pattern'.
        args += [path_pattern]
    return args


def build_args(kind: str, browser: str = "", spec: str = "",
               headed: bool = False, workers: int = 0,
               shard: str = "", projects=(), test_pattern: str = "",
               path_pattern: str = "",
               list_tests: bool = False) -> list:
    """argv after the npx executable — every output path inside
    Reports/ so collection finds junit + evidence untouched.

    Playwright writes JUnit only to the path named by
    PLAYWRIGHT_JUNIT_OUTPUT_FILE (env carried separately in the
    spec); traces/screenshots land under --output.
    Cypress' junit reporter emits one file per spec —
    mochaFile=junit-[hash].xml keeps later specs from overwriting
    earlier reports (spec §4).
    """
    # --no-install: a project without the framework installed fails
    # visibly — npx must never silently fetch a CLI (spec §3).
    args = ["--no-install"]
    if kind == "playwright":
        return args + _playwright_args(
            browser, spec, workers, shard, projects, test_pattern)
    if kind == "cypress":
        return args + _cypress_args(browser, spec, headed)
    if kind == "jest":
        return args + _jest_args(
            spec, projects, test_pattern, path_pattern, list_tests)
    raise ValueError(f"unknown node runner kind {kind!r}")


def junit_env(kind: str, win: bool = False) -> dict:
    """Extra environment the exec step needs — playwright's junit
    reporter writes nowhere without this."""
    env = {}
    if kind == "playwright":
        env["PLAYWRIGHT_JUNIT_OUTPUT_FILE"] = \
            "Reports/junit/results.xml"
    # A leaked ELECTRON_RUN_AS_NODE in the worker/SSH environment runs
    # Cypress' Electron binary as plain Node and fails with cryptic
    # cached-data errors — empty string is falsy, which disables it on
    # POSIX. On Windows an env entry with an empty value is still
    # present in the process environment block and Electron honours it
    # (MODULE_NOT_FOUND / empty requireStack) — the key must be omitted
    # entirely there (an env map can only set, never unset).
    if not win:
        env["ELECTRON_RUN_AS_NODE"] = ""
    return env


# ---------- readiness probe -------------------------------------------------
#
# The probe is a tiny script staged AS the run source — same builder,
# same account, same workspace mechanics as a real run. It never
# installs anything: `npx --no-install` fails visibly when the
# framework is absent. Markers TO-PROBE <key>=<value> are collected
# from the step log; Reports/probe.txt carries the same lines as an
# artifact.

PROBE_MARKER = "TO-PROBE"

PROBE_SH = """#!/bin/sh
# TestOrchestrator runner-readiness probe (POSIX).
# Prints TO-PROBE markers; exits 0 always — the markers carry the verdict.
set +e
R=Reports
mkdir -p "$R"
L="$R/probe.txt"; : > "$L"
p() { echo "TO-PROBE $1"; echo "TO-PROBE $1" >> "$L"; }
# Probe the CONFIGURED toolchain, not whatever unrelated node/npx the
# service account happens to have on PATH. An absolute npx normally has
# node/npm siblings; PATH-resolution remains the fallback for the
# documented empty-executable configuration.
XE="%EXE%"
[ -z "$XE" ] && XE=npx
NODE=node
NPM=npm
case "$XE" in
  */*)
    XD=$(dirname "$XE")
    [ -x "$XD/node" ] && NODE="$XD/node"
    [ -x "$XD/npm" ] && NPM="$XD/npm"
    ;;
esac
p "connectivity=ok"
"$NODE" --version >/dev/null 2>&1 \\
  && p "node=$("$NODE" --version)" \\
  || p "node=missing"
"$XE" --version >/dev/null 2>&1 \\
  && p "npx=$("$XE" --version)" \\
  || p "npx=missing"
"$NPM" --version >/dev/null 2>&1 \\
  && p "npm=$("$NPM" --version)" \\
  || p "npm=missing (needed for pinned project deps)"
case "%KIND%" in
  playwright)
    v=$("$XE" --no-install playwright --version 2>/dev/null)
    [ -n "$v" ] && p "playwright=$v" \\
      || p "playwright=missing (npx --no-install playwright --version failed) — install with: npm ci in the project root, or npm install @playwright/test"
    # Browser-executable compatibility: the playwright version resolvable
    # HERE names the exact browser build it needs — presence of some
    # ms-playwright cache is not evidence the REQUIRED one exists
    # (1148-vs-1255 class mismatch). --dry-run never downloads; it only
    # prints where the required browser would be installed.
    if [ -n "$v" ]; then
      loc=$("$XE" --no-install playwright install --dry-run chromium 2>/dev/null \\
            | sed -n 's/^  *Install location: *//p' | head -1)
      if [ -n "$loc" ]; then
        if [ -d "$loc" ] && [ -n "$(ls "$loc" 2>/dev/null)" ]; then
          p "playwright_browser=ok ($loc)"
        else
          p "playwright_browser=missing-or-incompatible (required: $loc — install with the project-pinned playwright: npx playwright install chromium)"
        fi
      else
        p "playwright_browser=unverified (could not resolve required browser at probe time)"
      fi
    else
      # project-pinned version unknowable until deps_prepare runs — must
      # not read as an unconditional readiness promise.
      p "playwright_browser=unverified (playwright not resolvable at probe time — the run-time npm ci selects the version)"
    fi
    ;;
  cypress)
    v=$("$XE" --no-install cypress version 2>/dev/null | head -1)
    [ -n "$v" ] && p "cypress=$v" \\
      || p "cypress=missing (npx --no-install cypress version failed) — install with: npm ci in the project root, or npm install cypress"
    if [ -n "$v" ]; then
      "$XE" --no-install cypress verify >/dev/null 2>&1 \\
        && p "cypress_binary=ok" \\
        || p "cypress_binary=unavailable to this account"
    else
      # Cypress' binary is version-specific and the project-pinned
      # version is only knowable after the run-time npm ci step. A
      # pre-dependency probe cannot verify it — say so instead of
      # misreporting the missing package as a missing binary.
      p "cypress_binary=unverified (cypress not resolvable at probe time — the run-time npm ci selects the version)"
    fi
    ;;
  jest)
    v=$("$XE" --no-install jest --version 2>/dev/null | head -1)
    [ -n "$v" ] && p "jest=$v" \\
      || p "jest=missing (npx --no-install jest --version failed) — not fatal when the npm ci prepare step is on: it installs project deps at run time (lockfile required). Otherwise install with: npm ci in the project root, or npm install jest"
    "$XE" --no-install jest --listTests --json 2>/dev/null | head -c1 \\
      | grep -q '\\[' && p "jest_listtests=ok" \\
      || p "jest_listtests=unsupported-or-failed"
    ;;
esac
for b in google-chrome chromium chromium-browser microsoft-edge firefox; do
  command -v $b >/dev/null 2>&1 && p "browser_$b=present"
done
[ -d "$HOME/.cache/ms-playwright" ] \\
  && p "playwright_browsers=present" \\
  || p "playwright_browsers=absent (~/.cache/ms-playwright)"
mkdir -p Reports/.wtest && rmdir Reports/.wtest \\
  && p "workspace_write=ok" || p "workspace_write=denied"
if [ -n "%APP_URL%" ]; then
  curl -sf -m 10 -o /dev/null "%APP_URL%" \\
    && p "app_url=reachable" || p "app_url=UNREACHABLE from this target"
else
  p "app_url=not-configured (no application URL to check)"
fi
command -v sftp-server >/dev/null 2>&1 || command -v /usr/lib/sftp-server >/dev/null 2>&1
[ $? -eq 0 ] && p "sftp=ok" || p "sftp=not verified"
# The dispatch invocation runs the runtime's configured executable
# with npx-style flags (--no-install <framework> ...). Probe that exact
# shape: a runtime mistakenly pointed at `node` passes the PATH checks
# above but dies at run time with 'bad option: --no-install'.
if "$XE" --no-install --version >/dev/null 2>&1; then
  p "exec_invocation=ok ($XE)"
else
  p "exec_invocation=incompatible - the configured executable '$XE' cannot consume npx-style arguments (--no-install); point the runtime executable_path at npx, not node"
fi
p "done=1"
"""

PROBE_CMD = r"""@echo off
rem TestOrchestrator runner-readiness probe (Windows cmd).
setlocal enabledelayedexpansion
if not exist Reports mkdir Reports
set L=Reports\probe.txt
type nul > "%L%"
rem cmd.exe constraints honoured below: 'call :label' aborts the script
rem inside if/for parens (inline echo pairs used instead); npx/npm
rem resolve to .cmd shims — invoking one bare transfers control and
rem never returns, so inline invocations go through 'call'; and
rem 'X && (...) || (...)' can emit BOTH branches when the middle group
rem leaves a nonzero code — every conditional therefore sits on a
rem two-line '<test>' + 'if errorlevel 1 (...) else (...)' pair.
call :p connectivity=ok
where node >nul 2>&1
if errorlevel 1 (echo TO-PROBE node=missing & >>"%L%" echo TO-PROBE node=missing) else (for /f "delims=" %%v in ('node --version 2^>nul') do (echo TO-PROBE node=%%v & >>"%L%" echo TO-PROBE node=%%v))
where npx >nul 2>&1
if errorlevel 1 (echo TO-PROBE npx=missing & >>"%L%" echo TO-PROBE npx=missing) else (for /f "delims=" %%v in ('call npx --version 2^>nul') do (echo TO-PROBE npx=%%v & >>"%L%" echo TO-PROBE npx=%%v))
where npm >nul 2>&1
if errorlevel 1 (echo TO-PROBE npm=missing ^(needed for pinned project deps^) & >>"%L%" echo TO-PROBE npm=missing ^(needed for pinned project deps^)) else (for /f "delims=" %%v in ('call npm --version 2^>nul') do (echo TO-PROBE npm=%%v & >>"%L%" echo TO-PROBE npm=%%v))
if not "%KIND%"=="playwright" goto nopw
call npx --no-install playwright --version >nul 2>&1
if errorlevel 1 (echo TO-PROBE playwright=missing & >>"%L%" echo TO-PROBE playwright=missing) else (for /f "delims=" %%v in ('call npx --no-install playwright --version 2^>nul') do (echo TO-PROBE playwright=%%v & >>"%L%" echo TO-PROBE playwright=%%v))
:nopw
if not "%KIND%"=="cypress" goto nocy
call npx --no-install cypress version >nul 2>&1
if errorlevel 1 (echo TO-PROBE cypress=missing & >>"%L%" echo TO-PROBE cypress=missing) else (echo TO-PROBE cypress=installed & >>"%L%" echo TO-PROBE cypress=installed)
call npx --no-install cypress verify >nul 2>&1
if errorlevel 1 (echo TO-PROBE cypress_binary=unavailable to this account & >>"%L%" echo TO-PROBE cypress_binary=unavailable to this account) else (echo TO-PROBE cypress_binary=ok & >>"%L%" echo TO-PROBE cypress_binary=ok)
:nocy
if not "%KIND%"=="jest" goto noje
call npx --no-install jest --version >nul 2>&1
if errorlevel 1 (echo TO-PROBE jest=missing & >>"%L%" echo TO-PROBE jest=missing) else (for /f "delims=" %%v in ('call npx --no-install jest --version 2^>nul') do (echo TO-PROBE jest=%%v & >>"%L%" echo TO-PROBE jest=%%v))
:noje
for %%b in (chrome.exe msedge.exe firefox.exe) do call browserchk.cmd %%b
rmdir Reports\.wtest 2>nul & mkdir Reports\.wtest 2>nul & rmdir Reports\.wtest 2>nul
if errorlevel 1 (echo TO-PROBE workspace_write=denied & >>"%L%" echo TO-PROBE workspace_write=denied) else (echo TO-PROBE workspace_write=ok & >>"%L%" echo TO-PROBE workspace_write=ok)
if "%APP_URL%"=="" goto noappurl
curl -sf -m 10 -o nul "%APP_URL%" >nul 2>&1
if errorlevel 1 (echo TO-PROBE app_url=UNREACHABLE from this target & >>"%L%" echo TO-PROBE app_url=UNREACHABLE from this target) else (echo TO-PROBE app_url=reachable & >>"%L%" echo TO-PROBE app_url=reachable)
goto appdone
:noappurl
call :p app_url=not-configured
:appdone
rem Same invocation-shape check for Windows: the configured executable
rem must accept npx-style flags.
set XE=%EXE%
if "%XE%"=="" set XE=npx
call "%XE%" --no-install --version >nul 2>&1
if errorlevel 1 (echo TO-PROBE exec_invocation=incompatible - the configured executable '%XE%' cannot consume npx-style arguments; point the runtime executable_path at npx, not node & >>"%L%" echo TO-PROBE exec_invocation=incompatible - configured executable cannot consume npx-style arguments) else (echo TO-PROBE exec_invocation=ok & >>"%L%" echo TO-PROBE exec_invocation=ok)
call :p done=1
exit /b 0
:p
>>"%L%" echo TO-PROBE %*
echo TO-PROBE %*
exit /b 0
"""

# Helper invoked as 'call browserchk.cmd <exe>' from inside the probe's
# for-loop — 'call :label' is illegal inside for-DO, 'call file.cmd'
# is legal everywhere. %L% is inherited from the caller's env.
BROWSERCHK_CMD = r"""@echo off
where %1 >nul 2>&1
if not errorlevel 1 (echo TO-PROBE browser_%1=present & >>"%L%" echo TO-PROBE browser_%1=present)
exit /b 0
"""


def probe_scripts(kind: str, app_url: str = "", exe: str = "") -> dict:
    """Filename -> content for the staged readiness source. ``exe`` is
    the runtime's configured executable_path — the probe verifies it
    can consume the npx-style invocation dispatch will use."""
    exe = (exe or "").strip()
    return {
        "probe.sh": PROBE_SH.replace("%KIND%", kind)
                            .replace("%APP_URL%", app_url or "")
                            .replace("%EXE%", exe),
        "probe.cmd": PROBE_CMD.replace("%KIND%", kind)
                              .replace("%APP_URL%", app_url or "")
                              .replace("%EXE%", exe)
                              .replace("\n", "\r\n"),
        "browserchk.cmd": BROWSERCHK_CMD.replace("\n", "\r\n"),
    }


def probe_argv(os_arch: str) -> list:
    """Entry argv for the probe on the worker — batch on Windows,
    POSIX sh everywhere else."""
    win = (os_arch or "").lower().startswith("win")
    return ["cmd", "/c", "probe.cmd"] if win else ["sh", "probe.sh"]


def parse_probe(text: str) -> dict:
    """TO-PROBE marker lines -> {key: value} for the readiness UI."""
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith(PROBE_MARKER + " "):
            continue
        kv = line[len(PROBE_MARKER) + 1:]
        if "=" in kv:
            k, _, v = kv.partition("=")
            out[k.strip()] = v.strip()
    return out
