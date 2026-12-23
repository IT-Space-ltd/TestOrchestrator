"""Server-side projection for execution status distribution charts."""

BAR_WIDTH = 640
COORDINATE_SCALE = 1000
NOT_RUN_STATUS = "not run"
STATUS_ORDER = ("passed", "failed", "blocked", "skipped", NOT_RUN_STATUS)
STATUS_ICONS = {
    "passed": "✓",
    "failed": "✕",
    "blocked": "⊘",
    "skipped": "↷",
    NOT_RUN_STATUS: "○",
}


def _normalize_counts(counts):
    normalized = dict.fromkeys(STATUS_ORDER, 0)
    for key, value in (counts or {}).items():
        raw_key = getattr(key, "value", key)
        text_key = str(raw_key)
        if text_key == "not_run":
            text_key = NOT_RUN_STATUS
        if text_key in normalized:
            normalized[text_key] = int(value or 0)
    return normalized


def _coordinate_milli(units, total):
    scaled = units * BAR_WIDTH * COORDINATE_SCALE
    return (2 * scaled + total) // (2 * total)


def _format_milli(value):
    whole, fraction = divmod(value, COORDINATE_SCALE)
    if not fraction:
        return str(whole)
    return f"{whole}.{fraction:03d}".rstrip("0")


def _segment(key, count, percent, start, width):
    return {
        "key": key,
        "label": key,
        "icon": STATUS_ICONS[key],
        "count": count,
        "percent": percent,
        "x": _format_milli(start),
        "width": _format_milli(width),
    }


def execution_progress_chart(counts, total=None):
    normalized = _normalize_counts(counts)
    if total is None:
        total = sum(normalized.values())
    total = int(total or 0)
    segments = []
    cumulative = 0
    for key in STATUS_ORDER:
        count = normalized[key] if total > 0 else 0
        if total > 0:
            start = _coordinate_milli(cumulative, total)
            cumulative += count
            end = _coordinate_milli(cumulative, total)
            percent = round(100 * count / total)
            segments.append(_segment(
                key, count, percent, start, end - start))
        else:
            segments.append(_segment(key, 0, 0, 0, 0))
    text_summary = ", ".join(
        f"{row['count']} {row['label']} ({row['percent']}%)"
        for row in segments)
    return {
        "total": total,
        "segments": segments,
        "text_summary": text_summary,
    }
