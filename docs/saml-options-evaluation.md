# SAML options evaluation — owner decision input

2026-11-30. Evaluated per owner instruction after the xmlsec/lxml gate
failure (`docs/sso-dependency-gates.md`). python3-saml remains rejected
while the unanswered security question stands.

## Option P — pure-Python signature path: in-house SAML protocol on signxml

**signxml** (XML-DSig library only — SAML protocol would be ours):
- Version 5.3.1, released 2026-11-21. License **Apache-2.0**.
- Dependencies: `lxml` (our pin satisfies `<7,>=5.2.1`), `cryptography`
  (already pinned), `certifi` — **zero new native code, zero xmlsec**.
- Maintenance: healthy — active cadence all through 2026, ~30 maintainers,
  security advisories handled transparently (two medium HMAC CVEs fixed
  in 4.0.4 with published advisories and regression tests).
- Security posture relevant to us: the documentation explicitly teaches
  the "see what is signed" rule — the exact signature-wrapping defense;
  the verifier returns the *signed* data rather than letting the caller
  trust the surrounding document.
- Install impact: pure Python, identical on Windows and Linux.
- **The catch:** signxml is a signature primitive, not a SAML library.
  Bindings (HTTP-Redirect/POST), metadata parsing, assertion validation
  logic, conditions/audience/replay handling would be **in-house
  auth-critical protocol code** — the exact class of code the industry
  keeps getting wrong (parser differentials, wrapping). Estimated effort:
  the largest of the three options — weeks, not days, plus the mandatory
  negative-test suite. The compensating factor: the protocol surface we
  need is narrow (SP-initiated SSO, signed assertions, persistent NameID,
  no IdP-initiated), and every negative test in the owner-required suite
  maps to a known attack class with public reference exploits for tests.

## Option Q — pysaml2 with xmlsec1 as a separate process

Key fact verified from current packaging: **pysaml2 7.5.x no longer
depends on the Python `xmlsec` library at all.** Its dependencies are
pure Python (cryptography — migrating away from pyOpenSSL as of 7.5.5
for CVE-2026-26007, defusedxml, python-dateutil, requests, xmlschema).
Historically it shells out to the **`xmlsec1` command-line binary** for
XML signature operations — a separate process *by design*, which means
the in-process libxml2 clash that killed the python3-saml path **does
not apply at all**.

- Version 7.5.5, released 2026-09-17. License **Apache-2.0**.
- Maintenance: mixed — releases are current (7.5.5 two months ago) but
  commit activity is sparse (OpenSSF maintained-score 0/10; 101 open
  issues); security policy exists; CVE response demonstrably happens
  (the pyOpenSSL migration). Verdict: slow-but-alive, far healthier than
  python3-saml.
- Install impact — **the decisive question is the xmlsec1 binary**:
  - Linux: xmlsec1 is a standard distro package (or buildable); in a
    sidecar/venv-isolated install it never touches the product's lxml.
  - Windows: **no maintained xmlsec1 binary exists** — the historical
    win32 builds are stale. We would need to build/package xmlsec1 +
    libxml2 + openssl for Windows ourselves and ship it in the installer
    (size ~2–4 MB, LGPL-compatible licensing of xmlsec1 needs the same
    review ldap3 is getting — xmlsec1 is MIT-licensed, libxml2 MIT —
    actually permissive; OpenSSL Apache-2.0). Effort: a real packaging
    workstream, mostly Windows.
  - Whether 7.5.x can operate entirely without xmlsec1 for SP-initiated
    validate-only flows must be verified in a proof-of-concept — if yes,
    the Windows impact nearly vanishes. **This is the pivotal unknown.**
- Effort: medium — integration plus the xmlsec1 packaging question,
  no in-house protocol code. Architectural options: in-process if the
  binary isn't needed, or localhost sidecar if it is.

## Comparison

| | P — signxml in-house | Q — pysaml2 + xmlsec1 |
|---|---|---|
| license | Apache-2.0 | Apache-2.0 |
| maintenance | strong | slow-but-alive |
| native deps | none | xmlsec1 binary (role TBD by PoC) |
| Windows impact | zero | the crux — bundling xmlsec1 |
| auth-critical code written by us | **most of the protocol** | almost none |
| effort | largest | medium |
| negative-test suite | same requirement both | same requirement both |

**Recommendation: prove option Q first** — a one-day proof-of-concept
answering "can pysaml2 7.5.5 validate signed SP-initiated assertions
without invoking xmlsec1" determines whether Windows impact is near-zero
(in-process, pure Python) or a packaging workstream. Option P is the
fallback if Q's answer is bad — it costs more effort but has the cleanest
dependency story and no unmaintained-binary risk. Both must pass the
owner-required negative-test suite (signature wrapping, parser
differential, replay, wrong audience, expired assertion) before either
can be called supported — that suite is part of the implementation,
whichever is chosen.
