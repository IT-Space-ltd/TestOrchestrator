#!/usr/bin/env python3
"""to-ingest — zero-dependency CI ingestion client (Python 3.8+ stdlib).

One line in any pipeline:
  python to-ingest.pyz --server https://to.example --token-file $TOF [results...]

Auto-detects the CI from environment variables in strict precedence
order; ambiguity (two CI signatures present) is a loud error, never a
guess. Fails nonzero+stderr when detection yields nothing, when no
results exist, or when the server rejects.
"""
import json
import os
import sys

# strict precedence: first match wins — order is the design's precedence
DETECTORS = [
    ("jenkins", lambda e: "JENKINS_URL" in e or "JENKINS_HOME" in e),
    ("azure-devops", lambda e: "TF_BUILD" in e),
    ("github-actions", lambda e: e.get("GITHUB_ACTIONS") == "true"),
    ("gitlab-ci", lambda e: e.get("GITLAB_CI") == "true"),
    ("circleci", lambda e: e.get("CIRCLECI") == "true"),
    ("teamcity", lambda e: "TEAMCITY_VERSION" in e),
    ("bitbucket-pipelines", lambda e: "BITBUCKET_BUILD_NUMBER" in e),
    ("harness", lambda e: "HARNESS_BUILD_ID" in e or "HARNESS_PIPELINE_ID" in e),
]


def detect_ci(env):
    """Return the canonical system key, or None. Loud on ambiguity."""
    hits = [name for name, probe in DETECTORS if probe(env)]
    if len(hits) > 1:
        raise SystemExit(
            f"error: ambiguous CI environment — signatures for "
            f"{', '.join(hits)} all present; set TO_CI_SYSTEM explicitly")
    return hits[0] if hits else None


def envelope_jenkins(e):
    job = e.get("JOB_NAME", "")
    axes = {k[7:]: v for k, v in e.items() if k.startswith("MATRIX_")}
    return {
        "system": "jenkins",
        "job": job,
        "build_number": e.get("BUILD_NUMBER", ""),
        "attempt": 1,  # jenkins rebuilds are new build numbers
        "url": e.get("BUILD_URL", ""),
        "vcs_revision": e.get("GIT_COMMIT", ""),
        "extra": {"node": e.get("NODE_NAME", ""), "matrix": axes},
    }


def envelope_azure(e):
    job = e.get("SYSTEM_DEFINITIONNAME", "")
    if e.get("SYSTEM_JOBDISPLAYNAME"):
        job = job + "/" + e["SYSTEM_JOBDISPLAYNAME"] if job else e["SYSTEM_JOBDISPLAYNAME"]
    url = ""
    if e.get("SYSTEM_COLLECTIONURI") and e.get("SYSTEM_TEAMPROJECT") and e.get("BUILD_BUILDID"):
        url = (e["SYSTEM_COLLECTIONURI"] + e["SYSTEM_TEAMPROJECT"] +
               "/_build/results?buildId=" + e["BUILD_BUILDID"])
    return {
        "system": "azure-devops", "job": job,
        "build_number": e.get("BUILD_BUILDNUMBER") or e.get("BUILD_BUILDID", ""),
        "attempt": int(e.get("SYSTEM_JOBATTEMPT", "1") or "1"),
        "url": url, "vcs_revision": e.get("BUILD_SOURCEVERSION", ""),
        "extra": {"stage": e.get("SYSTEM_STAGEDISPLAYNAME", ""),
                  "agent_status": e.get("AGENT_JOBSTATUS", "")},
    }


def envelope_github(e):
    wf, job = e.get("GITHUB_WORKFLOW", ""), e.get("GITHUB_JOB", "")
    url = ""
    if e.get("GITHUB_SERVER_URL") and e.get("GITHUB_REPOSITORY") and e.get("GITHUB_RUN_ID"):
        url = (e["GITHUB_SERVER_URL"] + "/" + e["GITHUB_REPOSITORY"] +
               "/actions/runs/" + e["GITHUB_RUN_ID"])
    return {
        "system": "github-actions",
        "job": (wf + "/" + job) if wf else job,
        "build_number": e.get("GITHUB_RUN_NUMBER", ""),
        "attempt": int(e.get("GITHUB_RUN_ATTEMPT", "1") or "1"),
        "url": url, "vcs_revision": e.get("GITHUB_SHA", ""),
        "extra": {"run_id": e.get("GITHUB_RUN_ID", ""),
                  "note": "matrix values must be passed into env by the workflow"},
    }


def envelope_gitlab(e):
    try:
        attempt = int(e.get("CI_JOB_RETRY_COUNT", "0")) + 1
    except ValueError:
        attempt = 1  # pre-19.3 servers lack the variable
    return {
        "system": "gitlab-ci", "job": e.get("CI_JOB_NAME", ""),
        "build_number": e.get("CI_PIPELINE_IID") or e.get("CI_PIPELINE_ID", ""),
        "attempt": attempt,
        "url": e.get("CI_JOB_URL") or e.get("CI_PIPELINE_URL", ""),
        "vcs_revision": e.get("CI_COMMIT_SHA", ""),
        "extra": {"stage": e.get("CI_JOB_STAGE", ""), "job_id": e.get("CI_JOB_ID", ""),
                  "pipeline_id": e.get("CI_PIPELINE_ID", "")},
    }


def envelope_circleci(e):
    return {
        "system": "circleci", "job": e.get("CIRCLE_JOB", ""),
        "build_number": e.get("CIRCLE_BUILD_NUM", ""),
        "attempt": 1,  # reruns are new workflow ids — new executions, not attempts
        "url": e.get("CIRCLE_BUILD_URL", ""),
        "vcs_revision": e.get("CIRCLE_SHA1", ""),
        "extra": {"branch": e.get("CIRCLE_BRANCH", ""),
                  "workflow_job_id": e.get("CIRCLE_WORKFLOW_JOB_ID", ""),
                  "workflow_id": e.get("CIRCLE_WORKFLOW_ID", ""),
                  "workspace_id": e.get("CIRCLE_WORKFLOW_WORKSPACE_ID", "")},
    }


def envelope_teamcity(e):
    return {
        "system": "teamcity", "job": e.get("TEAMCITY_BUILDCONF_NAME", ""),
        "build_number": e.get("BUILD_NUMBER", ""),
        "attempt": 1,  # rebuilds are new build ids
        "url": e.get("BUILD_URL", ""),
        "vcs_revision": e.get("BUILD_VCS_NUMBER", ""),
        "extra": {"project": e.get("TEAMCITY_PROJECT_NAME", ""),
                  "build_id": e.get("TEAMCITY_BUILD_ID", ""),
                  "agent": e.get("AGENT_NAME", "")},
    }


def envelope_bitbucket(e):
    try:
        attempt = int(e.get("BITBUCKET_STEP_RUN_NUMBER", "1") or "1")
    except ValueError:
        attempt = 1
    return {
        "system": "bitbucket-pipelines",
        # step name is not env-exposed (BCLOUD-23102) — the snippet passes
        # STEP_NAME explicitly; fall back to the opaque uuid honestly
        "job": e.get("STEP_NAME") or e.get("BITBUCKET_STEP_UUID", ""),
        "build_number": e.get("BITBUCKET_BUILD_NUMBER", ""),
        "attempt": attempt,
        "url": "",  # composed server-side display only when available
        "vcs_revision": e.get("BITBUCKET_COMMIT", ""),
        "extra": {"pipeline_uuid": e.get("BITBUCKET_PIPELINE_UUID", ""),
                  "repo": e.get("BITBUCKET_REPO_FULL_NAME", "")},
    }


def envelope_harness(e):
    job = "/".join(x for x in (e.get("HARNESS_PIPELINE_ID", ""),
                               e.get("HARNESS_STAGE_ID", "")) if x)
    return {
        "system": "harness", "job": job,
        "build_number": e.get("HARNESS_BUILD_ID", ""),
        "attempt": 1,  # no exposed retry ordinal; reruns are new executions
        "url": e.get("HARNESS_BUILD_URL", ""),
        "vcs_revision": e.get("DRONE_COMMIT_SHA", ""),
        "extra": {"org": e.get("HARNESS_ORG_IDENTIFIER", ""),
                  "project": e.get("HARNESS_PROJECT_IDENTIFIER", ""),
                  "execution_id": e.get("HARNESS_EXECUTION_ID", "")},
    }


ENVELOPE_BUILDERS = {
    "jenkins": envelope_jenkins,
    "azure-devops": envelope_azure,
    "github-actions": envelope_github,
    "gitlab-ci": envelope_gitlab,
    "circleci": envelope_circleci,
    "teamcity": envelope_teamcity,
    "bitbucket-pipelines": envelope_bitbucket,
    "harness": envelope_harness,
}


def build_envelope(system, env, overrides=None):
    builder = ENVELOPE_BUILDERS.get(system)
    if builder is None:
        raise SystemExit(f"error: no envelope builder for {system} yet")
    env_out = builder(env)
    # manual overrides fill or replace fields — they are how a user runs
    # the client outside a real pipeline (dry-run testing) without having
    # to fabricate a dozen vendor variables.
    for key, value in (overrides or {}).items():
        if value not in (None, ""):
            env_out[key] = value
    if not env_out["job"] or not env_out["build_number"]:
        raise SystemExit(
            f"error: {system} environment incomplete — job/build_number "
            f"empty; pass --job/--build explicitly or run inside a real "
            f"pipeline step")
    return env_out


MAX_XML_BYTES = 64 << 20  # client mirror of the server cap


def _multipart(fields, files):
    """Encode multipart/form-data with stdlib only."""
    import uuid
    boundary = uuid.uuid4().hex
    parts = []
    for name, (data, filename, ctype) in list(fields.items()) + list(files.items()):
        head = (f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n")
        parts.append(head.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), boundary


def upload(server, token, project_id, envelope, xml_bytes, status_only=False,
           dry_run=False):
    """POST to the ingestion endpoint. Loud nonzero exit on any rejection."""
    import urllib.request
    import urllib.error
    if dry_run:
        print(f"dry-run: would push {len(xml_bytes)} bytes for "
              f"{envelope['system']}/{envelope['job']}#{envelope['build_number']}")
        return 0
    base = server.rstrip("/")
    if status_only:
        body = json.dumps(dict(envelope, status=envelope.pop("status"))).encode()
        req = urllib.request.Request(
            f"{base}/api/ingest/status?project_id={project_id}", data=body,
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"})
    else:
        payload, boundary = _multipart(
            {"metadata": (json.dumps(envelope).encode(), "metadata.json",
                          "application/json")},
            {"results": (xml_bytes, "results.xml", "text/xml")})
        req = urllib.request.Request(
            f"{base}/api/ingest/results?project_id={project_id}", data=payload,
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            print(resp.read().decode())
            return 0
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        print(f"error: server rejected with {exc.code}: {detail}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: upload failed: {exc}", file=sys.stderr)
        return 1


USAGE = """to-ingest — push test results to a TestOrchestrator ingestion endpoint.

usage:
  to-ingest --detect
  to-ingest --server URL --token-file PATH --project ID [options] RESULTS.xml

options:
  --detect            print the detected CI envelope as JSON and exit
  --dry-run           print what would be pushed; no network traffic
  --status-only       push a failed-before-publication status, no results
  --system KEY        override CI detection (jenkins, azure-devops,
                      github-actions, gitlab-ci, circleci, teamcity,
                      bitbucket-pipelines, harness)
  --job NAME          override the detected job/pipeline name
  --build NUMBER      override the detected build number
  --attempt N         override the retry/attempt number (default 1)
  --job-url URL       override the detected build URL
  --help              show this text and exit

CI detection is automatic inside pipeline steps; the overrides exist for
local dry-run testing and unusual layouts. Detection never guesses: when
several systems' variables are present it fails loudly instead."""

def _parse_upload_args(argv):
    # upload mode: to-ingest --server X --token-file F --project ID files...
    flags = {"dry-run", "status-only"}
    opts = {}
    files = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if not a.startswith("--"):
            files.append(a)
            i += 1
            continue
        key = a[2:]
        if key in flags:
            opts[key] = True
            i += 1
            continue
        if i + 1 >= len(argv):
            raise SystemExit(f"error: --{key} requires a value")
        opts[key] = argv[i + 1]
        i += 2
    return opts, files


def _envelope_overrides(opts):
    overrides = {}
    if opts.get("job"):
        overrides["job"] = opts["job"]
    if opts.get("build"):
        overrides["build_number"] = opts["build"]
    if opts.get("attempt"):
        try:
            overrides["attempt"] = int(opts["attempt"])
        except ValueError:
            raise SystemExit("error: --attempt must be an integer")
    if opts.get("job-url"):
        overrides["url"] = opts["job-url"]
    return overrides


def _required_upload_options(opts):
    for req in ("server", "token-file", "project"):
        if req not in opts:
            raise SystemExit(f"error: --{req} is required")


def _detected_system(opts, env):
    system = opts.get("system") or env.get("TO_CI_SYSTEM") or detect_ci(env)
    if system is None:
        raise SystemExit(
            "error: no CI detected — run inside a pipeline step, set "
            "TO_CI_SYSTEM, or pass --system explicitly")
    return system


def _detect_mode(argv, env):
    if "--detect" not in argv:
        return None
    system = env.get("TO_CI_SYSTEM") or detect_ci(env)
    if system is None:
        raise SystemExit(
            "error: no CI detected — run inside a pipeline step or set "
            "TO_CI_SYSTEM explicitly")
    print(json.dumps(build_envelope(system, env)))
    return 0


def main(argv):
    env = dict(os.environ)
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0
    detected = _detect_mode(argv, env)
    if detected is not None:
        return detected
    opts, files = _parse_upload_args(argv)
    system = _detected_system(opts, env)
    envelope = build_envelope(system, env, _envelope_overrides(opts))
    _required_upload_options(opts)
    token = open(opts["token-file"]).read().strip()
    if opts.get("status-only"):
        envelope["status"] = "failed-before-publication"
        return upload(opts["server"], token, opts["project"], envelope, b"",
                      status_only=True, dry_run=bool(opts.get("dry-run")))
    if not files:
        raise SystemExit("error: no result files given")
    data = open(files[0], "rb").read()
    if len(data) > MAX_XML_BYTES:
        raise SystemExit("error: results file exceeds the size cap")
    return upload(opts["server"], token, opts["project"], envelope, data,
                  dry_run=bool(opts.get("dry-run")))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
