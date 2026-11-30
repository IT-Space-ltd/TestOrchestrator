# SSO dependency gates — evidence for owner decisions

2026-11-30. Documentation only — no dependency added, nothing implemented.

## Gate 1 — OIDC: authlib changelog check (required before pinning)

Fact pattern for November 2026 (upstream changelog):
1.9.1 (11-01), 1.9.2 (11-01), 1.9.3 (11-03), 1.9.4 (11-04), 1.9.5 (11-05),
1.9.6 (11-14), 1.9.7 (11-15), 1.9.8 (11-16), 1.9.9 (11-17), 1.9.10 (11-20)
— **ten releases in twenty days, every one tagged "Security"**. Example:
1.9.10 rejects a `jwks` containing a private key at the client
registration endpoint (CPU-exhaustion DoS class). Snyk shows zero known
unfixed vulnerabilities in 1.9.10.

Assessment: the churn is client-registration/server-side surface much
more than the resource-owner client flow we would use — but ten security
releases in one month means the library is under active attack-scrutiny.
That is simultaneously good (responsive maintainer, fixes land in days)
and bad (large attack surface, regressions possible — 1.9.1 itself was
tagged "Breaking changes, Security").
**Recommendation: pin authlib 1.9.10 exactly** (hash-verified like the
export deps), track security releases as a recurring maintenance task,
and keep the integration surface narrow (code flow + JWKS validation
only — no dynamic client registration, which is where much of the
churn concentrates). License BSD-3-Clause, 261 KB pure-Python wheel,
only hard dependency `cryptography` (already pinned). Gate: **passes
with the narrow-surface condition.**

## Gate 2 — LDAP: ldap3 legal facts for the license decision

**What LGPL-3.0 requires in a distributed installer:**
1. The application must allow the user to replace the LGPL library with
   a modified version ("relinking"). For Python this is usually read as:
   the library must remain a separable, replaceable component.
2. License text + copyright notices must ship (we already do this for
   all deps in THIRD-PARTY-NOTICES).
3. If the work is conveyed as a combined binary, installation
   information must not prevent replacement.

**The PyInstaller problem:** our Windows/Linux installers freeze Python
into a packaged app. Pure-Python LGPL libraries in a frozen app are a
gray area — byte-compiled modules sit inside the bundle or the payload
`site-packages`. The conservative-compliance reading: ship ldap3 as
loose, replaceable files in the payload `site-packages` directory
(never compiled into the single binary), document replacement in the
manual, and the obligation is met — the user can drop in a modified
ldap3. This mirrors how the kaleido optional-dependency chain was
handled (loose wheels, not baked in). It is a packaging-conformance
cost, not a blocker, but it is real work and needs a legal-signoff
judgment I cannot make for you.

**Maintenance status:** stable 2.9.1 is from **2021-07-18** — five years
old. The 2.10.x line is active but still release-candidates only
(2.10.2rc4, 2026-04-18); there has been no final release since 2021.
Positively: LDAP is a mature RFC-stable protocol, the library is
feature-complete for our use, zero known vulnerabilities. Negatively:
pinning a five-year-old stable or a release candidate are both awkward;
the maintainer cadence is slow-but-alive.

**Alternatives:** python-ldap — rejected already (no wheels, EOL-OpenLDAP
Windows builds, murky license). Writing an LDAP client in-house —
auth-critical code, strongly not recommended. OS-native CLI wrapping —
fragile, platform-divergent. Realistically: **ldap3-or-nothing**; the
license decision is the real gate.

## Gate 3 — SAML: xmlsec/lxml compatibility proof — FAILED on Linux

Experiment (fresh venv on `to-verify-linux`, 2026-11-30): binary wheels
`lxml==6.1.3` (our pin) + `xmlsec==1.3.18` + `python3-saml==1.16.0`,
correct sign/verify construction (RSA-SHA256, exclusive C14N, proper
URI reference — verified against xmlsec documentation patterns):

- **Sign succeeds; verification of that very signature fails with
  `xmlsec.VerificationError: Signature is invalid`** — consistently,
  across construction variants, same-key and cert-only verification.
- Control with `lxml==5.4.0`: fails differently — xmlsec detects the
  clash and refuses fast: `lxml & xmlsec libxml2 library version
  mismatch`. With lxml 6.1.3 the failure is **silent** — signatures
  simply never validate. In an auth path, silent verification failure
  is the worst possible failure mode (it either locks everyone out or,
  worse, masks a bypass in the opposite direction depending on
  implementation).
- Cause: xmlsec wheels bundle their own libxml2; lxml wheels bundle a
  different libxml2 (2.14.6 in 6.1.3). Two divergent libxml2 instances in
  one process corrupt each other's data structures — exactly what
  upstream's `--no-binary lxml` warning describes.

Windows proof: pending — needs the clean Windows guest (evidence track);
no reason to expect a different outcome, same bundling mechanics.

**Options (as requested):**
1. **A different SAML library.** Candidates are thin: `pysaml2` is the
   main alternative — it uses `xmlsec` too, same problem. signxml-based
   in-house: auth-critical, not recommended. Realistically there is no
   pure-Python SAML library with acceptable maintenance posture.
2. **Build lxml (and xmlsec) from source against the same system
   libxml2.** Works on Linux (build-time cost, needs libxml2-dev at
   install/build time — conflicts with our no-system-deps installer
   philosophy; Windows builds would need a toolchain in the build
   pipeline and a shared libxml2 — significant packaging surgery).
3. **Isolate SAML in a separate process** — a small sidecar service
   (own virtualenv/own copies of lxml+xmlsec built consistently)
   communicating over localhost IPC. The main app keeps pinned binary
   lxml; the sidecar can even use source-built libs without affecting
   the product installer core. Cost: architectural complexity — a second
   service per install, Windows service packaging, lifecycle management.

**python3-saml security assessment (independent of the above):** last
release 1.16.0 **2023-10-09 — over three years stale**. The ruby-saml
sibling project suffered the parser-differential authentication-bypass
series (CVE-2024-45409, CVE-2025-25291/25292 — "sign in as anyone");
GitHub issue #443 on python3-saml asking whether it is affected by the
same class has been **open and unanswered since January 2026**. The
maintainer is unresponsive on security questions. Even setting aside
whether the ruby CVEs apply (they are partly ruby-parser-specific),
an auth-critical dependency whose security questions go unanswered for
ten months does not meet the product's bar.

**My recommendation:** treat SAML as blocked on two independent problems
(packaging AND maintenance posture) and put the honest options in front
of the release scope: the separate-process isolation is the only option
that solves the packaging problem without contaminating the installer,
but it does not solve python3-saml's maintenance problem — a fork or
vendored-and-maintained copy would be needed, which is a real ongoing
cost. Alternatives to weigh: drop SAML from 2.8.0 with OIDC covering
Entra/Google and LDAP covering AD shops (most SAML deployments in our
target market can front through Entra ID OIDC), or accept the
maintenance cost of a vendored fork. This is your decision.
