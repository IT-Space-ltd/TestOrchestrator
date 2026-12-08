"""Buildbot master request-collapse scope regression.

Force-scheduled product executions do not carry independent source
revisions, so Buildbot's default collapse rule treats queued requests on
one builder as interchangeable. Live acceptance showed a readiness probe
for one runtime superseding a probe for a different runtime. The master
predicate must scope collapse to the same logical execution/probe only.
"""
import os

from twisted.internet import defer


def _load_master_config(tmp_path):
    source = open("deploy/buildbot/master.cfg").read()
    ns = {"__file__": str(tmp_path / "master.cfg")}
    exec(compile(source, str(tmp_path / "master.cfg"), "exec"), ns)
    return ns


class _Data:
    def __init__(self, properties):
        self.properties = properties

    def get(self, path):
        if path[0] == "buildsets" and len(path) == 3:
            return defer.succeed(self.properties[int(path[1])])
        if path[0] == "buildsets":
            return defer.succeed({"sourcestamps": [{
                "codebase": "", "repository": "", "branch": None,
                "project": "", "patch": None, "ssid": 1,
                "revision": None}]})
        if path[0] == "sourcestamps":
            return defer.succeed([])
        raise AssertionError(f"unexpected data path {path}")


class _Buildsets:
    def __init__(self, props):
        self.props = props

    def getBuildsetProperties(self, bsid):
        return defer.succeed(self.props[bsid])


class _DB:
    def __init__(self, props):
        self.buildsets = _Buildsets(props)


class _Master:
    def __init__(self, props):
        self.data = _Data(props)
        self.db = _DB(props)


def _collapse_result(fn, master, new_bsid, old_bsid):
    new = {"buildsetid": new_bsid, "buildrequestid": 20 + new_bsid}
    old = {"buildsetid": old_bsid, "buildrequestid": 20 + old_bsid}
    if new["buildrequestid"] < old["buildrequestid"]:
        new, old = old, new
    got = []
    d = fn(master, None, new, old)
    d.addBoth(got.append)
    assert got, "collapse test deferred unexpectedly"
    if not isinstance(got[0], bool):
        raise AssertionError(got[0].getTraceback())
    return got[0]


def _props(execution_id="", probe_runtime=""):
    out = {"to_execution_id": (execution_id, "Force Build Form")}
    if probe_runtime:
        out["to_probe_runtime_id"] = (probe_runtime, "Force Build Form")
    return out


def test_distinct_runtime_probes_never_collapse(tmp_path):
    fn = _load_master_config(tmp_path)["_collapse_requests"]
    master = _Master({1: _props("rdy-11-a", "11"),
                      2: _props("rdy-12-b", "12")})
    assert _collapse_result(fn, master, 2, 1) is False


def test_same_runtime_probe_collapses_to_latest_request(tmp_path):
    fn = _load_master_config(tmp_path)["_collapse_requests"]
    master = _Master({1: _props("rdy-11-a", "11"),
                      2: _props("rdy-11-b", "11")})
    assert _collapse_result(fn, master, 2, 1) is True


def test_distinct_executions_never_collapse(tmp_path):
    fn = _load_master_config(tmp_path)["_collapse_requests"]
    master = _Master({1: _props("exec-a"), 2: _props("exec-b")})
    assert _collapse_result(fn, master, 2, 1) is False


def test_same_execution_id_may_collapse_duplicate_request(tmp_path):
    fn = _load_master_config(tmp_path)["_collapse_requests"]
    master = _Master({1: _props("exec-a"), 2: _props("exec-a")})
    assert _collapse_result(fn, master, 2, 1) is True


def test_probe_and_normal_execution_never_collapse(tmp_path):
    fn = _load_master_config(tmp_path)["_collapse_requests"]
    master = _Master({1: _props("exec-a"),
                      2: _props("rdy-11-a", "11")})
    assert _collapse_result(fn, master, 2, 1) is False
