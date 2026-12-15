"""Safe Markdown rendering for Test Management rich text (delta D15).

The product stores portable Markdown source, never trusted HTML. Rendering is
centralised here so the UI, live preview, printable output and generated HTML
documents all use the same limited subset and the same sanitisation decision:
raw HTML is inert text, links are protocol-filtered, and inline images are
possible only through permission-checked attachments of the same object.
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlparse

from flask import url_for
from markupsafe import Markup

MAX_INLINE_DEPTH = 8
MAX_URL_LENGTH = 2048


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def sanitize_markdown_source(text: str | None) -> str:
    """Canonicalise user-supplied Markdown before it is stored.

    Rich text is stored as portable Markdown source, not HTML. Server-side
    storage sanitisation therefore removes control characters that have no
    legitimate place in text while preserving printable Markdown exactly;
    rendering then treats any raw HTML syntax as inert text rather than
    markup. Keeping both decisions explicit avoids trusting browser input at
    either boundary.
    """
    if text is None:
        return ""
    value = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        ch for ch in value
        if ch in ("\n", "\t") or (ord(ch) >= 32 and ord(ch) != 127)
    )


def _safe_url(url: str) -> str:
    """Return a renderable URL, or empty for active/unknown schemes."""
    url = html.unescape((url or "")).strip()
    if not url or len(url) > MAX_URL_LENGTH:
        return ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return ""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme in {"http", "https", "mailto"}:
        return url
    # Same-application links and anchors are useful in portable text. Protocol
    # relative URLs are deliberately not treated as relative: they can leave
    # the installation and inherit the current scheme.
    if not scheme and (url.startswith("#") or
                       (url.startswith("/") and not url.startswith("//"))):
        return url
    return ""


def _parse_linklike(text: str, start: int):
    """Parse ``[label](target)`` starting at ``start`` (the opening bracket).

    Targets may themselves contain balanced parentheses (common in generated
    documentation URLs, and also in attempted script payloads). Tracking the
    balance keeps the whole target inside the policy decision instead of
    accidentally treating a trailing parenthesis as ordinary text.
    """
    close = text.find("](", start + 1)
    if close < 0:
        return None
    depth = 1
    pos = close + 2
    while pos < len(text):
        ch = text[pos]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:close], text[close + 2:pos].strip(), pos + 1
        pos += 1
    return None


def _attachment_image(alt: str, target: str, object_type: str | None,
                      object_id: str | None) -> str:
    """Render an inline image only when it names a stored image attachment of
    the exact object whose text is being rendered (RTE-02). External image
    URLs are intentionally not rendered at all."""
    if not target.lower().startswith("attachment:"):
        return ""
    if not object_type or not object_id:
        return ""
    attachment_id = target.split(":", 1)[1].strip()
    if not attachment_id:
        return ""
    try:
        from ..extensions import db
        from .attachment_models import TMAttachment
        attachment = db.session.get(TMAttachment, attachment_id)
        if (attachment is None or attachment.object_type != object_type
                or attachment.object_id != str(object_id)
                or not attachment.is_image or attachment.file_state != "stored"):
            return ""
        src = url_for("tm.attachment_thumbnail", project_id=attachment.project_id,
                      attachment_id=attachment.id)
    except Exception:
        # Rendering must never fail because an attachment reference is stale,
        # the database is unavailable during document rendering, or the call is
        # outside a request context. The safe fallback is no image.
        return ""
    return (f'<img class="rich-text-image" src="{_escape(src)}" '
            f'alt="{_escape(alt)}" loading="lazy">')


def _render_inline(text: str, object_type: str | None = None,
                   object_id: str | None = None, depth: int = 0) -> str:
    """Render the small inline subset after escaping every ordinary character.

    This is deliberately a parser over the Markdown source rather than a
    regex replacement over HTML. Raw HTML therefore has no privileged path
    into the output, regardless of nesting order.
    """
    if not text:
        return ""
    if depth > MAX_INLINE_DEPTH:
        return _escape(text)
    out: list[str] = []
    i = 0
    specials = "`*_~[!"

    def recurse(value: str) -> str:
        return _render_inline(value, object_type, object_id, depth + 1)

    while i < len(text):
        if text.startswith("![", i):
            parsed = _parse_linklike(text, i + 1)
            if parsed:
                alt, target, end = parsed
                image = _attachment_image(alt, target, object_type, object_id)
                out.append(image or _escape(alt))
                i = end
                continue
        if text.startswith("[", i):
            parsed = _parse_linklike(text, i)
            if parsed:
                label, target, end = parsed
                url = _safe_url(target)
                label_html = recurse(label)
                if url:
                    out.append(
                        f'<a href="{_escape(url)}" rel="noopener noreferrer '
                        f'nofollow">{label_html}</a>')
                else:
                    # Unsafe or unrecognised link schemes degrade to their
                    # visible label rather than disappearing or becoming active.
                    out.append(label_html)
                i = end
                continue
        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end > i + 2:
                out.append(f"<strong>{recurse(text[i + 2:end])}</strong>")
                i = end + 2
                continue
        if text.startswith("~~", i):
            end = text.find("~~", i + 2)
            if end > i + 2:
                out.append(f"<del>{recurse(text[i + 2:end])}</del>")
                i = end + 2
                continue
        if text.startswith("`", i):
            end = text.find("`", i + 1)
            if end > i + 1:
                out.append(f"<code>{_escape(text[i + 1:end])}</code>")
                i = end + 1
                continue
        if text.startswith("*", i) and not text.startswith("**", i):
            end = text.find("*", i + 1)
            if end > i + 1:
                out.append(f"<em>{recurse(text[i + 1:end])}</em>")
                i = end + 1
                continue
        if text.startswith("_", i):
            end = text.find("_", i + 1)
            if end > i + 1:
                out.append(f"<em>{recurse(text[i + 1:end])}</em>")
                i = end + 1
                continue

        # Consume a run of ordinary text in one operation.
        nxt = len(text)
        for token in specials:
            pos = text.find(token, i + 1)
            if pos >= 0:
                nxt = min(nxt, pos)
        out.append(_escape(text[i:nxt]))
        i = nxt
    return "".join(out)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-+*]\s+(.+)$")
_OL_RE = re.compile(r"^\s*\d{1,9}[.)]\s+(.+)$")
_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")


def _is_block_start(line: str) -> bool:
    stripped = line.strip()
    return bool(
        not stripped or stripped.startswith("```") or
        _HEADING_RE.match(line) or _UL_RE.match(line) or
        _OL_RE.match(line) or stripped.startswith(">") or
        _HR_RE.match(line)
    )


def render_markdown(text: str | None, object_type: str | None = None,
                    object_id: str | None = None) -> Markup:
    """Render Markdown source as a safe HTML fragment.

    Supported block formatting: headings, paragraphs, unordered and ordered
    lists, block quotes, fenced code blocks and horizontal rules. Supported
    inline formatting: emphasis, strong emphasis, strikethrough, inline code
    and links restricted to http/https/mailto, same-application absolute paths
    and anchors. Raw HTML is always escaped. ``attachment:<id>`` images render
    only when the attachment belongs to the supplied object context.
    """
    source = sanitize_markdown_source(text)
    if not source.strip():
        return Markup("")
    lines = source.split("\n")
    blocks: list[str] = []
    i = 0

    def inline(value: str) -> str:
        return _render_inline(value, object_type, object_id)

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        stripped = line.strip()
        if stripped.startswith("```"):
            i += 1
            code_lines = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1  # closing fence
            blocks.append("<pre><code>" + _escape("\n".join(code_lines)) +
                          "</code></pre>")
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            i += 1
            continue

        if _HR_RE.match(line):
            blocks.append("<hr>")
            i += 1
            continue

        if _UL_RE.match(line) or _OL_RE.match(line):
            ordered = bool(_OL_RE.match(line))
            tag = "ol" if ordered else "ul"
            item_re = _OL_RE if ordered else _UL_RE
            items = []
            while i < len(lines):
                match = item_re.match(lines[i])
                if not match:
                    break
                items.append(f"<li>{inline(match.group(1))}</li>")
                i += 1
            blocks.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue

        if stripped.startswith(">"):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip()[1:].lstrip())
                i += 1
            inner = render_markdown("\n".join(quote_lines), object_type,
                                    object_id)
            blocks.append(f"<blockquote>{inner}</blockquote>")
            continue

        paragraph = []
        while i < len(lines) and not _is_block_start(lines[i]):
            paragraph.append(lines[i])
            i += 1
        if not paragraph:
            # Defensive progress guard for a block-start pattern intentionally
            # not handled above; treating it as a paragraph is still safe.
            paragraph = [lines[i]]
            i += 1
        blocks.append("<p>" + "<br>\n".join(inline(p) for p in paragraph) +
                      "</p>")

    return Markup("".join(blocks))


def render_markdown_inline(text: str | None,
                           object_type: str | None = None,
                           object_id: str | None = None) -> Markup:
    """Safe inline-only rendering for compact table cells and list excerpts."""
    return Markup(_render_inline(sanitize_markdown_source(text),
                                 object_type, object_id))
