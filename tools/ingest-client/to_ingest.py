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


ENVELOPE_BUILDERS = {"jenkins": envelope_jenkins}


def build_envelope(system, env):
    builder = ENVELOPE_BUILDERS.get(system)
    if builder is None:
        raise SystemExit(f"error: no envelope builder for {system} yet")
    env_out = builder(env)
    if not env_out["job"] or not env_out["build_number"]:
        raise SystemExit(
            f"error: {system} environment incomplete — job/build_number "
            f"empty; is this running inside a real pipeline step?")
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


def main(argv):
    env = dict(os.environ)
    if "--detect" in argv:
        system = env.get("TO_CI_SYSTEM") or detect_ci(env)
        if system is None:
            raise SystemExit(
                "error: no CI detected — run inside a pipeline step or set "
                "TO_CI_SYSTEM explicitly")
        print(json.dumps(build_envelope(system, env)))
        return 0
    # upload mode: to-ingest --server X --token-file F --project ID files...
    FLAGS = {"dry-run", "status-only"}
    opts = {}
    files = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            key = a[2:]
            if key in FLAGS:
                opts[key] = True
                i += 1
            else:
                opts[key] = argv[i + 1]
                i += 2
        else:
            files.append(a)
            i += 1
    system = env.get("TO_CI_SYSTEM") or detect_ci(env)
    if system is None:
        raise SystemExit("error: no CI detected")
    envelope = build_envelope(system, env)
    for req in ("server", "token-file", "project"):
        if req not in opts:
            raise SystemExit(f"error: --{req} is required")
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
