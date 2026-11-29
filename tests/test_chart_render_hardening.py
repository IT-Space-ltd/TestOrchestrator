"""Hardening tests for optional Kaleido/Chrome server-side chart rendering."""

import pytest

import testorchestrator.reporting.chart_render as chart_render
from testorchestrator.reporting.chart_render import (
    BLACKHOLE_PROXY,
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


class TestRenderKopts:
    def _capture(self, monkeypatch, tmp_path):
        captured = {}

        class FakeKaleido:
            @staticmethod
            def calc_fig_sync(figure, opts=None, kopts=None):
                captured["figure"] = figure
                captured["kopts"] = dict(kopts or {})
                return b"\x89PNG\r\n\x1a\nfakepng"

        monkeypatch.setitem(__import__("sys").modules, "kaleido", FakeKaleido)
        monkeypatch.setattr(chart_render, "rendering_status", lambda: {
            "kaleido_installed": True,
            "chrome": {"found": True, "path": "/opt/chrome/chrome", "version": "x"}})
        import json
        figures = {"outcomes": json.dumps({"data": [{"type": "bar", "x": ["a"], "y": [1]}]})}
        return captured, figures

    def test_blackhole_proxy_extensions_disabled_and_mathjax_off(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TO_REPORT_CHROME_ALLOW_ROOT", raising=False)
        monkeypatch.setenv("TO_REPORT_CHROME_ALLOW_ROOT", "1")
        captured, figures = self._capture(monkeypatch, tmp_path)
        chart_render.render_plotly_pngs(figures)
        kopts = captured["kopts"]
        assert kopts["proxy_server"] == BLACKHOLE_PROXY
        assert kopts["enable_extensions"] is False
        assert kopts["mathjax"] is False
        assert kopts["timeout"] == chart_render.RENDER_TIMEOUT_SECONDS

    def test_figure_is_sanitized_before_render(self, monkeypatch):
        monkeypatch.setenv("TO_REPORT_CHROME_ALLOW_ROOT", "1")
        captured, _ = self._capture(monkeypatch, None)
        import json
        evil = {"data": [{"type": "bar", "name": "<script>alert(1)</script>"}]}
        chart_render.render_plotly_pngs({"c": json.dumps(evil)})
        assert captured["figure"]["data"][0]["name"].startswith("&lt;script&gt;")

    def test_render_temp_dir_is_private_and_removed(self, monkeypatch):
        monkeypatch.setenv("TO_REPORT_CHROME_ALLOW_ROOT", "1")
        seen = {}

        class FakeKaleido:
            @staticmethod
            def calc_fig_sync(figure, opts=None, kopts=None):
                import os
                seen["tmp"] = kopts["tmp_dir"]
                seen["mode"] = oct(os.stat(kopts["tmp_dir"]).st_mode & 0o777)
                seen["existed"] = os.path.isdir(kopts["tmp_dir"])
                return b"\x89PNG\r\n\x1a\nfakepng"

        monkeypatch.setitem(__import__("sys").modules, "kaleido", FakeKaleido)
        monkeypatch.setattr(chart_render, "rendering_status", lambda: {
            "kaleido_installed": True,
            "chrome": {"found": True, "path": "/opt/chrome/chrome", "version": "x"}})
        import json, os
        chart_render.render_plotly_pngs({"c": json.dumps({"data": []})})
        assert seen["existed"] is True
        assert seen["mode"] == "0o700"
        assert not os.path.exists(seen["tmp"]), "render temp dir must be removed afterwards"

    @pytest.mark.skipif(not hasattr(__import__("os"), "geteuid"), reason="posix-only check")
    def test_root_rendering_refused_without_override(self, monkeypatch):
        import os
        if os.geteuid() != 0:
            monkeypatch.setattr(os, "geteuid", lambda: 0)
        monkeypatch.delenv("TO_REPORT_CHROME_ALLOW_ROOT", raising=False)
        monkeypatch.setattr(chart_render, "rendering_status", lambda: {
            "kaleido_installed": True,
            "chrome": {"found": True, "path": "/opt/chrome/chrome", "version": "x"}})
        monkeypatch.setitem(__import__("sys").modules, "kaleido", object())
        import json
        with pytest.raises(RuntimeError, match="root"):
            chart_render.render_plotly_pngs({"c": json.dumps({"data": []})})

    def test_sandbox_opt_in_only(self, monkeypatch):
        monkeypatch.setenv("TO_REPORT_CHROME_ALLOW_ROOT", "1")
        monkeypatch.delenv("TO_REPORT_CHROME_SANDBOX", raising=False)
        captured, figures = self._capture(monkeypatch, None)
        chart_render.render_plotly_pngs(figures)
        assert "enable_sandbox" not in captured["kopts"]
        monkeypatch.setenv("TO_REPORT_CHROME_SANDBOX", "1")
        chart_render.render_plotly_pngs(figures)
        assert captured["kopts"]["enable_sandbox"] is True
