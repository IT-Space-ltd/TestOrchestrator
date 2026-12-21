"""Shared matcher for internal specification requirement identifiers."""

import re

# Internal requirement identifiers are useful in specifications and
# implementation comments, but they are meaningless as product copy. Keep
# the family explicit so legitimate user-facing examples such as SHA-256,
# TC-0001 or PROJ-123 are not rejected.
SPEC_REQUIREMENT_PREFIXES = (
    "ACC", "API", "ARC", "ASG", "ATT", "BLD", "BSL", "CF", "CMP",
    "CPY", "CTR", "DOC", "ERS", "EXE", "HOME", "IMP", "INF", "INV",
    "ISS", "ITG", "KW", "KWV", "LNK", "MIL", "MOD", "MON", "OBS",
    "OPT", "PLAN", "PLAT", "PLG", "PRI", "PRJ", "REL", "REP", "REQ",
    "RES", "REV", "RTE", "SEC", "SET", "SPEC", "SRC", "STA", "STO",
    "SYN", "TIM", "TPL", "UI", "UIX", "UX", "VER", "WFL", "WS", "XCH",
)
SPEC_REQUIREMENT_ID_RE = re.compile(
    r"\b(?:" + "|".join(SPEC_REQUIREMENT_PREFIXES) + r")-\d+\b")
