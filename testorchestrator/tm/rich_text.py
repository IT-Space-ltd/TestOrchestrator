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


def _inline_linklike_at(text, i, recurse, object_type, object_id):
    if text.startswith("![", i):
        parsed = _parse_linklike(text, i + 1)
        if parsed:
            alt, target, end = parsed
            image = _attachment_image(alt, target, object_type, object_id)
            return image or _escape(alt), end
    if text.startswith("[", i):
        parsed = _parse_linklike(text, i)
        if parsed:
            label, target, end = parsed
            url = _safe_url(target)
            label_html = recurse(label)
            if url:
                return (f'<a href="{_escape(url)}" rel="noopener noreferrer '
                        f'nofollow">{label_html}</a>'), end
            # Unsafe or unrecognised link schemes degrade to their visible
            # label rather than disappearing or becoming active.
            return label_html, end
    return None


def _inline_pair_at(text, i, marker, tag, recurse):
    if not text.startswith(marker, i):
        return None
    end = text.find(marker, i + len(marker))
    if end <= i + len(marker):
        return None
    return f"<{tag}>{recurse(text[i + len(marker):end])}</{tag}>", \
        end + len(marker)


def _inline_formatting_at(text, i, recurse):
    for marker, tag in (("**", "strong"), ("~~", "del")):
        parsed = _inline_pair_at(text, i, marker, tag, recurse)
        if parsed:
            return parsed
    if text.startswith("`", i):
        end = text.find("`", i + 1)
        if end > i + 1:
            return f"<code>{_escape(text[i + 1:end])}</code>", end + 1
    if text.startswith("*", i) and not text.startswith("**", i):
        return _inline_pair_at(text, i, "*", "em", recurse)
    if text.startswith("_", i):
        return _inline_pair_at(text, i, "_", "em", recurse)
    return None


def _inline_token_at(text, i, recurse, object_type, object_id):
    return (_inline_linklike_at(text, i, recurse, object_type, object_id)
            or _inline_formatting_at(text, i, recurse))


def _escaped_character_at(text: str, index: int, escapable: str):
    if text.startswith("\\", index) and index + 1 < len(text) \
            and text[index + 1] in escapable:
        return text[index + 1], index + 2
    return None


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
    specials = "\\`*_~[!"
    escapable = "\\`*{}_[]<>()#+-.!|~"

    def recurse(value: str) -> str:
        return _render_inline(value, object_type, object_id, depth + 1)

    while i < len(text):
        escaped = _escaped_character_at(text, i, escapable)
        if escaped:
            out.append(_escape(escaped[0]))
            i = escaped[1]
            continue
        parsed = _inline_token_at(text, i, recurse, object_type, object_id)
        if parsed:
            rendered, end = parsed
            out.append(rendered)
            i = end
            continue

        # Consume a run of ordinary text in one operation.
        nxt = len(text)
        for token in specials:
            pos = text.find(token, i + 1)
            if pos >= 0:
                nxt = min(nxt, pos)
        # CommonMark-style entity references are decoded exactly once in
        # ordinary inline text and then escaped again for output. This keeps
        # the result inert while preserving the characters produced by the
        # Tiptap Markdown serializer (for example ``&amp;`` and ``&lt;``).
        out.append(_escape(html.unescape(text[i:nxt])))
        i = nxt
    return "".join(out)


def _heading_parts(line: str):
    level = 0
    while level < len(line) and line[level] == "#":
        level += 1
    if not 1 <= level <= 6 or level >= len(line) or not line[level].isspace():
        return None
    raw = line[level:].strip()
    if not raw:
        return None
    content = raw.rstrip("#").rstrip() or raw
    return level, content


def _unordered_item_text(line: str):
    pos = 0
    while pos < len(line) and line[pos].isspace():
        pos += 1
    if pos >= len(line) or line[pos] not in "-+*":
        return None
    pos += 1
    if pos >= len(line) or not line[pos].isspace():
        return None
    content = line[pos:].lstrip()
    return content or None


def _ordered_item_text(line: str):
    pos = 0
    while pos < len(line) and line[pos].isspace():
        pos += 1
    start = pos
    while pos < len(line) and line[pos].isdigit() and pos - start < 9:
        pos += 1
    if pos == start or pos >= len(line) or line[pos] not in ".)":
        return None
    if line[pos].isdigit():
        return None
    pos += 1
    if pos >= len(line) or not line[pos].isspace():
        return None
    content = line[pos:].lstrip()
    return content or None
_HR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_TABLE_DELIMITER_RE = re.compile(r"^:?-+:?$")


def _table_row_value(line: str) -> str:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|") and not value.endswith("\\|"):
        value = value[:-1]
    return value


def _escaped_table_pair(value: str, pos: int, unescape: bool):
    if value[pos] != "\\" or pos + 1 >= len(value):
        return None
    nxt = value[pos + 1]
    if nxt not in "|\\":
        return None
    if unescape:
        return nxt, pos + 2
    return "\\" + nxt, pos + 2


def _split_table_row(line: str, unescape: bool = True) -> list[str]:
    """Split one pipe-table row while preserving escaped pipe characters."""
    value = _table_row_value(line)
    cells: list[str] = []
    current: list[str] = []
    pos = 0
    while pos < len(value):
        escaped_pair = _escaped_table_pair(value, pos, unescape)
        if escaped_pair:
            chars, pos = escaped_pair
            current.extend(chars)
            continue
        ch = value[pos]
        if ch == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        pos += 1
    cells.append("".join(current).strip())
    return cells


def _table_delimiter_cells(line: str):
    if "|" not in line:
        return None
    cells = _split_table_row(line, unescape=False)
    if not cells or not all(_TABLE_DELIMITER_RE.fullmatch(cell or "")
                            for cell in cells):
        return None
    return cells


def _is_table_start(lines, i: int) -> bool:
    if i + 1 >= len(lines) or "|" not in lines[i]:
        return False
    delimiter = _table_delimiter_cells(lines[i + 1])
    if delimiter is None:
        return False
    return bool(_split_table_row(lines[i]))


def _consume_table_block(lines, i, inline):
    header = _split_table_row(lines[i])
    column_count = len(header)
    i += 2  # header plus delimiter row
    body_rows = []
    while i < len(lines) and lines[i].strip() and "|" in lines[i]:
        row = _split_table_row(lines[i])
        if len(row) < column_count:
            row.extend([""] * (column_count - len(row)))
        body_rows.append(row[:column_count])
        i += 1
    head_html = "".join(f"<th>{inline(cell)}</th>" for cell in header)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>"
        for row in body_rows)
    tbody = f"<tbody>{body_html}</tbody>" if body_rows else ""
    return ('<table class="rich-text-table"><thead><tr>' + head_html +
            "</tr></thead>" + tbody + "</table>"), i


def _is_block_start(line: str) -> bool:
    stripped = line.strip()
    return bool(
        not stripped or stripped.startswith("```") or
        _heading_parts(line) or _unordered_item_text(line) or
        _ordered_item_text(line) or stripped.startswith(">") or
        _HR_RE.match(line)
    )


def _consume_fenced_code(lines, i):
    i += 1
    code_lines = []
    while i < len(lines) and not lines[i].strip().startswith("```"):
        code_lines.append(lines[i])
        i += 1
    if i < len(lines):
        i += 1  # closing fence
    return ("<pre><code>" + _escape("\n".join(code_lines)) +
            "</code></pre>"), i


def _consume_list_block(lines, i, inline):
    ordered = bool(_ordered_item_text(lines[i]))
    tag = "ol" if ordered else "ul"
    item_text = _ordered_item_text if ordered else _unordered_item_text
    items = []
    while i < len(lines):
        content = item_text(lines[i])
        if content is None:
            break
        items.append(f"<li>{inline(content)}</li>")
        i += 1
    return f"<{tag}>" + "".join(items) + f"</{tag}>", i


def _consume_quote_block(lines, i, object_type, object_id):
    quote_lines = []
    while i < len(lines) and lines[i].strip().startswith(">"):
        quote_lines.append(lines[i].strip()[1:].lstrip())
        i += 1
    inner = render_markdown("\n".join(quote_lines), object_type, object_id)
    return f"<blockquote>{inner}</blockquote>", i


def _consume_paragraph_block(lines, i, inline):
    paragraph = []
    while i < len(lines) and not _is_block_start(lines[i]) \
            and not _is_table_start(lines, i):
        paragraph.append(lines[i])
        i += 1
    if not paragraph:
        # Defensive progress guard for a block-start pattern intentionally
        # not handled above; treating it as a paragraph is still safe.
        paragraph = [lines[i]]
        i += 1
    return "<p>" + "<br>\n".join(inline(p) for p in paragraph) + "</p>", i


def _markdown_block_at(lines, i, inline, object_type, object_id):
    line = lines[i]
    stripped = line.strip()
    if stripped.startswith("```"):
        return _consume_fenced_code(lines, i)
    heading = _heading_parts(line)
    if heading:
        level, content = heading
        return f"<h{level}>{inline(content)}</h{level}>", i + 1
    if _HR_RE.match(line):
        return "<hr>", i + 1
    if _unordered_item_text(line) or _ordered_item_text(line):
        return _consume_list_block(lines, i, inline)
    if stripped.startswith(">"):
        return _consume_quote_block(lines, i, object_type, object_id)
    if _is_table_start(lines, i):
        return _consume_table_block(lines, i, inline)
    return _consume_paragraph_block(lines, i, inline)


def render_markdown(text: str | None, object_type: str | None = None,
                    object_id: str | None = None) -> Markup:
    """Render Markdown source as a safe HTML fragment.

    Supported block formatting: headings, paragraphs, unordered and ordered
    lists, block quotes, fenced code blocks, pipe tables and horizontal rules.
    Supported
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
        block, i = _markdown_block_at(
            lines, i, inline, object_type, object_id)
        blocks.append(block)

    return Markup("".join(blocks))


def render_markdown_inline(text: str | None,
                           object_type: str | None = None,
                           object_id: str | None = None) -> Markup:
    """Safe inline-only rendering for compact table cells and list excerpts."""
    return Markup(_render_inline(sanitize_markdown_source(text),
                                 object_type, object_id))
