"""GoogleTest adapter — static source inspection produces
CANDIDATES only: `TEST()`/`TEST_F()`/`TEST_P()`/
`INSTANTIATE_TEST_SUITE_P` names are parseable, but the
authoritative executable identity requires running the compiled
binary's `--gtest_list_tests` — that happens ONLY in the isolated
worker/SSH native-collection stage (never in this process).
Executable identity is preserved alongside suite/test identity;
duplicate test names across binaries are disambiguated by the
executable path component.

Settings keys (fp.settings_json): build_dir, executables[]
(patterns), prepare_cmd, configure_cmd, build_cmd, gtest_args[],
timeout_s — executed worker-side, never during static preview.
"""
import re
from .base import (Item, Result, glob_match, iter_files,
                   read_text_bounded, rel_posix, setting)

KIND = "gtest"
_TEST_RE = re.compile(
    r"^\s*TEST(?:_F|_P)?\s*\(\s*([A-Za-z_][\w]*)\s*,\s*"
    r"([A-Za-z_][\w]*)\s*\)", re.M)
_INST_RE = re.compile(
    r"^\s*INSTANTIATE_TEST_SUITE_P\s*\(\s*([A-Za-z_][\w]*)", re.M)
_SRC_EXT = (".cc", ".cpp", ".cxx", ".c++")


def _gtest_tags(name, is_typed):
    if name.startswith("DISABLED_"):
        return "disabled"
    if is_typed:
        return "typed/param"
    return ""


def _scan_executables(base, build_dir, exe_pats, res):
    found = False
    if not (build_dir and (base / build_dir).is_dir()):
        return found
    import os
    for path in iter_files(base / build_dir, base, res.warnings):
        if not path.is_file():
            continue
        rel = rel_posix(path, base)
        if exe_pats and not glob_match(rel, exe_pats):
            continue
        if not os.access(path, os.X_OK):
            continue
        found = True
        res.items.append(Item(
            kind="suite", path=rel, name=path.name,
            parent=build_dir, node_id=rel,
            granularity="file", selectable=True,
            tags="executable"))
    return found


def _source_test_items(path, rel, text):
    for match in _TEST_RE.finditer(text):
        suite, name = match.group(1), match.group(2)
        is_typed = "_P(" in match.group(0)
        yield Item(
            kind="test", path=rel, name=f"{suite}.{name}",
            parent=path.stem,
            node_id=f"{suite}.{name}",
            granularity="test", selectable=False,
            tags=_gtest_tags(name, is_typed),
            warnings=("typed/parametrized — native "
                      "--gtest_list_tests resolves the "
                      "instantiated identity"
                      if is_typed else
                      "candidate — executable identity "
                      "needs native listing"))


def _instantiation_items(path, rel, text):
    for inst in _INST_RE.findall(text):
        yield Item(
            kind="test", path=rel, name=f"{inst}/*",
            parent=path.stem, node_id="",
            granularity="test", selectable=False,
            tags="instantiation",
            warnings="INSTANTIATE_TEST_SUITE_P — "
                     "instantiations resolve via native "
                     "listing")


def _source_text(path, base, exc, res):
    if path.suffix not in _SRC_EXT:
        return None, ""
    rel = rel_posix(path, base)
    if exc and glob_match(rel, exc):
        return None, rel
    return read_text_bounded(path, res.warnings, rel), rel


def _scan_source_file(path, base, exc, found_exe, exe_pats, res):
    text, rel = _source_text(path, base, exc, res)
    if text is None:
        return
    tests = list(_TEST_RE.finditer(text))
    if not tests:
        return
    res.items.append(Item(
        kind="suite", path=rel, name=path.stem,
        parent=str(path.parent.relative_to(base)),
        node_id=rel, granularity="file",
        selectable=bool(exe_pats) and found_exe,
        warnings="" if found_exe else
        "source-level unit — select via its executable",
        tags=f"{len(tests)} TESTs"))
    res.items.extend(_source_test_items(path, rel, text))
    instantiations = list(_instantiation_items(path, rel, text))
    res.items.extend(instantiations)
    if instantiations:
        res.needs_native = True
    res.needs_native = True


def _scan_sources(base, roots, exc, build_dir, found_exe, exe_pats, res):
    for root in roots:
        rd = base / root
        if not rd.is_dir():
            if not build_dir:
                res.warnings.append(f"test root {root!r} not found")
            continue
        for path in iter_files(rd, base, res.warnings):
            _scan_source_file(path, base, exc, found_exe, exe_pats, res)


def _gtest_effective_settings(ctx, res):
    settings = ctx.fp.settings()
    roots = ctx.fp.test_roots() or ["test", "tests"]
    res.effective["test_roots"] = setting(
        roots, "override" if ctx.fp.test_roots() else "default")
    exc = ctx.fp.exclude()
    res.effective["exclude"] = setting(
        exc, "override" if exc else "default")
    build_dir = settings.get("build_dir") or ""
    exe_pats = settings.get("executables") or []
    res.effective["build_dir"] = setting(
        build_dir, "override" if build_dir else "default")
    res.effective["executables"] = setting(
        exe_pats, "override" if exe_pats else "default")
    for key in ("prepare_cmd", "configure_cmd", "build_cmd"):
        value = settings.get(key) or ""
        res.effective[key] = setting(
            value or "—", "override" if value else "default")
    return roots, exc, build_dir, exe_pats


def parse(ctx) -> Result:
    res = Result(method="static")
    base = ctx.base
    roots, exc, build_dir, exe_pats = _gtest_effective_settings(ctx, res)
    # Executable candidates present in the checkout become file-level
    # selectable items.
    found_exe = _scan_executables(base, build_dir, exe_pats, res)
    if build_dir and not found_exe:
        res.warnings.append(
            f"no executables matching {exe_pats or '*'} found under "
            f"{build_dir!r} — binary discovery requires native "
            "collection after a worker-side build")
        res.needs_native = True
    # TEST() names in sources are candidates; the real selector is
    # exe + --gtest_filter, which needs the built binary.
    _scan_sources(base, roots, exc, build_dir, found_exe, exe_pats, res)
    if not res.items:
        res.warnings.append(
            "no test sources or executables discovered")
    return res
