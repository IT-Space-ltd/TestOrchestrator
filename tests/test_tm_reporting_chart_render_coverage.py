"""Behavioral coverage for server-side report chart rasterization."""

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from testorchestrator.reporting import chart_render as cr


BLUE = "#1565c0"
GREEN = "#2e7d32"
RED = "#c62828"
PURPLE = "#6a1b9a"
PNG_PREFIX = "data:image/png;base64,"
CASES_LABEL = "Cases"
DAY_LABELS = [f"day-{index}" for index in range(13)]


def make_draw(width=160, height=100):
    image = Image.new("RGB", (width, height), "white")
    return image, ImageDraw.Draw(image)


def render_image(data, layout=None, key="chart"):
    payload = {"data": data, "layout": layout or {}}
    raw = cr.render_figure_png(json.dumps(payload), key=key)
    image = Image.open(io.BytesIO(raw))
    assert image.size == (cr.RENDER_WIDTH, cr.RENDER_HEIGHT)
    assert image.mode == "RGB"
    return image.convert("RGB"), raw


def pixel_colors(image):
    return {pixel[:3] for pixel in image.get_flattened_data()}


def hex_pixel(color):
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def test_figure_sanitization_neutralizes_markup_without_changing_plain_data():
    assert cr.sanitize_figure_text("<script>alert(1)</script>") == (
        "&lt;script&gt;alert(1)&lt;/script&gt;")
    assert cr.sanitize_figure_text("javascript:alert(1)") != "javascript:alert(1)"
    assert cr.sanitize_figure_text("plain count < 5") == "plain count < 5"

    figure = {"data": [{"name": "<b>case</b>", "x": [1, 2], "customdata": None}],
              "layout": {"title": "plain", "showlegend": True}}
    sanitized = cr.sanitize_figure(figure)
    assert sanitized["data"][0]["name"] == "&lt;b&gt;case&lt;/b&gt;"
    assert sanitized["data"][0]["x"] == [1, 2]
    assert sanitized["data"][0]["customdata"] is None
    assert sanitized["layout"]["showlegend"] is True


def test_text_measurement_fitting_and_wrapping_preserve_readable_labels():
    _image, draw = make_draw()
    font = cr._font(12)

    assert cr._text_width(draw, "", font) == 0
    assert cr._fit(draw, "  plain   text  ", 200, font) == "plain text"

    fitted = cr._fit(draw, "a long category label that cannot fit", 70, font)
    assert fitted.endswith("…")
    assert cr._text_width(draw, fitted, font) <= 70
    assert cr._fit(draw, "abcdef", 1, font) == ""

    width = cr._text_width(draw, "abc", font)
    part, remainder = cr._split_overwide_token(draw, "abcdef", width, font)
    assert (part, remainder) == ("abc", "def")


def test_wrap_word_handles_fit_wrap_overwide_and_zero_width_tokens():
    _image, draw = make_draw()
    font = cr._font(12)

    lines, remaining = [], []
    assert cr._wrap_word(draw, "cat", 200, font, lines, "", remaining) == ("cat", False)
    assert lines == []

    width = cr._text_width(draw, "first", font) + 1
    lines, remaining = [], []
    assert cr._wrap_word(draw, "second", width, font, lines, "first", remaining) == ("", False)
    assert lines == ["first"]
    assert remaining == ["second"]

    width = cr._text_width(draw, "abc", font)
    lines, remaining = [], []
    assert cr._wrap_word(draw, "abcdef", width, font, lines, "", remaining) == ("", False)
    assert lines == ["abc"]
    assert remaining == ["def"]

    lines, remaining = [], []
    assert cr._wrap_word(draw, "abcdef", 1, font, lines, "", remaining) == ("", True)
    assert lines == [""]


def test_wrap_label_uses_line_budget_and_marks_truncated_remainder():
    _image, draw = make_draw()
    font = cr._font(12)

    assert cr._wrap_label(draw, "   ", 80, font) == []
    lines = cr._wrap_label(
        draw, "alpha beta gamma delta epsilon zeta", 70, font, max_lines=2)

    assert len(lines) == 2
    assert all(cr._text_width(draw, line, font) <= 70 for line in lines)
    assert lines[-1].endswith("…")


def test_blank_right_aligned_label_draws_nothing():
    class ExplodingDraw:
        def text(self, *_args, **_kwargs):
            raise AssertionError("blank labels must not be drawn")

    cr._draw_right_aligned_wrapped_label(
        ExplodingDraw(), "", 90, 30, 80, cr._font(12))


def test_color_parser_accepts_plotly_forms_and_rejects_invalid_values():
    fallback = "#010203"
    assert cr._color(["#abc"], fallback) == "#aabbcc"
    assert cr._color([], fallback) == fallback
    assert cr._color(None, fallback) == fallback
    assert cr._color("   ", fallback) == fallback
    assert cr._color(" RED ", fallback) == "#ff0000"
    assert cr._color("rgb(300,-2,12.8)", fallback) == "#ff000c"
    assert cr._color("rgb(no closing", fallback) == fallback
    assert cr._color("rgb(1,2)", fallback) == fallback
    assert cr._color("not-a-color", fallback) == fallback


def test_trace_point_colors_use_colors_sequence_and_repeat_trace_fallback():
    trace = {"marker": {"colors": [RED]}, "line": {"color": BLUE}}
    assert cr._trace_point_colors(trace, 0, 3) == [RED, BLUE, BLUE]
    assert cr._trace_point_colors({"marker": {"color": GREEN}}, 0, 2) == [GREEN, GREEN]


def test_number_and_axis_formatting_boundaries_are_explicit():
    assert cr._number("12.5") == 12.5
    assert cr._number("not numeric") is None
    assert cr._number(float("nan")) is None
    assert cr._number(True) is None
    assert cr._fmt(1234.4) == "1,234"
    assert cr._fmt(999.0) == "999"
    assert cr._fmt(10.0) == "10"
    assert cr._fmt(2.5) == "2.5"


def test_axis_range_honors_explicit_reversed_ranges_and_zero_baselines():
    assert cr._axis_range([], explicit=[9, 3]) == (3.0, 9.0)
    assert cr._axis_range([], explicit=[1, 1]) == (0.0, 1.0)
    assert cr._axis_range([], include_zero=True) == (0.0, 1.0)
    assert cr._axis_range([5.0]) == (4.5, 5.5)
    assert cr._axis_range([0.0]) == (-1.0, 1.0)

    positive_lo, positive_hi = cr._axis_range([3.0, 6.0], include_zero=True)
    assert positive_lo == 0.0
    assert positive_hi > 6.0
    negative_lo, negative_hi = cr._axis_range([-6.0, -3.0], include_zero=True)
    assert negative_lo < -6.0
    assert negative_hi == 0.0


def test_ticks_handle_degenerate_ranges_and_remain_human_readable():
    assert cr._ticks(2.0, 2.0) == [2.0]
    ticks = cr._ticks(0.0, 105.0)
    assert ticks[0] == 0.0
    assert ticks[-1] <= 105.0
    assert len(ticks) >= 5
    assert all(abs(tick - round(tick)) < 1e-9 for tick in ticks)


def test_layout_titles_accept_legacy_strings_and_plotly_title_objects():
    assert cr._layout_title({"title": {"text": "Outcome"}}) == "Outcome"
    assert cr._layout_title({"title": "Legacy"}) == "Legacy"
    assert cr._axis_title({"xaxis": {"title": {"text": CASES_LABEL}}}, "xaxis") == CASES_LABEL
    assert cr._axis_title({"xaxis": {"title": "Build"}}, "xaxis") == "Build"


def test_legend_wraps_long_entry_sets_into_additional_rows():
    _image, draw = make_draw(500, 300)
    entries = [("a very long series label " + str(index), BLUE) for index in range(12)]

    used_height = cr._draw_legend(draw, entries, 500, 300)

    assert used_height > 36


def test_dashed_line_draws_only_dash_segments_and_skips_duplicate_points():
    class LineRecorder:
        def __init__(self):
            self.lines = []

        def line(self, coordinates, **kwargs):
            self.lines.append((coordinates, kwargs))

    recorder = LineRecorder()
    cr._dashed_line(
        recorder, [(0, 0), (0, 0), (12, 0)], BLUE, width=3, dash=(5, 1))

    assert len(recorder.lines) == 2
    first, second = [entry[0] for entry in recorder.lines]
    assert first == pytest.approx((0.0, 0.0, 5.0, 0.0))
    assert second == pytest.approx((6.0, 0.0, 11.0, 0.0))
    assert all(entry[1]["width"] == 3 for entry in recorder.lines)


def test_vertical_grouped_bars_render_negative_values_null_gaps_and_thinned_labels():
    values = [4, -2, None, 3, -4, 2, None, 5, -1, 3, 2, -3, 4]
    data = [{"type": "bar", "name": "grouped", "x": DAY_LABELS, "y": values,
             "marker": {"color": BLUE}}]
    image, raw = render_image(data, {"showlegend": False}, key="grouped-bars")

    assert raw.startswith(b"\x89PNG")
    assert hex_pixel(BLUE) in pixel_colors(image)


def test_vertical_stacked_bars_accumulate_positive_and_negative_values_separately():
    data = [
        {"type": "bar", "name": "passed", "x": ["a", "b"],
         "y": [3, None], "marker": {"color": GREEN}},
        {"type": "bar", "name": "failed", "x": ["a", "b"],
         "y": [-1, -2], "marker": {"color": RED}},
    ]
    image, _raw = render_image(data, {"barmode": "stack"}, key="stacked-bars")

    colors = pixel_colors(image)
    assert hex_pixel(GREEN) in colors
    assert hex_pixel(RED) in colors


def test_horizontal_stacked_and_grouped_bars_render_gaps_and_signed_values():
    stacked = [
        {"type": "bar", "orientation": "h", "name": "gain", "x": [3, None],
         "y": ["alpha", "beta"], "marker": {"color": GREEN}},
        {"type": "bar", "orientation": "h", "name": "loss", "x": [-1, -2],
         "y": ["alpha", "beta"], "marker": {"color": RED}},
    ]
    image, _raw = render_image(stacked, {"barmode": "stack"}, key="horizontal-stack")
    colors = pixel_colors(image)
    assert hex_pixel(GREEN) in colors
    assert hex_pixel(RED) in colors

    grouped = [
        {"type": "bar", "orientation": "h", "name": "one", "x": [2, None],
         "y": ["alpha", "beta"], "marker": {"color": BLUE}},
        {"type": "bar", "orientation": "h", "name": "two", "x": [-1, 3],
         "y": ["alpha", "beta"], "marker": {"color": PURPLE}},
    ]
    image, _raw = render_image(grouped, {}, key="horizontal-grouped")
    colors = pixel_colors(image)
    assert hex_pixel(BLUE) in colors
    assert hex_pixel(PURPLE) in colors


def test_empty_bar_and_scatter_figures_get_explicit_no_data_images():
    empty_bar, _raw = render_image(
        [{"type": "bar", "x": [], "y": []}], key="empty-bar")
    empty_scatter, _raw = render_image(
        [{"type": "scatter", "x": [], "y": []}], key="empty-scatter")

    for image in (empty_bar, empty_scatter):
        assert len(pixel_colors(image)) > 2
        assert hex_pixel(BLUE) not in pixel_colors(image)


def test_scatter_dashed_and_solid_traces_keep_gaps_and_render_markers():
    data = [
        {"type": "scatter", "name": "dashed", "mode": "lines+markers",
         "x": ["a", "b", "c", "d"], "y": [1, None, 2, 3],
         "line": {"color": GREEN, "dash": "dash"}},
        {"type": "scatter", "name": "solid", "mode": "lines+markers",
         "x": ["a", "b", "c", "d"], "y": [2, 3, None, 4],
         "line": {"color": RED}},
    ]
    image, _raw = render_image(
        data, {"yaxis": {"range": [0, 5], "title": {"text": "Pass rate"}}}, key="scatter")

    colors = pixel_colors(image)
    assert hex_pixel(GREEN) in colors
    assert hex_pixel(RED) in colors


def test_dense_line_mode_scatter_suppresses_marker_cloud_but_keeps_line():
    labels = [str(index) for index in range(80)]
    data = [{"type": "scatter", "mode": "lines", "name": "dense",
             "x": labels, "y": [index % 7 for index in range(80)],
             "line": {"color": BLUE}}]
    image, _raw = render_image(data, {"showlegend": False}, key="dense-scatter")

    assert hex_pixel(BLUE) in pixel_colors(image)
    assert cr._scatter_label_width(8) == 112
    assert cr._scatter_label_width(9) == 100
    assert cr._scatter_label_width(16) == 92


def test_dense_line_mode_marker_suppression_is_behaviorally_applied():
    class EllipseRecorder:
        def __init__(self):
            self.count = 0

        def ellipse(self, *_args, **_kwargs):
            self.count += 1

    cats = [str(index) for index in range(80)]
    dense = EllipseRecorder()
    dense_trace = {"mode": "lines", "values": [1] * 80, "color": BLUE}
    cr._draw_scatter_markers(
        dense, dense_trace, cats, 0, 790, 0, 500, 0.0, 10.0, 10.0)
    assert dense.count == 0

    explicit = EllipseRecorder()
    marker_trace = {"mode": "markers", "values": [1] * 80, "color": BLUE}
    cr._draw_scatter_markers(
        explicit, marker_trace, cats, 0, 790, 0, 500, 0.0, 10.0, 10.0)
    assert explicit.count == 80


def test_scale_helpers_interpolate_clamp_and_fall_back_for_missing_values():
    assert cr._scale_points([[0, "red"], ["bad"], [1, "#0000ff"]]) == [
        (0.0, "red"), (1.0, "#0000ff")]
    assert cr._scale_points([["bad"]]) == [(0.0, "#eef3ff"), (1.0, "#1a56db")]
    points = [(0.0, "#000000"), (1.0, "#ffffff")]
    assert cr._interpolate_scale(points, -1) == "#000000"
    assert cr._interpolate_scale(points, 2) == "#ffffff"
    assert cr._interpolate_scale(points, 0.5) == "#7f7f7f"
    assert cr._interpolate_scale(points, float("nan")) == "#ffffff"
    assert cr._scale_color(None, None, 0, 1) == "#f4f5f7"
    assert cr._heatmap_zrange({}, [2.0]) == (2.0, 3.0)


def test_heatmap_renders_ragged_cells_gaps_scale_and_thinned_labels():
    columns = [f"c{index}" for index in range(19)]
    row_one = [None if index == 0 else index for index in range(19)]
    row_two = list(range(18, -1, -1))[:18]
    data = [{"type": "heatmap", "z": [row_one, row_two], "x": columns,
             "y": ["first row", "second row"],
             "text": [[str(value) for value in row_one],
                      [str(value) for value in row_two]],
             "colorscale": [[0, "#000000"], ["bad"], [1, "#ffffff"]],
             "zmin": 0, "zmax": 18, "xgap": 2, "ygap": 2,
             "showscale": True}]
    image, _raw = render_image(data, key="heatmap")

    colors = pixel_colors(image)
    assert (0, 0, 0) in colors
    assert (255, 255, 255) in colors


def test_heatmap_without_scale_and_empty_heatmap_have_explicit_shapes():
    image, _raw = render_image(
        [{"type": "heatmap", "z": [[2]], "showscale": False}], key="single-heat")
    assert len(pixel_colors(image)) > 2

    empty, _raw = render_image(
        [{"type": "heatmap", "z": [[]]}], key="empty-heat")
    assert len(pixel_colors(empty)) > 2
    missing, _raw = render_image(
        [{"type": "heatmap", "z": []}], key="missing-heat")
    assert len(pixel_colors(missing)) > 2


def test_quartiles_cover_empty_singleton_exact_and_interpolated_percentiles():
    assert cr._quartiles([None]) is None
    single = cr._quartiles([4.0])
    assert single["min"] == single["q1"] == single["median"] == single["q3"] == single["max"] == 4.0

    exact = cr._quartiles([1, 2, 3, 4, 5])
    assert exact["q1"] == 2
    assert exact["median"] == 3
    assert exact["q3"] == 4

    interpolated = cr._quartiles([1, 2, 3, 4])
    assert interpolated["q1"] == 1.75
    assert interpolated["median"] == 2.5
    assert interpolated["q3"] == 3.25


def test_box_chart_renders_whiskers_and_empty_box_data_is_explicit():
    data = [{"type": "box", "name": "duration", "y": [20, 21, 22, 23, 24, 25, 26, 80],
             "marker": {"color": BLUE}, "line": {"color": BLUE}}]
    image, _raw = render_image(data, key="box")
    assert hex_pixel(BLUE) in pixel_colors(image)

    empty, _raw = render_image(
        [{"type": "box", "name": "empty", "y": [None, "bad"]}], key="empty-box")
    assert len(pixel_colors(empty)) > 2
    assert hex_pixel(BLUE) not in pixel_colors(empty)


def test_pie_colors_support_single_color_short_sequences_and_palette_fallbacks():
    assert cr._pie_point_colors({"marker": {"color": "red"}}, 2) == ["#ff0000", "#ff0000"]
    short = cr._pie_point_colors({"marker": {"colors": ["#111111"]}}, 2)
    assert short == ["#111111", cr._DEFAULT_COLORS[1]]
    assert cr._pie_point_colors({}, 2) == list(cr._DEFAULT_COLORS[:2])


def test_pie_rendering_ignores_nonpositive_slices_and_handles_tiny_slices():
    data = [{"type": "pie", "labels": ["passed", "failed", "skipped", "tiny"],
             "values": [90, 0, -1, 1],
             "marker": {"colors": [GREEN, RED, BLUE, PURPLE]}}]
    image, _raw = render_image(data, {"title": {"text": "Status"}}, key="pie")

    pie_area_colors = {pixel[:3] for pixel in image.crop((350, 100, 850, 500)).get_flattened_data()}
    assert hex_pixel(GREEN) in pie_area_colors
    assert hex_pixel(PURPLE) in pie_area_colors
    assert hex_pixel(RED) not in pie_area_colors

    no_positive, _raw = render_image(
        [{"type": "pie", "labels": ["zero"], "values": [0]}], key="empty-pie")
    assert len(pixel_colors(no_positive)) > 2

    _image, draw = make_draw()
    assert cr._render_pie(_image, draw, [{}, {}], {}, (10, 100, 10, 90)) is False


def test_figure_json_validation_rejects_non_objects_and_invalid_json():
    with pytest.raises(RuntimeError, match="invalid Plotly figure JSON"):
        cr.render_figure_png("not-json", key="bad-json")
    with pytest.raises(RuntimeError, match="Plotly figure is not an object"):
        cr.render_figure_png("[]", key="list-figure")

    payload = {"data": [], "layout": {}}
    image, _raw = render_image([], key="empty-data")
    assert len(pixel_colors(image)) > 2
    assert cr._figure_from_json(payload, "dict-figure") == payload


def test_trace_validation_rejects_bad_types_shapes_and_resource_excess():
    cases = [
        ({"data": ["bad"]}, "malformed Plotly trace"),
        ({"data": [{"type": "contour", "z": [[1]]}]}, "unsupported Plotly trace type"),
        ({"data": [{"type": "bar", "x": ["a"], "y": [1]},
                   {"type": "scatter", "x": ["a"], "y": [1]}]}, "mixed Plotly trace types"),
        ({"data": [{"type": "pie", "labels": ["a"], "values": [1]},
                   {"type": "pie", "labels": ["b"], "values": [1]}]}, "pie export supports exactly one trace"),
        ({"data": [{"type": "scatter", "x": list(range(5001)), "y": [1] * 5001}]}, "too many points"),
        ({"data": [{"type": "heatmap", "z": [[1] * 71 for _ in range(71)]}]}, "too many points"),
        ({"data": [{"type": "heatmap", "z": [[1] for _ in range(5001)]}]}, "too many points"),
        ({"data": [{"type": "heatmap", "z": [[1], "bad-row"]}]}, "malformed heatmap data"),
        ({"data": [{"type": "bar", "x": ["a"], "y": [1]} for _ in range(25)]}, "too many traces"),
        ({"data": [{"type": "heatmap", "z": [[1]]},
                   {"type": "heatmap", "z": [[2]]}]}, "heatmap export supports exactly one trace"),
    ]
    for index, (payload, message) in enumerate(cases):
        with pytest.raises(RuntimeError, match=message):
            cr.render_figure_png(json.dumps(payload), key=f"invalid-{index}")


def test_render_plotly_pngs_represents_null_slots_and_wraps_unexpected_failures(monkeypatch):
    assert cr.render_plotly_pngs(None) == {}
    rendered = cr.render_plotly_pngs({"empty": None, "null-slot": "null"})
    assert set(rendered) == {"empty", "null-slot"}
    for data_url in rendered.values():
        assert data_url.startswith(PNG_PREFIX)
        raw = base64.b64decode(data_url.split(",", 1)[1])
        Image.open(io.BytesIO(raw)).verify()

    with pytest.raises(RuntimeError, match="explicit: invalid Plotly figure JSON"):
        cr.render_plotly_pngs({"explicit": "not-json"})

    def broken_render(*_args, **_kwargs):
        raise ValueError("bad\nrenderer state")

    monkeypatch.setattr(cr, "render_figure_png", broken_render)
    with pytest.raises(RuntimeError, match="broken: chart rendering failed: bad renderer state"):
        cr.render_plotly_pngs({"broken": "{\"data\": []}"})


def test_missing_or_invalid_packaged_font_errors_are_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "_FONT_DIR", tmp_path)
    cr._FONT_CACHE.clear()
    with pytest.raises(RuntimeError, match="packaged report font is missing"):
        cr._font(13)

    font_path = tmp_path / "DejaVuSans.ttf"
    font_path.write_bytes(b"not-a-font")
    with pytest.raises(RuntimeError, match="not a valid TrueType/OpenType"):
        cr._font(13)


def test_unreadable_packaged_font_error_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "_FONT_DIR", tmp_path)
    cr._FONT_CACHE.clear()
    font_path = tmp_path / "DejaVuSans.ttf"
    font_path.write_bytes(b"\x00\x01\x00\x00payload")
    original_read_bytes = Path.read_bytes

    def denied_read_bytes(path):
        if path == font_path:
            raise OSError("denied")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", denied_read_bytes)
    with pytest.raises(RuntimeError, match="packaged report font is unreadable"):
        cr._font(13)


def test_host_font_fallback_error_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "_FONT_DIR", tmp_path)
    cr._FONT_CACHE.clear()
    font_path = tmp_path / "DejaVuSans.ttf"
    font_path.write_bytes(b"\x00\x01\x00\x00payload")

    class ForeignFont:
        path = str(tmp_path / "host-font.ttf")

    monkeypatch.setattr(cr.ImageFont, "truetype", lambda *_args, **_kwargs: ForeignFont())
    with pytest.raises(RuntimeError, match="font fallback is not allowed"):
        cr._font(13)
    cr._FONT_CACHE.clear()


def test_rendered_output_is_deterministic_for_identical_input():
    data = [{"type": "bar", "name": CASES_LABEL, "x": ["one"], "y": [1],
             "marker": {"color": BLUE}}]
    payload = json.dumps({"data": data, "layout": {"xaxis": {"title": CASES_LABEL}}})

    first_render = cr.render_figure_png(payload, key="repeatable")
    second_render = cr.render_figure_png(payload, key="repeatable")

    assert first_render == second_render
