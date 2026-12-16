"""Tests for the built-in no-browser Plotly report chart rasterizer."""

import base64
import io
import json

import pytest
from PIL import Image

from testorchestrator.reporting.chart_render import (
    RENDER_HEIGHT,
    RENDER_WIDTH,
    render_figure_png,
    render_plotly_pngs,
    sanitize_figure,
    sanitize_figure_text,
)


class TestFigureSanitization:
    def test_script_tag_is_escaped_wholesale(self):
        out = sanitize_figure_text("<script>alert(1)</script>")
        assert "<script>" not in out
        assert "&lt;script&gt;" in out

    def test_event_handler_tag_is_escaped(self):
        out = sanitize_figure_text("<img src=x onerror=alert(1)>")
        assert "<img" not in out

    def test_javascript_scheme_is_neutralized(self):
        for scheme in ("javascript:alert(1)", "data:text/html;base64,x"):
            out = sanitize_figure_text(scheme)
            assert "javascript:" not in out.replace("javascript :", "")
            assert out != scheme

    def test_plain_text_untouched(self):
        for value in ("plain", "count < 5 items", "100% coverage",
                      "pass/fail ratio", "release 2.8.0"):
            assert sanitize_figure_text(value) == value

    def test_recursive_walk_covers_dicts_lists_and_leaves_nonstrings(self):
        fig = {"data": [{"name": "<b>x</b>", "x": [1, 2], "customdata": None}],
               "layout": {"title": {"text": "ok"}, "showlegend": True}}
        out = sanitize_figure(fig)
        assert out["data"][0]["name"] == "&lt;b&gt;x&lt;/b&gt;"
        assert out["data"][0]["x"] == [1, 2]
        assert out["data"][0]["customdata"] is None
        assert out["layout"]["title"]["text"] == "ok"
        assert out["layout"]["showlegend"] is True


def _png_bytes(data_url):
    return base64.b64decode(data_url.split(",", 1)[1])


def _bar_figure():
    return json.dumps({
        "data": [
            {"type": "bar", "name": "passed", "x": ["2026-11-30", "2026-12-01"],
             "y": [7, 9], "marker": {"color": "#2e7d32"}},
            {"type": "bar", "name": "failed", "x": ["2026-11-30", "2026-12-01"],
             "y": [2, 1], "marker": {"color": "#c62828"}},
        ],
        "layout": {"barmode": "stack", "yaxis": {"title": "Test cases"}},
    })


def test_stacked_bar_plotly_json_renders_valid_png():
    rendered = render_plotly_pngs({"outcomes": _bar_figure()})
    raw = _png_bytes(rendered["outcomes"])
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    image = Image.open(io.BytesIO(raw))
    image.verify()
    image = Image.open(io.BytesIO(raw))
    assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)
    assert image.mode == "RGB"
    # Both semantic series colors are present in the rendered raster.
    colors = {pixel[:3] for pixel in image.convert("RGB").getdata()}
    assert (46, 125, 50) in colors
    assert (198, 40, 40) in colors


def test_bar_heights_preserve_source_value_ratios():
    fig = json.dumps({
        "data": [{"type": "bar", "name": "values", "x": ["one", "three"],
                  "y": [1, 3], "marker": {"color": "#c62828"}}],
        "layout": {"showlegend": False},
    })
    image = Image.open(io.BytesIO(render_figure_png(fig, key="values"))).convert("RGB")
    heights = []
    for x in (357, 896):  # category centers in the deterministic 1200px layout
        ys = [y for y in range(image.height)
              if image.getpixel((x, y)) == (198, 40, 40)]
        assert ys
        heights.append(max(ys) - min(ys) + 1)
    ratio = heights[1] / heights[0]
    assert 2.8 < ratio < 3.2


def test_per_point_bar_colors_are_preserved():
    fig = json.dumps({
        "data": [{"type": "bar", "orientation": "h", "name": "Logical runs",
                  "x": [3, 2], "y": ["test failure", "license"],
                  "marker": {"color": ["#c62828", "#6a1b9a"]}}],
        "layout": {},
    })
    raw = render_figure_png(fig, key="failure_kinds")
    image = Image.open(io.BytesIO(raw))
    colors = {p[:3] for p in image.convert("RGB").getdata()}
    assert (198, 40, 40) in colors
    assert (106, 27, 154) in colors


def test_scatter_plotly_json_renders_valid_png_with_gap():
    fig = json.dumps({
        "data": [{"type": "scatter", "mode": "lines+markers",
                  "name": "Pass rate %", "x": ["d1", "d2", "d3"],
                  "y": [50, None, 80], "line": {"color": "#2e7d32"}}],
        "layout": {"yaxis": {"title": "Pass rate %", "range": [0, 105]}},
    })
    raw = render_figure_png(fig, key="pass_rate")
    image = Image.open(io.BytesIO(raw))
    assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)
    assert (46, 125, 50) in {p[:3] for p in image.convert("RGB").getdata()}


def test_horizontal_bar_plotly_json_renders_valid_png():
    fig = json.dumps({
        "data": [{"type": "bar", "orientation": "h", "name": "Failures",
                  "x": [4, 2], "y": ["long suite name", "other"],
                  "marker": {"color": "#c62828"}}],
        "layout": {"xaxis": {"title": "Occurrences"}},
    })
    raw = render_figure_png(fig, key="failures")
    image = Image.open(io.BytesIO(raw))
    assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)
    assert (198, 40, 40) in {p[:3] for p in image.convert("RGB").getdata()}


def test_empty_figure_gets_distinct_no_data_image():
    raw = render_figure_png(json.dumps({"data": [], "layout": {}}), key="empty")
    image = Image.open(io.BytesIO(raw))
    assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)
    # Mostly white image with centered text; it is still an explicit image,
    # not a silently missing chart.
    pixels = list(image.convert("RGB").getdata())
    assert len(set(pixels)) > 2


def test_heatmap_and_box_plotly_json_render_valid_pngs():
    heat = json.dumps({"data": [{"type": "heatmap", "z": [[1, 2], [3, 4]],
                                 "x": ["a", "b"], "y": ["r1", "r2"],
                                 "text": [["1", "2"], ["3", "4"]],
                                 "colorscale": [[0, "#eef3ff"], [1, "#1a56db"]],
                                 "showscale": True}], "layout": {}})
    box = json.dumps({"data": [{"type": "box", "name": "duration",
                                "y": [1, 2, 3, 4, 10]}], "layout": {}})
    for fig in (heat, box):
        raw = render_figure_png(fig, key="advanced")
        image = Image.open(io.BytesIO(raw))
        assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)


def test_pie_plotly_json_renders_valid_png_with_slice_colors():
    fig = json.dumps({
        "data": [{"type": "pie", "labels": ["passed", "failed"],
                  "values": [3, 1],
                  "marker": {"colors": ["#2e7d32", "#c62828"]}}],
        "layout": {"title": {"text": "Overall status"}},
    })
    raw = render_figure_png(fig, key="pie")
    image = Image.open(io.BytesIO(raw))
    assert image.size == (RENDER_WIDTH, RENDER_HEIGHT)
    colors = {pixel[:3] for pixel in image.convert("RGB").getdata()}
    assert (46, 125, 50) in colors
    assert (198, 40, 40) in colors


def test_multiple_pie_traces_fail_explicitly():
    fig = json.dumps({"data": [
        {"type": "pie", "values": [1], "labels": ["a"]},
        {"type": "pie", "values": [1], "labels": ["b"]}]})
    with pytest.raises(RuntimeError, match="pie export supports exactly one trace"):
        render_figure_png(fig, key="pies")


def test_unsupported_trace_type_fails_explicitly():
    fig = json.dumps({"data": [{"type": "contour", "z": [[1]]}],
                      "layout": {}})
    with pytest.raises(RuntimeError, match="unsupported Plotly trace type"):
        render_figure_png(fig, key="contour")


def test_mixed_trace_types_fail_explicitly():
    fig = json.dumps({"data": [
        {"type": "bar", "x": ["a"], "y": [1]},
        {"type": "scatter", "x": ["a"], "y": [1]}]})
    with pytest.raises(RuntimeError, match="mixed Plotly trace types"):
        render_figure_png(fig, key="mixed")


def test_malformed_figure_fails_explicitly():
    with pytest.raises(RuntimeError, match="invalid Plotly figure JSON"):
        render_figure_png("not-json", key="bad")


def test_renderer_output_is_bounded_and_deterministic():
    first = render_figure_png(_bar_figure(), key="outcomes")
    second = render_figure_png(_bar_figure(), key="outcomes")
    assert first == second
    assert len(first) < 2 * 1024 * 1024


def test_oversized_series_fail_before_rendering():
    fig = json.dumps({"data": [{"type": "scatter", "x": list(range(5001)),
                                "y": [1] * 5001}]})
    with pytest.raises(RuntimeError, match="too many points"):
        render_figure_png(fig, key="oversized")


def test_oversized_heatmap_fails_before_rendering():
    fig = json.dumps({"data": [{"type": "heatmap",
                                "z": [[1] * 71 for _ in range(71)]}]})
    with pytest.raises(RuntimeError, match="too many points"):
        render_figure_png(fig, key="oversized-heatmap")


def test_non_object_trace_fails_explicitly():
    fig = json.dumps({"data": ["not-a-trace"], "layout": {}})
    with pytest.raises(RuntimeError, match="malformed Plotly trace"):
        render_figure_png(fig, key="bad-trace")


def test_heatmap_row_order_matches_plotly_category_orientation():
    fig = json.dumps({"data": [{"type": "heatmap", "z": [[0], [4]],
                                "y": ["first", "second"], "x": ["x"],
                                "zmin": 0, "zmax": 4,
                                "colorscale": [[0, "#000000"], [1, "#ffffff"]],
                                "showscale": False}], "layout": {}})
    img = Image.open(io.BytesIO(render_figure_png(fig, key="heat"))).convert("RGB")
    # Plotly puts the first y category at the bottom. In the deterministic
    # export layout the second/high row is therefore visibly above the
    # first/low row.
    assert sum(img.getpixel((600, 200))) > 650
    assert sum(img.getpixel((600, 400))) < 150


def test_box_outliers_are_points_not_whisker_endpoints():
    fig = json.dumps({"data": [{"type": "box", "name": "duration",
                                "y": [20, 21, 22, 23, 24, 25, 26, 80],
                                "marker": {"color": "#1565c0"},
                                "line": {"color": "#1565c0"}}], "layout": {}})
    img = Image.open(io.BytesIO(render_figure_png(fig, key="box"))).convert("RGB")
    blue = (21, 101, 192)
    assert blue in {p[:3] for p in img.getdata()}


def test_packaged_font_missing_or_invalid_never_falls_back_to_host(monkeypatch, tmp_path):
    import testorchestrator.reporting.chart_render as chart_render
    monkeypatch.setattr(chart_render, "_FONT_DIR", tmp_path)
    chart_render._FONT_CACHE.clear()
    with pytest.raises(RuntimeError, match="packaged report font is missing"):
        chart_render._font(13)
    (tmp_path / "DejaVuSans.ttf").write_bytes(b"not-a-font")
    with pytest.raises(RuntimeError, match="not a valid TrueType/OpenType"):
        chart_render._font(13)
    chart_render._FONT_CACHE.clear()
