"""Fuzz corpora for the ingestion endpoint — security review element
(attack corpora + fuzzing). Every input must produce a controlled
rejection or a controlled acceptance — never a 500, never a crash,
never resource exhaustion. Corpora classes: XML abuse, upload shape
abuse, multipart encoding abuse."""
import hashlib
import io
import json

import pytest

from testorchestrator.extensions import db as _db


@pytest.fixture()
def rig(tmp_path):
    from tests.conftest import make_app
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    with app.app_context():
        _db.create_all()
        from testorchestrator.execution import ApiToken, Project
        p = Project(name="fuzz")
        _db.session.add(p)
        raw = "to_fuzztoken"
        _db.session.add(ApiToken(
            name="fz", scope="ingest", allowed_projects="[]",
            token_hash=hashlib.sha256(raw.encode()).hexdigest()))
        _db.session.commit()
        pid = p.id
    return app.test_client(), raw, pid


def _post(c, tok, meta, xml_bytes, pid):
    data = {}
    if meta is not None:
        data["metadata"] = (io.BytesIO(
            meta if isinstance(meta, bytes) else json.dumps(meta).encode()),
            "metadata.json", "application/json")
    if xml_bytes is not None:
        data["results"] = (io.BytesIO(xml_bytes), "results.xml", "text/xml")
    return c.post(f"/api/ingest/results?project_id={pid}", data=data,
                  content_type="multipart/form-data",
                  headers={"Authorization": f"Bearer {tok}"})


META = {"system": "jenkins", "job": "j", "build_number": "1", "attempt": 1}

# --- XML corpus ---
XML_CORPUS = {
    "billion-laughs": b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "x"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;"><!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">]><testsuite name="&lol3;" tests="1"><testcase classname="a" name="b"/></testsuite>',
    "xxe-external": b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><testsuite name="&xxe;" tests="1"><testcase classname="a" name="b"/></testsuite>',
    "doctype-only": b'<?xml version="1.0"?><!DOCTYPE garbage><testsuite/>',
    "deep-nesting": (b"<testsuite tests='0'>" + b"<a>" * 5000 + b"</a>" * 5000 + b"</testsuite>"),
    "truncated": b'<?xml version="1.0"?><testsuite name="x" tests="1"><testcase classna',
    "not-xml": b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
    "empty": b"",
    "huge-attr": b'<testsuite name="' + b"A" * (2 << 20) + b'" tests="0"/>',
}


@pytest.mark.parametrize("label", sorted(XML_CORPUS))
def test_xml_corpus_never_500s(rig, label):
    c, tok, pid = rig
    r = _post(c, tok, META, XML_CORPUS[label], pid)
    assert r.status_code in (200, 400, 409), \
        f"{label}: unexpected {r.status_code} — corpora inputs must be controlled"


# --- upload shape corpus ---
def test_metadata_oversize_rejected(rig):
    c, tok, pid = rig
    big = b'{"system":"jenkins","job":"' + b"x" * (20 << 10) + b'","build_number":"1"}'
    r = _post(c, tok, big, b"<testsuite tests='0'/>", pid)
    assert r.status_code == 400


def test_metadata_not_json(rig):
    c, tok, pid = rig
    r = _post(c, tok, b"not json at all", b"<testsuite tests='0'/>", pid)
    assert r.status_code == 400


def test_missing_results_part(rig):
    c, tok, pid = rig
    r = _post(c, tok, META, None, pid)
    assert r.status_code == 400


def test_missing_metadata_part(rig):
    c, tok, pid = rig
    r = _post(c, tok, None, b"<testsuite tests='0'/>", pid)
    assert r.status_code == 400


def test_envelope_type_abuse(rig):
    c, tok, pid = rig
    for bad in (dict(META, attempt="not-a-number"),
                dict(META, attempt=-5),
                dict(META, job="\x00embedded-nul"),
                dict(META, system="jenkins\x00extra")):
        r = _post(c, tok, bad, b"<testsuite tests='0'/>", pid)
        assert r.status_code == 400, f"{bad}: should be rejected"


def test_unauthenticated_fuzz_never_500s(rig):
    c, tok, pid = rig
    for bad_tok in ("", "to_", "x" * 500, "to_\x00\x00"):
        r = c.post(f"/api/ingest/results?project_id={pid}",
                   data={"metadata": (io.BytesIO(b"{}"), "m.json", "application/json")},
                   content_type="multipart/form-data",
                   headers={"Authorization": f"Bearer {bad_tok}"})
        assert r.status_code in (401, 403, 400), bad_tok


def test_rate_limit_engages(rig):
    c, tok, pid = rig
    codes = set()
    junit = b'<testsuite name="s" tests="1"><testcase classname="a" name="b"/></testsuite>'
    for i in range(35):
        m = dict(META, build_number=str(1000 + i))
        codes.add(_post(c, tok, m, junit, pid).status_code)
    assert 429 in codes, "rate limit must engage under a burst"
