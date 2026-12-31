"""Portable repository-relative logical path helpers.

Git paths are durable cross-platform identifiers, not host-native filesystem
strings. Producers serialize pathlib relative paths with ``as_posix()`` so a
Windows controller emits the same forward-slash identity as Linux. User input,
legacy database rows and native-collection JSON may still carry the historical
Windows backslash spelling; those boundaries use the canonical string form so
both representations resolve to one logical repository object.
"""


def repo_rel_posix(path, base) -> str:
    """Return ``path`` relative to ``base`` in portable POSIX separator form."""
    return path.relative_to(base).as_posix()


def canonical_repo_path(value) -> str:
    """Canonical logical form of a repository-relative path string.

    Backslash is accepted only as the legacy Windows separator spelling. A
    literal backslash inside a POSIX filename is outside the portable
    repository contract because Windows cannot represent that name. This
    helper is for product-controlled logical repository paths (case/suite
    references, configured roots and inventory paths), never for arbitrary
    host filesystem paths.
    """
    return str(value or "").replace("\\", "/")


def repo_path_spellings(value) -> list:
    """Canonical plus legacy Windows spellings for tolerant SQL lookups."""
    canonical = canonical_repo_path(value)
    legacy = canonical.replace("/", "\\")
    return [canonical] if legacy == canonical else [canonical, legacy]


def clean_repo_path(value, *, strip_slashes: bool = False) -> str:
    """Canonicalize user-supplied repository-relative text."""
    out = canonical_repo_path(value).strip()
    return out.strip("/") if strip_slashes else out
