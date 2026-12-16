"""Built-in server-side rasterizer for the product's Plotly report figures.

The Reports UI continues to render the canonical Plotly figure JSON with the
vendored plotly.js bundle in the user's browser.  Export generation cannot
depend on that browser (scheduled jobs have none), Kaleido, or a server-side
Chrome installation.  This module therefore rasterizes the same figure JSON
with Pillow — already an approved export dependency — using the vendored
DejaVu fonts.

Supported report traces are the bar, scatter/line, heatmap, box and pie forms
produced by ``testorchestrator.charts`` for report pages and report-builder
sections. Unsupported figure types fail explicitly rather than silently
producing a chartless report.
"""

import base64
import io
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HEX_COLOR_FORMAT = '#%02x%02x%02x'

RENDER_WIDTH = 1200
RENDER_HEIGHT = 675
MAX_TRACES = 24
MAX_POINTS_PER_TRACE = 5000

_FONT_DIR = Path(__file__).resolve().parent.parent / "export_assets" / "fonts"
_FONT_CACHE = {}

_DEFAULT_COLORS = (
    "#1565c0", "#2e7d32", "#c62828", "#ef6c00", "#6a1b9a",
    "#00838f", "#5d4037", "#455a64", "#8d6e63", "#757575",
)
_NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "gray": "#808080",
    "grey": "#808080", "red": "#ff0000", "green": "#008000",
    "blue": "#0000ff", "orange": "#ffa500", "purple": "#800080",
}


def sanitize_figure_text(value):
    """Escape tag-like text retained for API compatibility.

    The built-in Pillow renderer draws text as pixels and never interprets
    HTML, so markup in data labels is inert.  The helper remains public for
    callers/tests that validate figure text before handing it to browser-side
    Plotly.
    """
    import html
    import re
    if not isinstance(value, str) or not re.search(
            r"</?[a-z]|javascript\s*:|data\s*:", value, re.IGNORECASE):
        return value
    value = re.sub(r"(?i)(javascript|data)\s*:", r"\1 :", value)
    return html.escape(value, quote=True)


def sanitize_figure(node):
    """Recursively sanitize strings in a parsed Plotly figure."""
    if isinstance(node, dict):
        return {key: sanitize_figure(item) for key, item in node.items()}
    if isinstance(node, list):
        return [sanitize_figure(item) for item in node]
    return sanitize_figure_text(node)


def _font(size, bold=False):
    key = (int(size), bool(bold))
    if key not in _FONT_CACHE:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        path = (_FONT_DIR / name).resolve()
        if not path.is_file():
            raise RuntimeError(f"packaged report font is missing: {path}")
        # Pillow may silently fall back through fontconfig when a path is
        # unreadable or malformed. That would make the export depend on
        # host-installed fonts, contrary to the frozen-artifact contract.
        # Validate the sfnt signature and the resolved path actually used.
        try:
            signature = path.read_bytes()[:4]
        except OSError as exc:
            raise RuntimeError(f"packaged report font is unreadable: {path}") from exc
        if signature not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
            raise RuntimeError(f"packaged report font is not a valid TrueType/OpenType file: {path}")
        font = ImageFont.truetype(str(path), key[0])
        used = Path(getattr(font, "path", "") or "").resolve()
        if used != path:
            raise RuntimeError(
                f"packaged report font fallback is not allowed: expected {path}, got {used}")
        _FONT_CACHE[key] = font
    return _FONT_CACHE[key]


def _text_width(draw, text, font):
    if not text:
        return 0
    box = draw.textbbox((0, 0), str(text), font=font)
    return box[2] - box[0]


def _fit(draw, text, width, font):
    text = " ".join(str(text or "").split())
    if _text_width(draw, text, font) <= width:
        return text
    ellipsis = "…"
    # Binary-search the fit.  Besides being faster for long labels, this keeps
    # a malformed oversized label from turning rendering into quadratic work.
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_width(draw, text[:mid] + ellipsis, font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + ellipsis) if lo else ""


def _split_overwide_token(draw, word, width, font):
    part = ""
    while word and _text_width(draw, part + word[0], font) <= width:
        part += word[0]
        word = word[1:]
    return part, word


def _wrap_word(draw, word, width, font, lines, current, remaining):
    """Place one normalized word, returning (new-current, exhausted)."""
    candidate = word if not current else current + " " + word
    if _text_width(draw, candidate, font) <= width:
        return candidate, False
    if current:
        lines.append(current)
        remaining.insert(0, word)
        return "", False
    # Split a single over-wide token at character boundaries.
    part, word = _split_overwide_token(draw, word, width, font)
    if not part:
        lines.append("")
        return "", True
    lines.append(part)
    if word:
        remaining.insert(0, word)
    return "", False


def _wrap_label(draw, text, width, font, max_lines=2):
    """Wrap a category label, ellipsizing only when the line budget is exhausted."""
    words = " ".join(str(text or "").split()).split()
    if not words:
        return []
    lines = []
    current = ""
    remaining = list(words)
    exhausted = False
    while remaining and len(lines) < max_lines and not exhausted:
        current, exhausted = _wrap_word(
            draw, remaining.pop(0), width, font, lines, current, remaining)
    if current and len(lines) < max_lines:
        lines.append(current)
    if remaining and lines:
        lines[-1] = _fit(draw, lines[-1] + " " + " ".join(remaining), width, font)
    return lines[:max_lines]


def _draw_right_aligned_wrapped_label(draw, text, right_x, center_y, width, font,
                                      fill="#4b5563", max_lines=2):
    lines = _wrap_label(draw, text, width, font, max_lines=max_lines)
    if not lines:
        return
    line_height = 15
    start_y = center_y - (len(lines) * line_height) / 2 + 1
    for index, line in enumerate(lines):
        draw.text((right_x - _text_width(draw, line, font), start_y + index * line_height),
                  line, fill=fill, font=font)


def _draw_centered_label(draw, text, center, y, font, fill="#4b5563"):
    width = _text_width(draw, text, font)
    x = max(6, min(RENDER_WIDTH - width - 6, center - width / 2))
    draw.text((x, y), text, fill=fill, font=font)


def _color(value, fallback):
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if not isinstance(value, str) or not value.strip():
        return fallback
    value = value.strip().lower()
    value = _NAMED_COLORS.get(value, value)
    if value.startswith("#") and len(value) in (4, 7):
        if len(value) == 4:
            value = "#" + "".join(ch * 2 for ch in value[1:])
        return value
    if value.startswith("rgb"):
        try:
            parts = value[value.index("(") + 1:value.index(")")].split(",")[:3]
            rgb = tuple(max(0, min(255, int(float(p.strip())))) for p in parts)
            if len(rgb) == 3:
                return HEX_COLOR_FORMAT % rgb
        except Exception:
            pass
    return fallback


def _trace_color(trace, index):
    marker = trace.get("marker") if isinstance(trace.get("marker"), dict) else {}
    line = trace.get("line") if isinstance(trace.get("line"), dict) else {}
    fallback = _DEFAULT_COLORS[index % len(_DEFAULT_COLORS)]
    return _color(line.get("color") or marker.get("color"), fallback)


def _trace_point_colors(trace, index, count):
    marker = trace.get("marker") if isinstance(trace.get("marker"), dict) else {}
    raw = marker.get("color")
    if raw is None:
        raw = marker.get("colors")
    base = _trace_color(trace, index)
    if isinstance(raw, (list, tuple)):
        colors = [_color(value, base) for value in raw[:count]]
        colors.extend([base] * max(0, count - len(colors)))
        return colors
    return [base] * count


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        try:
            number = float(str(value))
        except (TypeError, ValueError):
            return None
    return number if math.isfinite(number) else None


def _fmt(value):
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 100:
        return f"{value:.0f}"
    if abs(value) >= 10:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _axis_range(values, explicit=None, include_zero=False):
    vals = [v for v in values if v is not None]
    if explicit and len(explicit) >= 2:
        lo, hi = _number(explicit[0]), _number(explicit[1])
        if lo is not None and hi is not None and hi != lo:
            return min(lo, hi), max(lo, hi)
    if not vals:
        return 0.0, 1.0
    lo, hi = min(vals), max(vals)
    if include_zero:
        lo = min(lo, 0.0)
        hi = max(hi, 0.0)
    if lo == hi:
        pad = abs(lo) * 0.1 or 1.0
        lo -= pad
        hi += pad
    else:
        pad = (hi - lo) * 0.06
        lo -= pad
        hi += pad
    if include_zero:
        if min(vals) >= 0:
            lo = 0.0
        if max(vals) <= 0:
            hi = 0.0
    return lo, hi


def _ticks(lo, hi, count=6):
    """Readable approximately-evenly-spaced axis ticks.

    Plotly chooses human-friendly tick steps rather than labeling the padded
    axis endpoints.  Mirror that behavior with 1/2/2.5/5/10 steps so exported
    charts do not show awkward values such as 78.8 on a 0–105 percent axis.
    """
    if hi == lo:
        return [lo]
    raw_step = abs(hi - lo) / max(1, count - 1)
    magnitude = 10 ** math.floor(math.log10(raw_step)) if raw_step > 0 else 1
    norm = raw_step / magnitude if magnitude else 1
    for multiple in (1, 2, 2.5, 5, 10):
        if norm <= multiple:
            step = multiple * magnitude
            break
    else:
        step = 10 * magnitude
    start = math.ceil((lo - step * 1e-9) / step) * step
    end = math.floor((hi + step * 1e-9) / step) * step
    ticks = []
    value = start
    while value <= end + step * 1e-9 and len(ticks) < 20:
        if lo - step * 1e-7 <= value <= hi + step * 1e-7:
            ticks.append(0.0 if abs(value) < step * 1e-9 else value)
        value += step
    return ticks or [lo, hi]


def _layout_title(layout):
    title = layout.get("title")
    if isinstance(title, dict):
        return str(title.get("text") or "")
    return str(title or "")


def _axis_title(layout, axis):
    value = (layout.get(axis) or {}).get("title")
    if isinstance(value, dict):
        return str(value.get("text") or "")
    return str(value or "")


def _draw_rotated_ytitle(base, text, x, y, font):
    if not text:
        return
    font = font or _font(15, True)
    probe = Image.new("RGB", (10, 10))
    probe_draw = ImageDraw.Draw(probe)
    w = _text_width(probe_draw, text, font) + 8
    layer = Image.new("RGBA", (w + 8, 28), (255, 255, 255, 0))
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.text((4, 3), text, fill="#4b5563", font=font)
    layer = layer.rotate(90, expand=True)
    base.paste(layer, (x, int(y - layer.height / 2)), layer)


def _draw_legend(draw, entries, width, height):
    if not entries:
        return 0
    font = _font(14)
    rows, row, x = [], [], 0
    max_width = width - 120
    for label, color in entries:
        label = str(label or "Series")
        item_width = 22 + _text_width(draw, label, font) + 24
        if row and x + item_width > max_width:
            rows.append(row); row = []; x = 0
        row.append((label, color, item_width)); x += item_width
    if row:
        rows.append(row)
    y = height - 18 - 22 * len(rows)
    for row in rows:
        total = sum(item[2] for item in row)
        x = max(30, (width - total) // 2)
        for label, color, item_width in row:
            draw.rectangle((x, y + 4, x + 12, y + 16), fill=color)
            draw.text((x + 17, y + 1), label, fill="#374151", font=font)
            x += item_width
        y += 22
    return 22 * len(rows) + 14


def _grid_and_y_axis(draw, lo, hi, left, right, top, bottom, horizontal=False):
    font = _font(13)
    for tick in _ticks(lo, hi):
        if horizontal:
            x = left + (tick - lo) / (hi - lo) * (right - left)
            draw.line((x, top, x, bottom), fill="#e5e7eb")
            label = _fmt(tick)
            draw.text((x - _text_width(draw, label, font) / 2, bottom + 8),
                      label, fill="#6b7280", font=font)
        else:
            y = bottom - (tick - lo) / (hi - lo) * (bottom - top)
            draw.line((left, y, right, y), fill="#e5e7eb")
            label = _fmt(tick)
            draw.text((left - 8 - _text_width(draw, label, font), y - 7),
                      label, fill="#6b7280", font=font)
    draw.line((left, bottom, right, bottom), fill="#9ca3af")
    draw.line((left, top, left, bottom), fill="#9ca3af")


def _dashed_line(draw, points, fill, width=2, dash=(7, 5)):
    for p1, p2 in zip(points, points[1:]):
        x1, y1 = p1; x2, y2 = p2
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist == 0:
            continue
        pos = 0.0
        while pos < dist:
            end = min(dist, pos + dash[0])
            sx = x1 + (x2 - x1) * pos / dist
            sy = y1 + (y2 - y1) * pos / dist
            ex = x1 + (x2 - x1) * end / dist
            ey = y1 + (y2 - y1) * end / dist
            draw.line((sx, sy, ex, ey), fill=fill, width=width)
            pos += dash[0] + dash[1]


def _prepare_bar_data(traces):
    first = traces[0]
    horizontal = first.get("orientation") == "h"
    cats = list(first.get("y") if horizontal else first.get("x")) or []
    cats = [str(c) for c in cats]
    series = []
    for index, trace in enumerate(traces[:MAX_TRACES]):
        raw = list(trace.get("x") if horizontal else trace.get("y")) or []
        vals = [_number(v) for v in raw[:MAX_POINTS_PER_TRACE]]
        vals = vals + [None] * max(0, len(cats) - len(vals))
        series.append({
            "name": trace.get("name") or f"Series {index + 1}",
            "values": vals[:len(cats)],
            "color": _trace_color(trace, index),
            "point_colors": _trace_point_colors(trace, index, len(cats)),
            "text": list(trace.get("text") or []),
        })
    return horizontal, cats, series


def _bar_extents(series, stacked):
    vals = []
    if stacked:
        for pos in range(len(series[0]["values"])):
            pos_sum = sum(t["values"][pos] or 0 for t in series if (t["values"][pos] or 0) > 0)
            neg_sum = sum(t["values"][pos] or 0 for t in series if (t["values"][pos] or 0) < 0)
            vals.extend([pos_sum, neg_sum])
    else:
        for trace in series:
            vals.extend(v for v in trace["values"] if v is not None)
    return vals



def _horizontal_stack_rects(draw, series, ci, center, band, left, right, lo, hi):
    pos_acc = neg_acc = 0.0
    for trace in series:
        value = trace["values"][ci]
        if value is None:
            continue
        start = pos_acc if value >= 0 else neg_acc
        end = start + value
        if value >= 0:
            pos_acc = end
        else:
            neg_acc = end
        x1 = left + (start - lo) / (hi - lo) * (right - left)
        x2 = left + (end - lo) / (hi - lo) * (right - left)
        draw.rectangle((min(x1, x2), center - band * 0.32,
                        max(x1, x2), center + band * 0.32),
                       fill=trace["point_colors"][ci])


def _horizontal_group_rects(draw, series, ci, center, band, zero_x, left, right, lo, hi):
    height = min(band * 0.68 / max(1, len(series)), 22)
    for si, trace in enumerate(series):
        value = trace["values"][ci]
        if value is None:
            continue
        x = left + (value - lo) / (hi - lo) * (right - left)
        cy = center + (si - (len(series) - 1) / 2) * height
        draw.rectangle((min(zero_x, x), cy - height / 2,
                        max(zero_x, x), cy + height / 2),
                       fill=trace["point_colors"][ci])


def _draw_horizontal_bars(draw, cats, series, left, right, top, bottom, lo, hi, zero_frac, font, stacked):
    zero_x = left + zero_frac * (right - left)
    band = (bottom - top) / max(1, len(cats))
    for ci, cat in enumerate(cats):
        center = top + (ci + 0.5) * band
        _draw_right_aligned_wrapped_label(
            draw, cat, left - 9, center, left - 16, font)
        if stacked:
            _horizontal_stack_rects(
                draw, series, ci, center, band, left, right, lo, hi)
        else:
            _horizontal_group_rects(
                draw, series, ci, center, band, zero_x, left, right, lo, hi)
    draw.line((zero_x, top, zero_x, bottom), fill="#6b7280", width=1)

def _vertical_stack_rects(draw, series, ci, center, band, top, bottom, lo, hi):
    pos_acc = neg_acc = 0.0
    for trace in series:
        value = trace["values"][ci]
        if value is None:
            continue
        start = pos_acc if value >= 0 else neg_acc
        end = start + value
        if value >= 0:
            pos_acc = end
        else:
            neg_acc = end
        y1 = bottom - (start - lo) / (hi - lo) * (bottom - top)
        y2 = bottom - (end - lo) / (hi - lo) * (bottom - top)
        draw.rectangle((center - band * 0.32, min(y1, y2),
                        center + band * 0.32, max(y1, y2)),
                       fill=trace["point_colors"][ci])


def _vertical_group_rects(draw, series, ci, center, band, zero_y, top, bottom, lo, hi):
    width = min(band * 0.68 / max(1, len(series)), 34)
    for si, trace in enumerate(series):
        value = trace["values"][ci]
        if value is None:
            continue
        y = bottom - (value - lo) / (hi - lo) * (bottom - top)
        cx = center + (si - (len(series) - 1) / 2) * width
        draw.rectangle((cx - width / 2, min(zero_y, y),
                        cx + width / 2, max(zero_y, y)),
                       fill=trace["point_colors"][ci])


def _draw_vertical_category_label(draw, cat, cats, ci, center, band, bottom, font):
    label_every = max(1, math.ceil(len(cats) / 12))
    if ci % label_every == 0:
        label = _fit(draw, cat, max(34, band * label_every * 0.9), font)
        _draw_centered_label(draw, label, center, bottom + 10, font)


def _draw_vertical_bars(draw, cats, series, left, right, top, bottom, lo, hi, zero_frac, font, stacked):
    zero_y = bottom - zero_frac * (bottom - top)
    band = (right - left) / max(1, len(cats))
    for ci, cat in enumerate(cats):
        center = left + (ci + 0.5) * band
        _draw_vertical_category_label(
            draw, cat, cats, ci, center, band, bottom, font)
        if stacked:
            _vertical_stack_rects(
                draw, series, ci, center, band, top, bottom, lo, hi)
        else:
            _vertical_group_rects(
                draw, series, ci, center, band, zero_y, top, bottom, lo, hi)
    draw.line((left, zero_y, right, zero_y), fill="#6b7280", width=1)

def _render_bars(_img, draw, traces, layout, plot):
    left, right, top, bottom = plot
    horizontal, cats, series = _prepare_bar_data(traces)
    if not cats or not series:
        return False
    stacked = layout.get("barmode") == "stack"
    vals = _bar_extents(series, stacked)
    axis_layout = layout.get("xaxis" if horizontal else "yaxis") or {}
    lo, hi = _axis_range(vals, axis_layout.get("range"), include_zero=True)
    _grid_and_y_axis(draw, lo, hi, left, right, top, bottom, horizontal=horizontal)
    zero_frac = (0 - lo) / (hi - lo) if hi != lo else 0
    font = _font(13)

    if horizontal:
        _draw_horizontal_bars(draw, cats, series, left, right, top, bottom, lo, hi, zero_frac, font, stacked)
    else:
        _draw_vertical_bars(draw, cats, series, left, right, top, bottom, lo, hi, zero_frac, font, stacked)
    return True


def _prepare_scatter_series(traces, cats):
    series = []
    values = []
    for index, trace in enumerate(traces[:MAX_TRACES]):
        ys = [_number(v) for v in list(trace.get("y") or [])[:MAX_POINTS_PER_TRACE]]
        ys = ys + [None] * max(0, len(cats) - len(ys))
        values.extend(v for v in ys if v is not None)
        line = trace.get("line") if isinstance(trace.get("line"), dict) else {}
        series.append({"name": trace.get("name") or f"Series {index + 1}",
                       "values": ys[:len(cats)], "color": _trace_color(trace, index),
                       "dash": line.get("dash"), "mode": trace.get("mode")})
    return series, values


def _scatter_point(ci, value, cats, left, right, top, bottom, lo, hi, step):
    x = left + (ci * step if len(cats) > 1 else (right - left) / 2)
    y = bottom - (value - lo) / (hi - lo) * (bottom - top)
    return x, y


def _draw_scatter_segment(draw, segment, trace):
    if len(segment) <= 1:
        return
    if trace["dash"] in ("dot", "dash", "dashdot"):
        _dashed_line(draw, segment, trace["color"], width=3)
    else:
        draw.line(segment, fill=trace["color"], width=3, joint="curve")


def _draw_scatter_markers(draw, trace, cats, left, right, top, bottom, lo, hi, step):
    if "markers" not in str(trace.get("mode") or "lines+markers") and len(cats) >= 80:
        return
    for ci, value in enumerate(trace["values"]):
        if value is None:
            continue
        x, y = _scatter_point(ci, value, cats, left, right, top, bottom, lo, hi, step)
        draw.ellipse((x - 3.5, y - 3.5, x + 3.5, y + 3.5),
                     fill=trace["color"], outline="white")


def _draw_scatter_trace(draw, trace, cats, left, right, top, bottom, lo, hi, step):
    segment = []
    for ci, value in enumerate(trace["values"]):
        if value is None:
            _draw_scatter_segment(draw, segment, trace)
            segment = []
            continue
        segment.append(_scatter_point(
            ci, value, cats, left, right, top, bottom, lo, hi, step))
    _draw_scatter_segment(draw, segment, trace)
    _draw_scatter_markers(draw, trace, cats, left, right, top, bottom, lo, hi, step)


def _scatter_label_width(count):
    if count <= 8:
        return 112
    if count <= 15:
        return 100
    return 92


def _draw_scatter_labels(draw, cats, left, right, bottom, step, font):
    label_every = max(1, math.ceil(len(cats) / 12))
    for ci, cat in enumerate(cats):
        if ci % label_every:
            continue
        x = left + (ci * step if len(cats) > 1 else (right - left) / 2)
        label = _fit(draw, cat, _scatter_label_width(len(cats)), font)
        _draw_centered_label(draw, label, x, bottom + 10, font)


def _render_scatter(_img, draw, traces, layout, plot):
    left, right, top, bottom = plot
    cats = [str(c) for c in (traces[0].get("x") or [])]
    series, values = _prepare_scatter_series(traces, cats)
    if not cats or not series:
        return False
    yaxis = layout.get("yaxis") or {}
    lo, hi = _axis_range(values, yaxis.get("range"), include_zero=False)
    _grid_and_y_axis(draw, lo, hi, left, right, top, bottom)
    font = _font(13)
    step = (right - left) / max(1, len(cats) - 1) if len(cats) > 1 else 0
    for trace in series:
        _draw_scatter_trace(draw, trace, cats, left, right, top, bottom, lo, hi, step)
    _draw_scatter_labels(draw, cats, left, right, bottom, step, font)
    return True


def _render_no_data(width, height, message="No chart data"):
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(22, True)
    text_width = _text_width(draw, message, font)
    draw.text(((width - text_width) / 2, height / 2 - 14), message,
              fill="#6b7280", font=font)
    return img



def _hex_rgb(color):
    color = _color(color, "#000000")
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _lerp_color(c1, c2, frac):
    a, b = _hex_rgb(c1), _hex_rgb(c2)
    return HEX_COLOR_FORMAT % tuple(
        int(a[i] + (b[i] - a[i]) * frac) for i in range(3))


def _scale_points(scale):
    points = []
    for item in scale or [[0.0, "#eef3ff"], [1.0, "#1a56db"]]:
        try:
            points.append((float(item[0]), item[1]))
        except Exception:
            continue
    if not points:
        points = [(0.0, "#eef3ff"), (1.0, "#1a56db")]
    return sorted(points)


def _interpolate_scale(points, frac):
    if frac <= points[0][0]:
        return _color(points[0][1], "#eef3ff")
    if frac >= points[-1][0]:
        return _color(points[-1][1], "#1a56db")
    for (p1, c1), (p2, c2) in zip(points, points[1:]):
        if p1 <= frac <= p2:
            local = 0.0 if p2 == p1 else (frac - p1) / (p2 - p1)
            return _lerp_color(c1, c2, local)
    return _color(points[-1][1], "#1a56db")


def _scale_color(scale, value, zmin, zmax):
    if value is None:
        return "#f4f5f7"
    frac = (0.5 if zmax == zmin else
            max(0.0, min(1.0, (value - zmin) / (zmax - zmin))))
    return _interpolate_scale(_scale_points(scale), frac)


def _blend_with_white(color, amount=0.86):
    r, g, b = _hex_rgb(color)
    return HEX_COLOR_FORMAT % tuple(
        int(channel + (255 - channel) * amount) for channel in (r, g, b))


def _contrast_text(color):
    r, g, b = _hex_rgb(color)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#111827" if luminance > 0.58 else "#ffffff"


def _heatmap_cell_text(trace, row, col):
    text_values = trace.get("text") or []
    if row < len(text_values) and isinstance(text_values[row], list) and \
            col < len(text_values[row]):
        return str(text_values[row][col] or "")
    return ""


def _heatmap_cell_geometry(ctx, visual_row, col):
    x1 = ctx["left"] + col * ctx["cw"] + ctx["xgap"] / 2
    x2 = ctx["left"] + (col + 1) * ctx["cw"] - ctx["xgap"] / 2
    y1 = ctx["top"] + visual_row * ctx["ch"] + ctx["ygap"] / 2
    y2 = ctx["top"] + (visual_row + 1) * ctx["ch"] - ctx["ygap"] / 2
    return x1, x2, y1, y2


def _draw_heatmap_cell(draw, trace, zrows, row, visual_row, col, ctx):
    value = _number(zrows[row][col]) if col < len(zrows[row]) else None
    color = _scale_color(trace.get("colorscale"), value,
                         ctx["zmin"], ctx["zmax"])
    x1, x2, y1, y2 = _heatmap_cell_geometry(ctx, visual_row, col)
    draw.rectangle((x1, y1, x2, y2), fill=color)
    text = _heatmap_cell_text(trace, row, col)
    if text and ctx["cw"] > 18 and ctx["ch"] > 14:
        font = ctx["font"]
        label = _fit(draw, text, max(10, ctx["cw"] - 5), font)
        draw.text((x1 + (ctx["cw"] - _text_width(draw, label, font)) / 2,
                   y1 + (ctx["ch"] - 12) / 2), label,
                  fill=_contrast_text(color), font=font)


def _draw_heatmap_cells(draw, trace, zrows, cols, row_order, ctx):
    for visual_row, source_row in enumerate(row_order):
        for col in range(cols):
            _draw_heatmap_cell(draw, trace, zrows, source_row, visual_row,
                               col, ctx)


def _draw_heatmap_labels(draw, xlabels, ylabels, row_order, cols,
                         left, top, bottom, cw, ch, font):
    xfont = _font(10)
    label_every = max(1, math.ceil(cols / 18))
    for col, label in enumerate(xlabels[:cols]):
        if col % label_every:
            continue
        x = left + (col + 0.5) * cw
        label = _fit(draw, label, min(80, max(24, cw * label_every - 4)), xfont)
        _draw_centered_label(draw, label, x, bottom + 8, xfont)
    for visual_row, source_row in enumerate(row_order):
        label = ylabels[source_row] if source_row < len(ylabels) else str(source_row)
        y = top + (visual_row + 0.5) * ch
        _draw_right_aligned_wrapped_label(draw, label, left - 8, y, left - 16, font)


def _draw_heatmap_scale(draw, trace, right, top, bottom, zmin, zmax):
    bar_x = right + 22
    bar_w = 14
    height = max(1, int(bottom - top))
    for offset in range(height + 1):
        frac = offset / height
        yy = bottom - offset
        color = _scale_color(trace.get("colorscale"),
                             zmin + frac * (zmax - zmin), zmin, zmax)
        draw.line((bar_x, yy, bar_x + bar_w, yy), fill=color)
    draw.rectangle((bar_x, top, bar_x + bar_w, bottom), outline="#9ca3af")
    for tick in _ticks(zmin, zmax, 4):
        yy = bottom - (tick - zmin) / (zmax - zmin) * (bottom - top)
        draw.text((bar_x + bar_w + 5, yy - 6), _fmt(tick),
                  fill="#4b5563", font=_font(10))


def _heatmap_zrange(trace, finite):
    zmin = _number(trace.get("zmin"))
    zmax = _number(trace.get("zmax"))
    if zmin is None:
        zmin = min(finite) if finite else 0.0
    if zmax is None:
        zmax = max(finite) if finite else 1.0
    if zmax == zmin:
        zmax = zmin + 1.0
    return zmin, zmax


def _render_heatmap(_img, draw, trace, _layout, plot):
    left, right, top, bottom = plot
    zrows = trace.get("z") or []
    if not zrows:
        return False
    xlabels = [str(v) for v in (trace.get("x") or list(range(len(zrows[0]))))]
    ylabels = [str(v) for v in (trace.get("y") or list(range(len(zrows))))]
    rows = len(zrows)
    cols = max((len(row) for row in zrows), default=0)
    if not rows or not cols:
        return False
    finite = [v for v in (_number(value) for row in zrows for value in row)
              if v is not None]
    zmin, zmax = _heatmap_zrange(trace, finite)
    showscale = bool(trace.get("showscale", True))
    if showscale:
        right -= 78
    xgap = int(trace.get("xgap") or 0)
    ygap = int(trace.get("ygap") or 0)
    cw = (right - left) / cols
    ch = (bottom - top) / rows
    font = _font(11)
    row_order = list(range(rows))[::-1]
    cell_ctx = {"left": left, "top": top, "cw": cw, "ch": ch,
                "xgap": xgap, "ygap": ygap, "zmin": zmin,
                "zmax": zmax, "font": font}
    _draw_heatmap_cells(draw, trace, zrows, cols, row_order, cell_ctx)
    _draw_heatmap_labels(draw, xlabels, ylabels, row_order, cols,
                         left, top, bottom, cw, ch, font)
    draw.rectangle((left, top, right, bottom), outline="#9ca3af")
    if showscale:
        _draw_heatmap_scale(draw, trace, right, top, bottom, zmin, zmax)
    return True


def _quartiles(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    def percentile(p):
        if len(vals) == 1:
            return vals[0]
        pos = (len(vals) - 1) * p
        lo = int(math.floor(pos)); hi = int(math.ceil(pos))
        if lo == hi:
            return vals[lo]
        return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)
    q1 = percentile(0.25); q3 = percentile(0.75)
    iqr = q3 - q1
    low_fence = q1 - 1.5 * iqr
    high_fence = q3 + 1.5 * iqr
    inside = [v for v in vals if low_fence <= v <= high_fence]
    return {"min": min(inside) if inside else vals[0],
            "q1": q1, "median": percentile(0.5), "q3": q3,
            "max": max(inside) if inside else vals[-1],
            "outliers": [v for v in vals if v < low_fence or v > high_fence],
            "values": vals}


def _render_box(_img, draw, traces, layout, plot):
    left, right, top, bottom = plot
    boxes = []
    values = []
    for index, trace in enumerate(traces[:MAX_TRACES]):
        nums = [_number(v) for v in list(trace.get("y") or [])[:MAX_POINTS_PER_TRACE]]
        stats = _quartiles(nums)
        if stats:
            boxes.append({"name": trace.get("name") or f"Series {index + 1}",
                          "stats": stats, "color": _trace_color(trace, index)})
            values.extend(stats["values"])
    if not boxes:
        return False
    lo, hi = _axis_range(values, (layout.get("yaxis") or {}).get("range"), include_zero=True)
    _grid_and_y_axis(draw, lo, hi, left, right, top, bottom)
    band = (right - left) / len(boxes)
    font = _font(12)
    for index, box in enumerate(boxes):
        cx = left + (index + 0.5) * band
        stats = box["stats"]
        def y(value):
            return bottom - (value - lo) / (hi - lo) * (bottom - top)
        half = min(42, band * 0.24)
        draw.line((cx, y(stats["min"]), cx, y(stats["max"])), fill=box["color"], width=2)
        draw.line((cx - half * 0.55, y(stats["min"]), cx + half * 0.55, y(stats["min"])), fill=box["color"], width=2)
        draw.line((cx - half * 0.55, y(stats["max"]), cx + half * 0.55, y(stats["max"])), fill=box["color"], width=2)
        draw.rectangle((cx - half, y(stats["q3"]), cx + half, y(stats["q1"])),
                       fill=box["color"] + "", outline=box["color"])
        # Use a translucent-looking light fill by overlaying white in the box body.
        draw.rectangle((cx - half + 2, y(stats["q3"]) + 2,
                        cx + half - 2, y(stats["q1"]) - 2),
                       fill=_blend_with_white(box["color"]))
        draw.line((cx - half, y(stats["median"]), cx + half, y(stats["median"])),
                  fill="#111827", width=2)
        for outlier in stats["outliers"][:200]:
            oy = y(outlier)
            draw.ellipse((cx - 3, oy - 3, cx + 3, oy + 3),
                         fill="white", outline=box["color"], width=2)
        label = _fit(draw, box["name"], max(45, band * 0.86), font)
        _draw_centered_label(draw, label, cx, bottom + 9, font)
    return True


def _pie_point_colors(trace, count):
    """Point colours for one pie trace, defaulting to a per-slice palette."""
    marker = trace.get("marker") if isinstance(trace.get("marker"), dict) else {}
    raw = marker.get("colors")
    if raw is None:
        raw = marker.get("color")

    def fallback(index):
        return _DEFAULT_COLORS[index % len(_DEFAULT_COLORS)]

    if isinstance(raw, (list, tuple)):
        return [_color(raw[index] if index < len(raw) else None,
                       fallback(index))
                for index in range(count)]
    single = _color(raw, None)
    return [single or fallback(index) for index in range(count)]


def _pie_values(trace):
    labels = [str(v) for v in list(trace.get("labels") or [])[:MAX_POINTS_PER_TRACE]]
    raw = list(trace.get("values") or [])[:MAX_POINTS_PER_TRACE]
    values = [_number(v) for v in raw]
    count = min(len(labels), len(values))
    labels = labels[:count]
    values = values[:count]
    colors = _pie_point_colors(trace, count)
    return labels, values, colors


def _render_pie(_img, draw, traces, _layout, plot):
    if len(traces) != 1:
        return False
    trace = traces[0]
    labels, values, colors = _pie_values(trace)
    pairs = [(label, value, color) for label, value, color
             in zip(labels, values, colors)
             if value is not None and value > 0]
    total = sum(value for _label, value, _color in pairs)
    if not pairs or total <= 0:
        return False
    left, right, top, bottom = plot
    diameter = max(1, min(right - left, bottom - top) - 16)
    cx = (left + right) / 2
    cy = (top + bottom) / 2
    x1, y1 = cx - diameter / 2, cy - diameter / 2
    x2, y2 = cx + diameter / 2, cy + diameter / 2
    start = -90.0
    font = _font(13, True)
    for label, value, color in pairs:
        sweep = 360.0 * value / total
        end = start + sweep
        draw.pieslice((x1, y1, x2, y2), start=start, end=end,
                      fill=color, outline="white", width=2)
        if sweep >= 16:
            angle = math.radians(start + sweep / 2)
            tx = cx + math.cos(angle) * diameter * 0.31
            ty = cy + math.sin(angle) * diameter * 0.31
            text = f"{round(100 * value / total)}%"
            draw.text((tx - _text_width(draw, text, font) / 2, ty - 7),
                      text, fill=_contrast_text(color), font=font)
        start = end
    return True


def _figure_from_json(fig_json, key):
    try:
        figure = json.loads(fig_json) if isinstance(fig_json, str) else fig_json
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{key}: invalid Plotly figure JSON") from exc
    if not isinstance(figure, dict):
        raise RuntimeError(f"{key}: Plotly figure is not an object")
    return figure


def _validate_heatmap_data(zrows, key):
    if not isinstance(zrows, (list, tuple)):
        return
    if len(zrows) > MAX_POINTS_PER_TRACE:
        raise RuntimeError(f"{key}: too many points in trace")
    cells = 0
    for row in zrows:
        if not isinstance(row, (list, tuple)):
            raise RuntimeError(f"{key}: malformed heatmap data")
        cells += len(row)
        if len(row) > MAX_POINTS_PER_TRACE or cells > MAX_POINTS_PER_TRACE:
            raise RuntimeError(f"{key}: too many points in trace")


def _validate_trace_sizes(trace, key):
    for field in ("x", "y", "labels", "values"):
        value = trace.get(field)
        if isinstance(value, (list, tuple)) and len(value) > MAX_POINTS_PER_TRACE:
            raise RuntimeError(f"{key}: too many points in trace")
    _validate_heatmap_data(trace.get("z"), key)


def _validate_traces(traces, key):
    if len(traces) > MAX_TRACES:
        raise RuntimeError(f"{key}: too many traces")
    if any(not isinstance(trace, dict) for trace in traces):
        raise RuntimeError(f"{key}: malformed Plotly trace")
    kinds = {trace.get("type") for trace in traces}
    if not kinds or not kinds <= {"bar", "scatter", "heatmap", "box", "pie"}:
        unsupported = ", ".join(sorted(str(k or "unknown") for k in kinds))
        raise RuntimeError(
            f"{key}: unsupported Plotly trace type for server export: {unsupported}")
    if len(kinds) != 1:
        raise RuntimeError(f"{key}: mixed Plotly trace types are not supported")
    if kinds == {"pie"} and len(traces) != 1:
        raise RuntimeError(f"{key}: pie export supports exactly one trace")
    for trace in traces:
        _validate_trace_sizes(trace, key)


def _figure_canvas(draw, layout, traces):
    title = _layout_title(layout)
    title_height = 34 if title else 12
    if title:
        draw.text((30, 14), _fit(draw, title, RENDER_WIDTH - 60, _font(20, True)),
                  fill="#111827", font=_font(20, True))
    legend_entries = []
    if layout.get("showlegend", True):
        if traces and traces[0].get("type") == "pie":
            labels, _values, colors = _pie_values(traces[0])
            legend_entries = list(zip(labels, colors))
        else:
            legend_entries = [(str(t.get("name") or f"Series {i + 1}"),
                               _trace_color(t, i)) for i, t in enumerate(traces)
                              if t.get("type") != "heatmap" and t.get("showlegend", True)]
    legend_height = _draw_legend(draw, legend_entries, RENDER_WIDTH, RENDER_HEIGHT)
    top = title_height + 22
    bottom = RENDER_HEIGHT - legend_height - 76
    first = traces[0]
    horizontal = first.get("type") == "bar" and first.get("orientation") == "h"
    if horizontal or first.get("type") == "heatmap":
        cats = [str(c) for c in (first.get("y") or [])]
        font = _font(13)
        needed = max([_text_width(draw, c, font) for c in cats] or [80])
        left = min(330, max(86, needed + 30))
    else:
        left = 88
    return (left, RENDER_WIDTH - 34, top, bottom)


def _render_supported_traces(img, draw, traces, layout, plot, key):
    first_type = traces[0].get("type")
    if first_type == "bar":
        return _render_bars(img, draw, traces, layout, plot)
    if first_type == "scatter":
        return _render_scatter(img, draw, traces, layout, plot)
    if first_type == "heatmap":
        if len(traces) != 1:
            raise RuntimeError(f"{key}: heatmap export supports exactly one trace")
        return _render_heatmap(img, draw, traces[0], layout, plot)
    if first_type == "pie":
        return _render_pie(img, draw, traces, layout, plot)
    return _render_box(img, draw, traces, layout, plot)


def _draw_axis_titles(img, draw, layout, plot):
    _left, _right, top, bottom = plot
    xtitle = _axis_title(layout, "xaxis")
    ytitle = _axis_title(layout, "yaxis")
    if xtitle:
        font = _font(15, True)
        draw.text(((RENDER_WIDTH - _text_width(draw, xtitle, font)) / 2,
                   bottom + 34), xtitle,
                  fill="#4b5563", font=font)
    _draw_rotated_ytitle(img, ytitle, 12, (top + bottom) / 2, _font(15, True))


def _render_figure_image(traces, layout, key):
    if not traces:
        return _render_no_data(RENDER_WIDTH, RENDER_HEIGHT)
    _validate_traces(traces, key)
    img = Image.new("RGB", (RENDER_WIDTH, RENDER_HEIGHT), "white")
    draw = ImageDraw.Draw(img)
    plot = _figure_canvas(draw, layout, traces)
    rendered = _render_supported_traces(img, draw, traces, layout, plot, key)
    if not rendered:
        return _render_no_data(RENDER_WIDTH, RENDER_HEIGHT)
    _draw_axis_titles(img, draw, layout, plot)
    return img


def render_figure_png(fig_json, key="chart"):
    """Render one supported Plotly figure JSON document to PNG bytes."""
    figure = _figure_from_json(fig_json, key)
    img = _render_figure_image(
        figure.get("data") or [], figure.get("layout") or {}, key)
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def render_plotly_pngs(figures):
    """Render ordered Plotly figure JSON mapping to PNG data URLs.

    Every figure slot must be represented.  Null/empty figure definitions get
    the distinct no-data image; unsupported or malformed non-empty figures
    raise RuntimeError so callers can mark the export failed explicitly instead
    of silently emitting chartless output.
    """
    rendered = {}
    for key, fig_json in (figures or {}).items():
        try:
            if not fig_json or fig_json == "null":
                out = io.BytesIO()
                _render_no_data(RENDER_WIDTH, RENDER_HEIGHT).save(
                    out, format="PNG", optimize=True)
                png = out.getvalue()
            else:
                png = render_figure_png(fig_json, key=key)
        except RuntimeError:
            raise
        except Exception as exc:
            detail = " ".join(str(exc).split())[:500]
            raise RuntimeError(f"{key}: chart rendering failed: {detail}") from exc
        rendered[key] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return rendered
