"""Exactly one alembic head must exist across the migrations tree —
merge artifacts (parallel branches of development) silently produce
multi-head states that break upgrades on real installs. Structural
test: scans revision files directly, no alembic env needed."""
import re
from pathlib import Path

MIGRATIONS = Path(__file__).parent.parent / "migrations" / "versions"


def _revisions():
    revs, downs = {}, set()
    for f in MIGRATIONS.glob("*.py"):
        text = f.read_text()
        rev = re.search(r'^revision\s*=\s*["\']([^"\']+)', text, re.M)
        down = re.search(r'^down_revision\s*=\s*(.+)$', text, re.M)
        if rev is None:
            continue
        rid = rev.group(1)
        revs[rid] = f.name
        if down:
            spec = down.group(1).strip()
            if spec.startswith("("):
                for part in re.findall(r'["\']([^"\']+)["\']', spec):
                    downs.add(part)
            elif spec not in ("None",):
                m = re.search(r'["\']([^"\']+)["\']', spec)
                if m:
                    downs.add(m.group(1))
    return revs, downs


def test_exactly_one_alembic_head():
    revs, downs = _revisions()
    heads = sorted(set(revs) - downs)
    assert len(heads) == 1, \
        f"expected exactly one alembic head, found {len(heads)}: " + \
        ", ".join(f"{h} ({revs[h]})" for h in heads)
