"""Delta-2 VER-10..14 server-side version comparison.

The comparison engine deliberately returns plain data plus small, already
escaped HTML fragments. Browser pages render the fragments directly; REST
clients can consume the token lists without depending on presentation
markup. User text is never interpolated unescaped.
"""

from __future__ import annotations

import difflib
import re

from markupsafe import Markup, escape

from .rich_text import sanitize_markdown_source

_WORD_TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]", re.UNICODE)
_WORD_RE = re.compile(r"\w+", re.UNICODE)
_STEP_SIMILARITY_THRESHOLD = 0.30
STATE_UNCHANGED = "unchanged"
STATE_CHANGED = "changed"
STATE_ADDED = "added"
STATE_REMOVED = "removed"
STATE_MOVED = "moved"
TOKEN_EQUAL = "equal"


def requested_version_numbers(args, current_version: int) -> tuple[int, int]:
    """Parse the shared from/to query contract used by UI and API."""
    default_from = current_version - 1 if current_version > 1 else current_version
    try:
        return (int(args.get("from", default_from)),
                int(args.get("to", current_version)))
    except (TypeError, ValueError) as exc:
        raise ValueError("version numbers must be integers") from exc


def requested_view_mode(args) -> str:
    mode = args.get("view", "side")
    if mode not in {"side", "unified"}:
        raise ValueError("view must be side or unified")
    return mode


def _text(value) -> str:
    return "" if value is None else sanitize_markdown_source(str(value))


def _word_tokens(text: str) -> list[str]:
    return _WORD_TOKEN_RE.findall(text or "")


def diff_state(left, right) -> str:
    left_text = _text(left)
    right_text = _text(right)
    if left_text == right_text:
        return STATE_UNCHANGED
    if not left_text:
        return STATE_ADDED
    if not right_text:
        return STATE_REMOVED
    return STATE_CHANGED


def _append_side_tokens(left_tokens, right_tokens, unified_tokens,
                        tag, a_part, b_part):
    if tag == TOKEN_EQUAL:
        for token in a_part:
            item = {"type": TOKEN_EQUAL, "text": token}
            left_tokens.append(dict(item))
            right_tokens.append(dict(item))
            unified_tokens.append(dict(item))
        return
    if tag in {"delete", "replace"}:
        for token in a_part:
            item = {"type": STATE_REMOVED, "text": token}
            left_tokens.append(dict(item))
            unified_tokens.append(dict(item))
    if tag in {"insert", "replace"}:
        for token in b_part:
            item = {"type": STATE_ADDED, "text": token}
            right_tokens.append(dict(item))
            unified_tokens.append(dict(item))


def _tokens_html(tokens) -> Markup:
    rendered = []
    for token in tokens:
        content = str(escape(token["text"]))
        if token["type"] == STATE_ADDED:
            rendered.append(f'<ins class="diff-added">{content}</ins>')
        elif token["type"] == STATE_REMOVED:
            rendered.append(f'<del class="diff-removed">{content}</del>')
        else:
            rendered.append(content)
    return Markup("".join(rendered))


def diff_text(left, right) -> dict:
    """Word-level diff of two text values, preserving whitespace tokens."""
    left_text = _text(left)
    right_text = _text(right)
    a_tokens = _word_tokens(left_text)
    b_tokens = _word_tokens(right_text)
    matcher = difflib.SequenceMatcher(None, a_tokens, b_tokens,
                                      autojunk=False)
    left_tokens: list[dict] = []
    right_tokens: list[dict] = []
    unified_tokens: list[dict] = []
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        _append_side_tokens(left_tokens, right_tokens, unified_tokens,
                            tag, a_tokens[a1:a2], b_tokens[b1:b2])
    return {
        "state": diff_state(left_text, right_text),
        "left_text": left_text,
        "right_text": right_text,
        "left_tokens": left_tokens,
        "right_tokens": right_tokens,
        "unified_tokens": unified_tokens,
        "left_html": _tokens_html(left_tokens),
        "right_html": _tokens_html(right_tokens),
        "unified_html": _tokens_html(unified_tokens),
    }


def _step_value(step, key, default=""):
    if isinstance(step, dict):
        return step.get(key, default) or default
    return getattr(step, key, default) or default


def _ordered_steps(steps) -> list[dict]:
    rows = []
    for step in sorted(steps or [], key=lambda row: _step_value(row, "order", 0)):
        rows.append({
            "order": _step_value(step, "order", 0),
            "action": _text(_step_value(step, "action")),
            "expected": _text(_step_value(step, "expected")),
        })
    return rows


def _signature(step) -> tuple[str, str]:
    return step["action"], step["expected"]


def _pair_exact_steps(left, right, pairs, unmatched_left, unmatched_right):
    right_by_signature = {}
    for index in sorted(unmatched_right):
        right_by_signature.setdefault(_signature(right[index]), []).append(index)
    for left_index in sorted(unmatched_left):
        candidates = [index for index in right_by_signature.get(
            _signature(left[left_index]), []) if index in unmatched_right]
        if not candidates:
            continue
        right_index = min(
            candidates,
            key=lambda index, reference=left_index:
                (abs(index - reference), index))
        pairs[left_index] = right_index
        unmatched_left.discard(left_index)
        unmatched_right.discard(right_index)


def _pair_same_position_steps(pairs, unmatched_left, unmatched_right):
    for index in sorted(unmatched_left):
        if index in unmatched_right:
            pairs[index] = index
            unmatched_left.discard(index)
            unmatched_right.discard(index)


def _word_set(text: str) -> set[str]:
    return set(_WORD_RE.findall((text or "").lower()))


def _jaccard(left: str, right: str) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    left_words = _word_set(left)
    right_words = _word_set(right)
    if not left_words and not right_words:
        return 1.0
    union = left_words | right_words
    if not union:
        return 0.0
    return len(left_words & right_words) / len(union)


def _step_similarity(left, right) -> float:
    return (_jaccard(left["action"], right["action"]) * 0.55
            + _jaccard(left["expected"], right["expected"]) * 0.45)


def _pair_similar_steps(left, right, pairs, unmatched_left, unmatched_right):
    candidates = []
    for left_index in unmatched_left:
        for right_index in unmatched_right:
            similarity = _step_similarity(left[left_index], right[right_index])
            if similarity < _STEP_SIMILARITY_THRESHOLD:
                continue
            distance = abs(left_index - right_index)
            score = similarity - min(distance, 50) * 0.002
            candidates.append((score, similarity, distance,
                               left_index, right_index))
    candidates.sort(key=lambda row: (-row[0], -row[1], row[2], row[3], row[4]))
    for _score, _similarity, _distance, left_index, right_index in candidates:
        if left_index not in unmatched_left or right_index not in unmatched_right:
            continue
        pairs[left_index] = right_index
        unmatched_left.discard(left_index)
        unmatched_right.discard(right_index)


def _step_at(steps, index):
    if index is None:
        return None
    return steps[index]


def _step_text(step, key) -> str:
    if step is None:
        return ""
    return step[key]


def _step_pair_state(left_index, right_index, changed, moved) -> str:
    if left_index is None:
        return STATE_ADDED
    if right_index is None:
        return STATE_REMOVED
    if changed:
        return STATE_CHANGED
    if moved:
        return STATE_MOVED
    return STATE_UNCHANGED


def _step_position(index):
    if index is None:
        return None
    return index + 1


def _step_pair_similarity(left_step, right_step):
    if not left_step or not right_step:
        return None
    return round(_step_similarity(left_step, right_step), 4)


def _step_row(left, right, left_index, right_index) -> dict:
    left_step = _step_at(left, left_index)
    right_step = _step_at(right, right_index)
    action = diff_text(_step_text(left_step, "action"),
                       _step_text(right_step, "action"))
    expected = diff_text(_step_text(left_step, "expected"),
                         _step_text(right_step, "expected"))
    changed = action["state"] != STATE_UNCHANGED or \
        expected["state"] != STATE_UNCHANGED
    moved = left_index is not None and right_index is not None and \
        left_index != right_index
    return {
        "state": _step_pair_state(left_index, right_index, changed, moved),
        "changed": changed,
        "moved": moved,
        "left_index": left_index,
        "right_index": right_index,
        "left_position": _step_position(left_index),
        "right_position": _step_position(right_index),
        "action": action,
        "expected": expected,
        "similarity": _step_pair_similarity(left_step, right_step),
    }


def diff_steps(left_steps, right_steps) -> dict:
    """Compare ordered step lists as list items, not as one text blob.

    Matching is deterministic and deliberately cheap at the 200-step limit:
    exact content first, position second, then a greedy word-similarity pass
    with a small positional preference.
    """
    left = _ordered_steps(left_steps)
    right = _ordered_steps(right_steps)
    pairs: dict[int, int] = {}
    unmatched_left = set(range(len(left)))
    unmatched_right = set(range(len(right)))
    _pair_exact_steps(left, right, pairs, unmatched_left, unmatched_right)
    _pair_same_position_steps(pairs, unmatched_left, unmatched_right)
    _pair_similar_steps(left, right, pairs, unmatched_left, unmatched_right)

    rows = [_step_row(left, right, left_index, right_index)
            for left_index, right_index in sorted(pairs.items())]
    rows.extend(_step_row(left, right, left_index, None)
                for left_index in sorted(unmatched_left))
    rows.extend(_step_row(left, right, None, right_index)
                for right_index in sorted(unmatched_right))
    rows.sort(key=lambda row: (
        row["right_index"] if row["right_index"] is not None else row["left_index"],
        row["left_index"] if row["left_index"] is not None else 10**9))
    counts = dict.fromkeys(
        (STATE_UNCHANGED, STATE_CHANGED, STATE_MOVED, STATE_ADDED,
         STATE_REMOVED), 0)
    for row in rows:
        counts[row["state"]] += 1
    return {"rows": rows, "counts": counts, "left_count": len(left),
            "right_count": len(right)}


def _version_meta(version) -> dict:
    return {"id": version.id, "version": version.version,
            "author": version.author,
            "change_note": version.change_note,
            "created_at": version.created_at.isoformat()
            if version.created_at else None}


def _keywords_text(rows) -> str:
    return ", ".join(sorted(row.name for row in rows if row is not None))


def _custom_field_diffs(project, object_type, object_id) -> list[tuple]:
    if not getattr(project, "opt_custom_fields", False):
        return []
    from .cf_routes import fields_for, values_for
    values = values_for(object_type, object_id)
    rows = []
    for field in fields_for(project.id, object_type):
        if not field.show_in_spec:
            continue
        value = values.get(field.id, field.default_value or "")
        rows.append((f"custom_field:{field.id}",
                     f"Custom field: {field.label}", value, value))
    return rows


def _enum_label(value):
    return getattr(value, "label", getattr(value, "value", value))


def _field_rows(specs) -> list[dict]:
    rows = []
    for key, label, left, right in specs:
        row = {"key": key, "label": label, **diff_text(left, right)}
        rows.append(row)
    return rows


def _comparison_summary(fields, step_counts=None) -> dict:
    states = {row["state"] for row in fields}
    summary = {
        "fields_total": len(fields),
        "fields_changed": sum(1 for row in fields if row["state"] != STATE_UNCHANGED),
        "fields_added": STATE_ADDED in states,
        "fields_removed": STATE_REMOVED in states,
    }
    if step_counts is not None:
        summary["steps"] = dict(step_counts)
    return summary


def compare_case_versions(project, case, left, right) -> dict:
    """VER-10/11 comparison data for two versions of one test case."""
    from .keyword_svc import keywords_of_version
    left_keyword_text = _keywords_text(keywords_of_version(left))
    right_keyword_text = _keywords_text(keywords_of_version(right))
    specs = [
        ("title", "Title", left.title, right.title),
        ("summary", "Summary", left.summary, right.summary),
        ("preconditions", "Preconditions", left.preconditions,
         right.preconditions),
        ("postconditions", "Postconditions", left.postconditions,
         right.postconditions),
        ("execution_type", "Execution type",
         _enum_label(left.execution_type), _enum_label(right.execution_type)),
        ("importance", "Importance",
         _enum_label(left.importance), _enum_label(right.importance)),
        ("keywords", "Keywords", left_keyword_text, right_keyword_text),
        ("change_note", "Change note", left.change_note, right.change_note),
    ]
    specs.extend(_custom_field_diffs(project, "case", case.id))
    fields = _field_rows(specs)
    steps = diff_steps(left.steps, right.steps)
    return {
        "kind": "case",
        "identifier": case.identifier,
        "object_id": case.id,
        "project_id": project.id,
        "left": _version_meta(left),
        "right": _version_meta(right),
        "fields": fields,
        "steps": steps,
        "summary": _comparison_summary(fields, steps["counts"]),
    }


def compare_requirement_versions(project, requirement, left, right) -> dict:
    """VER-12 comparison data for two versions of one requirement."""
    from .kw_routes import keywords_of_requirement
    keyword_text = _keywords_text(keywords_of_requirement(requirement.id))
    specs = [
        ("title", "Title", left.title, right.title),
        ("description", "Description", left.description, right.description),
    ]
    specification = requirement.specification
    if specification is not None:
        # Requirement specifications are containers in the real data model,
        # not version rows. Their acceptance criteria therefore appear in
        # requirement-version comparison as explicit current specification
        # context rather than pretending either requirement version owns a
        # historical copy of the field.
        specs.append((
            "specification_acceptance_criteria",
            "Specification acceptance criteria (current)",
            specification.acceptance_criteria,
            specification.acceptance_criteria))
    specs.extend([
        ("keywords", "Keywords", keyword_text, keyword_text),
        ("change_note", "Change note", left.change_note, right.change_note),
    ])
    specs.extend(_custom_field_diffs(project, "requirement", requirement.id))
    fields = _field_rows(specs)
    return {
        "kind": "requirement",
        "identifier": requirement.identifier,
        "object_id": requirement.id,
        "project_id": project.id,
        "left": _version_meta(left),
        "right": _version_meta(right),
        "fields": fields,
        "steps": None,
        "summary": _comparison_summary(fields),
    }
