import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


class SyncTests(unittest.TestCase):
    def test_load_api_key_handles_quotes_comments_and_env(self):
        from sync import load_api_key

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('# comment\nAA_API_KEY="aa_double_quoted"\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "aa_double_quoted")

            env_file.write_text("AA_API_KEY='aa_single_quoted'  \n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "aa_single_quoted")

            with patch.dict(os.environ, {"AA_API_KEY": "aa_from_environ"}, clear=True):
                self.assertEqual(load_api_key(env_file), "aa_from_environ")

            env_file.write_text("OTHER=123\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises((SystemExit, ValueError)):
                    load_api_key(env_file)

    def test_load_api_key_handles_quoted_values_with_inline_comments(self):
        from sync import load_api_key

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('AA_API_KEY="aa_inline_dq" # comment\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "aa_inline_dq")

            env_file.write_text("AA_API_KEY='aa_inline_sq' # comment\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "aa_inline_sq")

    def test_sync_merges_pages_dedups_and_writes_atomically(self):
        from sync import sync_language_models

        pages = {
            1: (
                {
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "pagination": {"page": 1, "page_size": 2, "total_pages": 2, "has_more": True},
                    "data": [{"id": "m1", "name": "Model 1"}, {"id": "m2", "name": "Model 2"}],
                },
                {"X-RateLimit-Remaining": "90", "X-RateLimit-Reset": "1795615138"},
            ),
            2: (
                {
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "pagination": {"page": 2, "page_size": 2, "total_pages": 2, "has_more": False},
                    "data": [{"id": "m2", "name": "Model 2"}, {"id": "m3", "name": "Model 3"}],
                },
                {"X-RateLimit-Remaining": "89", "X-RateLimit-Reset": "1795615138"},
            ),
        }

        def fake_fetch(api_key: str, page: int):
            self.assertEqual(api_key, "aa_key")
            return pages[page]

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "data" / "language_models.json"
            result = sync_language_models("aa_key", out_path=out, fetch_fn=fake_fetch)
            self.assertEqual(result["count"], 3)
            self.assertEqual([m["id"] for m in result["data"]], ["m1", "m2", "m3"])
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved["tier"], "free")
            self.assertEqual(saved["intelligence_index_version"], 5)
            self.assertEqual(saved["count"], 3)
            self.assertIn("synced_at", saved)
            self.assertFalse(out.with_suffix(".tmp").exists())

    def test_sync_preserves_existing_cache_on_page2_error(self):
        from sync import sync_language_models

        def failing_fetch(api_key: str, page: int):
            if page == 1:
                return (
                    {
                        "tier": "free",
                        "intelligence_index_version": 5,
                        "pagination": {"page": 1, "page_size": 1, "total_pages": 2, "has_more": True},
                        "data": [{"id": "m1", "name": "Model 1"}],
                    },
                    {},
                )
            raise RuntimeError("API error 429")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "language_models.json"
            original = '{"tier":"free","count":1,"data":[{"id":"old"}]}'
            out.write_text(original, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                sync_language_models("aa_key", out_path=out, fetch_fn=failing_fetch)
            self.assertEqual(out.read_text(encoding="utf-8"), original)

    def test_fetch_page_raises_clear_error_on_429_with_retry_after(self):
        from sync import fetch_page

        def fake_opener(req, timeout=20):
            raise urllib.error.HTTPError(
                req.full_url,
                429,
                "Too Many Requests",
                hdrs={"Retry-After": "3600"},
                fp=io.BytesIO(b'{"error":"rate limit"}'),
            )

        with self.assertRaises(RuntimeError) as ctx:
            fetch_page("aa_key", 1, opener=fake_opener)
        self.assertIn("429", str(ctx.exception))
        self.assertIn("3600", str(ctx.exception))

    def test_sync_raises_when_has_more_exceeds_max_pages_and_preserves_cache(self):
        from sync import sync_language_models

        def infinite_fetch(api_key: str, page: int):
            return (
                {
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "pagination": {"page": page, "page_size": 1, "total_pages": 1, "has_more": True},
                    "data": [{"id": f"m{page}", "name": f"Model {page}"}],
                },
                {},
            )

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "language_models.json"
            original = '{"tier":"free","count":1,"data":[{"id":"old"}]}'
            out.write_text(original, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                sync_language_models("aa_key", out_path=out, fetch_fn=infinite_fetch)
            self.assertEqual(out.read_text(encoding="utf-8"), original)


class ChartTests(unittest.TestCase):
    def _sample_models(self):
        return [
            {
                "id": "zero-model",
                "name": "Zero Cost Model",
                "slug": "zero-cost-model",
                "release_date": None,
                "model_creator": None,
                "evaluations": {
                    "artificial_analysis_intelligence_index": 20.0,
                    "artificial_analysis_finance_and_accounting_index": None,
                    "artificial_analysis_strategy_and_ops_index": None,
                    "artificial_analysis_legal_index": None,
                    "artificial_analysis_healthcare_and_medical_index": None,
                    "artificial_analysis_engineering_index": None,
                    "artificial_analysis_economics_index": None,
                },
                "artificial_analysis_intelligence_index_cost": {
                    "total_cost": 0,
                    "cost_per_task": {"total_cost": 0},
                },
                "pricing": {
                    "price_1m_input_tokens": 0,
                    "price_1m_output_tokens": 0,
                    "price_1m_cache_hit_tokens": 0,
                    "price_1m_cache_write_tokens": None,
                },
                "performance_v3": None,
            },
            {
                "id": "paid-model",
                "name": "Paid Model",
                "slug": "paid-model",
                "release_date": "2026-09-28",
                "model_creator": {"id": "c1", "name": "Acme"},
                "evaluations": {
                    "artificial_analysis_intelligence_index": 35.0,
                    "artificial_analysis_finance_and_accounting_index": 40.0,
                    "artificial_analysis_strategy_and_ops_index": 42.0,
                    "artificial_analysis_legal_index": 38.0,
                    "artificial_analysis_healthcare_and_medical_index": 36.0,
                    "artificial_analysis_engineering_index": 44.0,
                    "artificial_analysis_economics_index": 39.0,
                },
                "artificial_analysis_intelligence_index_cost": {
                    "total_cost": 500.0,
                    "cost_per_task": {"total_cost": 1.25},
                },
                "pricing": {
                    "price_1m_input_tokens": 2.0,
                    "price_1m_output_tokens": 10.0,
                    "price_1m_cache_hit_tokens": 0.5,
                    "price_1m_cache_write_tokens": 2.5,
                },
                "performance_v3": {
                    "mean_output_tokens_per_second": 90.0,
                    "mean_time_to_first_token_seconds": 1.5,
                    "mean_time_to_first_answer_token_seconds": 6.5,
                },
                "performance": {
                    "median_end_to_end_response_time_seconds": 12.5,
                },
            },
        ]

    def test_extract_chart_rows_handles_nulls_and_zero_cost(self):
        from build_charts import extract_chart_rows

        rows = extract_chart_rows(self._sample_models())
        self.assertEqual(len(rows), 2)

        zero = rows[0]
        self.assertEqual(zero["creator"], "Unknown")
        self.assertIsNone(zero["release_date"])
        self.assertEqual(zero["cost_per_task"], 0)
        self.assertEqual(zero["blended_price_3_to_1"], 0)
        self.assertIsNone(zero["cache_discount_pct"])
        self.assertIsNone(zero["output_tps"])
        self.assertIsNone(zero["ttft_s"])
        self.assertIsNone(zero["ttfat_s"])
        self.assertIsNone(zero["thinking_wait_s"])

        paid = rows[1]
        self.assertEqual(paid["creator"], "Acme")
        self.assertEqual(paid["blended_price_3_to_1"], 4.0)
        self.assertEqual(paid["thinking_wait_s"], 5.0)
        self.assertEqual(paid["cache_discount_pct"], 75.0)

    def test_compute_pareto_frontier_minimizes_x_maximizes_y_with_ties(self):
        from build_charts import compute_pareto_frontier

        pts = [
            {"name": "null-x", "x": None, "y": 99},
            {"name": "neg-x", "x": -1.0, "y": 99},
            {"name": "free", "x": 0.0, "y": 15.0},
            {"name": "tie-low", "x": 1.0, "y": 20.0},
            {"name": "tie-high", "x": 1.0, "y": 30.0},
            {"name": "dominated", "x": 2.0, "y": 25.0},
            {"name": "best", "x": 2.0, "y": 40.0},
        ]
        frontier = compute_pareto_frontier(pts, "x", "y")
        self.assertEqual([p["name"] for p in frontier], ["free", "tie-high", "best"])

    def test_render_html_emits_six_charts_and_attribution(self):
        from build_charts import render_html

        payload = {
            "synced_at": "2026-11-24T15:00:00+00:00",
            "tier": "free",
            "intelligence_index_version": 5,
            "count": 2,
            "data": self._sample_models(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dist" / "charts.html"
            written = render_html(payload, out_path=out)
            self.assertEqual(written, out)
            html = out.read_text(encoding="utf-8")
            self.assertIn("plotly-2.35.2.min.js", html)
            self.assertIn("https://artificialanalysis.ai/", html)
            for chart_id in (
                "chart-cost",
                "chart-cost-time",
                "chart-wait",
                "chart-blended",
                "chart-capabilities",
                "chart-timeline",
                "chart-latency-cache",
            ):
                self.assertIn(chart_id, html)

    def _run_chart_js(
        self,
        models,
        *,
        scale="log",
        include_zero=True,
        label_mode="auto",
        search_filter="",
        wait_metric="ttfat_s",
        min_ii="0",
        color_mode="speed",
        theme="dark",
        preset="__NONE__",
        exclude_models="",
        trigger_reset=False,
        show_family_lines=False,
    ):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        payload = {
            "synced_at": "2026-11-24T15:00:00+00:00",
            "tier": "free",
            "intelligence_index_version": 5,
            "count": len(models),
            "data": models,
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(payload, out_path=out)
            html = out.read_text(encoding="utf-8")
        data_json = re.search(
            r'<script id="aa-data" type="application/json">(.*?)</script>',
            html,
            re.S,
        ).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        harness = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }}
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
els["creator-filter"] = mkEl("creator-filter");
els["creator-filter"].value = "__ALL__";
els["date-filter"] = mkEl("date-filter");
els["scale-filter"] = mkEl("scale-filter");
els["scale-filter"].value = {json.dumps(scale)};
els["zero-filter"] = mkEl("zero-filter");
els["zero-filter"].checked = {json.dumps(include_zero)};
els["label-mode"] = mkEl("label-mode");
els["label-mode"].value = {json.dumps(label_mode)};
els["search-filter"] = mkEl("search-filter");
els["search-filter"].value = {json.dumps(search_filter)};
els["wait-metric"] = mkEl("wait-metric");
els["wait-metric"].value = {json.dumps(wait_metric)};
els["min-ii-filter"] = mkEl("min-ii-filter");
els["min-ii-filter"].value = {json.dumps(min_ii)};
els["color-mode"] = mkEl("color-mode");
els["color-mode"].value = {json.dumps(color_mode)};
els["theme-toggle"] = mkEl("theme-toggle");
els["theme-toggle"].value = {json.dumps(theme)};
els["preset-filter"] = mkEl("preset-filter");
els["preset-filter"].value = {json.dumps(preset)};
els["exclude-models"] = mkEl("exclude-models");
els["exclude-models"].value = {json.dumps(exclude_models)};
els["show-family-lines"] = mkEl("show-family-lines");
els["show-family-lines"].checked = {json.dumps(show_family_lines)};
const PLOTS = {{}};
const docAttrs = {{}};
global.document = {{
  documentElement: {{ setAttribute(k, v) {{ docAttrs[k] = v; }} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement() {{ return {{ value: "", textContent: "", listeners: {{}}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
}};
global.Plotly = {{
  newPlot(id, traces, layout) {{
    if (els[id]) els[id].listeners = {{}};
    PLOTS[id] = {{ traces, layout }};
  }},
  restyle() {{}},
}};
{js}
if ({json.dumps(trigger_reset)} && els["reset-filters"].listeners.click) {{
  for (const fn of els["reset-filters"].listeners.click) fn();
}}
console.log(JSON.stringify({{
  plots: PLOTS,
  doc_attrs: docAttrs,
  color_mode_val: els["color-mode"].value,
  family_lines_checked: els["show-family-lines"].checked,
  preset_val: els["preset-filter"].value,
  exclude_models_val: els["exclude-models"].value,
  "preset-filter": Boolean(els["preset-filter"]),
  summary_meta: els["summary-meta"].textContent,
  notes: {{
    cost: els["note-cost"].textContent,
    wait: els["note-wait"].textContent,
    blended: els["note-blended"].textContent
  }}
}}));
"""
        proc = subprocess.run(["node"], input=harness, capture_output=True, text=True, check=True)
        return json.loads(proc.stdout)

    def test_zero_cost_models_plotted_on_log_scale_and_toggled_by_checkbox(self):
        models = self._sample_models()
        # Give zero-model performance_v3 so it appears in all charts when enabled
        models[0]["performance_v3"] = {
            "mean_output_tokens_per_second": 50.0,
            "mean_time_to_first_token_seconds": 1.0,
            "mean_time_to_first_answer_token_seconds": 1.0,
        }
        res_on = self._run_chart_js(models, scale="log", include_zero=True)
        cost_traces_on = res_on["plots"]["chart-cost"]["traces"]
        zero_trace = [t for t in cost_traces_on if "$0" in t.get("name", "")]
        self.assertEqual(len(zero_trace), 1)
        self.assertEqual(len(zero_trace[0]["x"]), 1)
        self.assertGreater(zero_trace[0]["x"][0], 0)
        # Paid model (II 35, cost 1.25) AND zero model (II 20, cost 0) should both be on Pareto
        pareto = [t for t in cost_traces_on if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto["y"], [20.0, 35.0])

        res_off = self._run_chart_js(models, scale="log", include_zero=False)
        cost_traces_off = res_off["plots"]["chart-cost"]["traces"]
        self.assertEqual([t for t in cost_traces_off if "$0" in t.get("name", "")], [])
        pareto_off = [t for t in cost_traces_off if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto_off["y"], [35.0])
        # chart-wait uses TTFAT (seconds), not USD cost, so includeZero=False must keep zero-cost model
        wait_models = [t for t in res_off["plots"]["chart-wait"]["traces"] if t.get("name") == "Models"][0]["y"]
        self.assertEqual(sorted(wait_models), [20.0, 35.0])

    def test_chart6_sorts_by_thinking_wait_not_total_ttfat(self):
        models = [
            {
                "id": "pure-ttft",
                "name": "Pure TTFT Slow",
                "slug": "pure-ttft",
                "release_date": "2026-09-01",
                "model_creator": {"id": "c1", "name": "Acme"},
                "evaluations": {"artificial_analysis_intelligence_index": 30.0},
                "artificial_analysis_intelligence_index_cost": None,
                "pricing": {},
                "performance_v3": {
                    "mean_output_tokens_per_second": 50.0,
                    "mean_time_to_first_token_seconds": 100.0,
                    "mean_time_to_first_answer_token_seconds": 100.0,
                },
            },
            {
                "id": "thinker",
                "name": "Heavy Thinker",
                "slug": "thinker",
                "release_date": "2026-09-01",
                "model_creator": {"id": "c1", "name": "Acme"},
                "evaluations": {"artificial_analysis_intelligence_index": 32.0},
                "artificial_analysis_intelligence_index_cost": None,
                "pricing": {},
                "performance_v3": {
                    "mean_output_tokens_per_second": 50.0,
                    "mean_time_to_first_token_seconds": 2.0,
                    "mean_time_to_first_answer_token_seconds": 42.0,
                },
            },
        ]
        res = self._run_chart_js(models)
        traces = res["plots"]["chart-latency-cache"]["traces"]
        think_trace = [t for t in traces if "Thinking Wait" in t.get("name", "")][0]
        # Topmost bar (last element because reversed for horizontal Plotly bar) must be Heavy Thinker
        self.assertEqual(think_trace["y"][-1], "Heavy Thinker")

    def test_timeline_frontier_is_deterministic_on_same_date_and_extends_to_latest(self):
        m_low = {
            "id": "m-low",
            "name": "SameDay Low",
            "slug": "m-low",
            "release_date": "2026-09-01",
            "model_creator": {"id": "c1", "name": "Acme"},
            "evaluations": {"artificial_analysis_intelligence_index": 10.0},
            "artificial_analysis_intelligence_index_cost": None,
            "pricing": {},
            "performance_v3": None,
        }
        m_high = {
            "id": "m-high",
            "name": "SameDay High",
            "slug": "m-high",
            "release_date": "2026-09-01",
            "model_creator": {"id": "c1", "name": "Acme"},
            "evaluations": {"artificial_analysis_intelligence_index": 25.0},
            "artificial_analysis_intelligence_index_cost": None,
            "pricing": {},
            "performance_v3": None,
        }
        m_later_lower = {
            "id": "m-later",
            "name": "Later Lower",
            "slug": "m-later",
            "release_date": "2026-10-01",
            "model_creator": {"id": "c1", "name": "Acme"},
            "evaluations": {"artificial_analysis_intelligence_index": 18.0},
            "artificial_analysis_intelligence_index_cost": None,
            "pricing": {},
            "performance_v3": None,
        }
        res_a = self._run_chart_js([m_low, m_high, m_later_lower])
        res_b = self._run_chart_js([m_high, m_low, m_later_lower])
        f_a = [t for t in res_a["plots"]["chart-timeline"]["traces"] if "Frontier" in t.get("name", "")][0]
        f_b = [t for t in res_b["plots"]["chart-timeline"]["traces"] if "Frontier" in t.get("name", "")][0]
        self.assertEqual(f_a["x"], f_b["x"])
        self.assertEqual(f_a["y"], f_b["y"])
        self.assertEqual(f_a["x"], ["2026-09-01", "2026-10-01"])
        self.assertEqual(f_a["y"], [25.0, 25.0])

    def test_null_output_tps_split_and_plasma_markers(self):
        models = self._sample_models()
        # Add a paid model with null performance_v3 (so output_tps is null, cost_per_task is > 0)
        no_speed = {
            "id": "no-speed",
            "name": "No Speed Model",
            "slug": "no-speed",
            "release_date": "2026-09-15",
            "model_creator": {"id": "c1", "name": "Acme"},
            "evaluations": {"artificial_analysis_intelligence_index": 28.0},
            "artificial_analysis_intelligence_index_cost": {
                "total_cost": 100.0,
                "cost_per_task": {"total_cost": 0.5},
            },
            "pricing": {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0},
            "performance_v3": None,
        }
        res = self._run_chart_js(models + [no_speed])
        traces = res["plots"]["chart-cost"]["traces"]
        main_trace = [t for t in traces if t.get("name") == "Models"][0]
        self.assertEqual(
            main_trace["marker"]["colorscale"],
            [[0, "#0d0887"], [0.25, "#7e03a8"], [0.5, "#cc4778"], [0.75, "#f89540"], [1, "#f0f921"]],
        )
        self.assertEqual(main_trace["marker"]["size"], 10)
        self.assertAlmostEqual(main_trace["marker"]["opacity"], 0.86)
        self.assertEqual(main_trace["marker"]["line"]["color"], "rgba(226, 232, 240, 0.45)")
        self.assertNotIn(None, main_trace["marker"]["color"])

        no_speed_trace = [t for t in traces if t.get("name") == "No speed data"]
        self.assertEqual(len(no_speed_trace), 1)
        self.assertEqual(no_speed_trace[0]["x"], [0.5])
        self.assertEqual(no_speed_trace[0]["y"], [28.0])

    def test_label_mode_select(self):
        models = self._sample_models()
        res_auto = self._run_chart_js(models, label_mode="auto")
        cost_auto = res_auto["plots"]["chart-cost"]
        anns_auto = [a for a in cost_auto["layout"].get("annotations", []) if a.get("showarrow") is True]
        pareto_auto = [t for t in cost_auto["traces"] if "Pareto" in t.get("name", "")][0]
        self.assertTrue(len(anns_auto) >= 1)
        self.assertEqual(pareto_auto["mode"], "lines")

        res_pareto = self._run_chart_js(models, label_mode="pareto")
        pareto_on = [t for t in res_pareto["plots"]["chart-cost"]["traces"] if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto_on["mode"], "lines+text")
        self.assertTrue(pareto_on.get("text"))
        self.assertTrue(pareto_on.get("textposition"))

        res_off = self._run_chart_js(models, label_mode="off")
        cost_off = res_off["plots"]["chart-cost"]
        traces_off = cost_off["traces"]
        pareto_off = [t for t in traces_off if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto_off["mode"], "lines")
        self.assertNotIn("marker", pareto_off)
        self.assertEqual([t for t in traces_off if t.get("mode") == "text"], [])
        self.assertEqual([a for a in cost_off["layout"].get("annotations", []) if a.get("showarrow") is True], [])

    def test_search_filter_dims_non_matching_markers(self):
        models = self._sample_models()
        extra = {
            "id": "other-model",
            "name": "Other Alpha",
            "slug": "other-alpha",
            "release_date": "2026-09-10",
            "model_creator": {"id": "c2", "name": "Beta"},
            "evaluations": {"artificial_analysis_intelligence_index": 25.0},
            "artificial_analysis_intelligence_index_cost": {"total_cost": 50.0, "cost_per_task": {"total_cost": 0.4}},
            "pricing": {"price_1m_input_tokens": 0.5, "price_1m_output_tokens": 1.0},
            "performance_v3": {
                "mean_output_tokens_per_second": 40.0,
                "mean_time_to_first_token_seconds": 1.0,
                "mean_time_to_first_answer_token_seconds": 2.0,
            },
        }
        res = self._run_chart_js(models + [extra], search_filter="Paid")
        main_trace = [t for t in res["plots"]["chart-cost"]["traces"] if t.get("name") == "Models"][0]
        opacities = main_trace["marker"]["opacity"]
        self.assertIsInstance(opacities, list)
        self.assertIn(0.16, opacities)
        self.assertTrue(any(o >= 0.86 for o in opacities))

    def test_wait_metric_toggle_est_500_tok_s(self):
        models = self._sample_models()
        res_ttfat = self._run_chart_js(models, wait_metric="ttfat_s")
        wait_ttfat = [t for t in res_ttfat["plots"]["chart-wait"]["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(wait_ttfat["x"], [6.5])

        res_est = self._run_chart_js(models, wait_metric="est_500_tok_s")
        wait_est = [t for t in res_est["plots"]["chart-wait"]["traces"] if t.get("name") == "Models"][0]
        # 6.5 + 500 / 90.0 = 12.0555...
        self.assertAlmostEqual(wait_est["x"][0], 6.5 + 500.0 / 90.0, places=4)
        self.assertIn("500", res_est["plots"]["chart-wait"]["layout"]["title"]["text"])
        self.assertIn("500", res_est["notes"]["wait"])

    def test_layout_spacing_ticks_and_html_heights(self):
        from build_charts import render_html

        models = self._sample_models()
        res = self._run_chart_js(models, scale="log")
        cost_layout = res["plots"]["chart-cost"]["layout"]
        self.assertEqual(cost_layout["title"]["x"], 0)
        self.assertAlmostEqual(cost_layout["title"]["y"], 0.96)
        self.assertGreaterEqual(cost_layout["margin"]["t"], 76)
        self.assertEqual(cost_layout["xaxis"]["tickmode"], "array")
        self.assertTrue(cost_layout["xaxis"]["tickvals"])
        self.assertTrue(all(t.startswith("$") for t in cost_layout["xaxis"]["ticktext"]))
        self.assertEqual(cost_layout["xaxis"]["gridcolor"], "rgba(148,163,184,0.16)")

        wait_layout = res["plots"]["chart-wait"]["layout"]
        self.assertEqual(wait_layout["xaxis"]["tickmode"], "array")
        self.assertTrue(all(t.endswith("s") for t in wait_layout["xaxis"]["ticktext"]))

        cap_layout = res["plots"]["chart-capabilities"]["layout"]
        self.assertTrue(cap_layout["yaxis"]["automargin"])
        lat_layout = res["plots"]["chart-latency-cache"]["layout"]
        self.assertTrue(lat_layout["yaxis"]["automargin"])

        self.assertIn("plotted", res["summary_meta"].lower())

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": len(models),
                    "data": models,
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
            self.assertIn("Include $0 models (cost charts)", html)
            self.assertIn('id="label-mode"', html)
            self.assertIn('id="min-ii-filter"', html)
            self.assertIn('id="theme-toggle"', html)
            self.assertIn('id="chart-capabilities" class="chart" style="height:620px;"', html)
            self.assertIn('id="chart-latency-cache" class="chart" style="height:820px;"', html)

    def test_tooltip_escaping_and_negative_fmt(self):
        xss_model = {
            "id": "xss-1",
            "name": "<script>alert(1)</script> & Co",
            "slug": "xss-1",
            "release_date": "2026-09-01",
            "model_creator": {"id": "c1", "name": "Bad<Creator>&\"'"},
            "evaluations": {"artificial_analysis_intelligence_index": -0.5},
            "artificial_analysis_intelligence_index_cost": {"total_cost": 1.0, "cost_per_task": {"total_cost": 0.1}},
            "pricing": {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0},
            "performance_v3": {
                "mean_output_tokens_per_second": -5.0,
                "mean_time_to_first_token_seconds": 0.5,
                "mean_time_to_first_answer_token_seconds": 1.0,
            },
        }
        res = self._run_chart_js([xss_model], label_mode="off")
        traces = res["plots"]["chart-cost"]["traces"]
        main_trace = [t for t in traces if t.get("name") == "Models"][0]
        tip = main_trace["text"][0]
        self.assertNotIn("<script>", tip)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; Co", tip)
        self.assertIn("Bad&lt;Creator&gt;&amp;&quot;&#39;", tip)
        # fmt(-0.5) -> "-0.5000", fmt(-5.0) -> "-5.00"
        self.assertIn("-0.5000", tip)
        self.assertIn("-5.00 tok/s", tip)

        pareto_trace = [t for t in traces if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto_trace["hoverinfo"], "skip")
        self.assertNotIn("hovertemplate", main_trace)
        self.assertEqual(main_trace["hoverinfo"], "none")
        from_cd = main_trace["customdata"][0]
        self.assertEqual(from_cd["creator"], "Bad<Creator>&\"'")

    def test_duplicate_categorical_y_labels_disambiguated(self):
        m1 = {
            "id": "id-1",
            "name": "Shared Name",
            "slug": "s1",
            "release_date": "2026-09-01",
            "model_creator": {"id": "c1", "name": "Alpha"},
            "evaluations": {
                "artificial_analysis_intelligence_index": 20.0,
                "artificial_analysis_finance_and_accounting_index": 30.0,
            },
            "artificial_analysis_intelligence_index_cost": {"total_cost": 10.0, "cost_per_task": {"total_cost": 0.1}},
            "pricing": {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0, "price_1m_cache_hit_tokens": 0.5},
            "performance_v3": {
                "mean_output_tokens_per_second": 50.0,
                "mean_time_to_first_token_seconds": 0.5,
                "mean_time_to_first_answer_token_seconds": 2.0,
            },
        }
        m2 = {
            "id": "id-2",
            "name": "Shared Name",
            "slug": "s2",
            "release_date": "2026-09-02",
            "model_creator": {"id": "c2", "name": "Beta"},
            "evaluations": {
                "artificial_analysis_intelligence_index": 22.0,
                "artificial_analysis_finance_and_accounting_index": 35.0,
            },
            "artificial_analysis_intelligence_index_cost": {"total_cost": 12.0, "cost_per_task": {"total_cost": 0.12}},
            "pricing": {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0, "price_1m_cache_hit_tokens": 0.4},
            "performance_v3": {
                "mean_output_tokens_per_second": 60.0,
                "mean_time_to_first_token_seconds": 0.6,
                "mean_time_to_first_answer_token_seconds": 2.5,
            },
        }
        res = self._run_chart_js([m1, m2])
        cap_y = res["plots"]["chart-capabilities"]["traces"][0]["y"]
        self.assertEqual(len(cap_y), 2)
        self.assertEqual(len(set(cap_y)), 2)
        self.assertIn("Shared Name (Alpha)", cap_y)
        self.assertIn("Shared Name (Beta)", cap_y)

        lat_traces = res["plots"]["chart-latency-cache"]["traces"]
        self.assertEqual(len(set(lat_traces[0]["y"])), 2)
        self.assertEqual(len(set(lat_traces[2]["y"])), 2)

    def test_build_charts_main_cli_paths(self):
        import build_charts

        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with self.assertRaises(SystemExit):
                    build_charts.main()

                data_dir = Path(tmp) / "data"
                data_dir.mkdir()
                (data_dir / "language_models.json").write_text(
                    json.dumps(
                        {
                            "synced_at": "2026-11-24T15:00:00+00:00",
                            "tier": "free",
                            "intelligence_index_version": 5,
                            "count": 1,
                            "data": self._sample_models()[:1],
                        }
                    ),
                    encoding="utf-8",
                )
                rc = build_charts.main()
                self.assertEqual(rc, 0)
                self.assertTrue((Path(tmp) / "dist" / "charts.html").exists())
            finally:
                os.chdir(old_cwd)

    def _make_model(self, mid, name, ii, cost_task, ttfat=2.0, tps=60.0, e2e=None):
        if e2e is None:
            e2e = round(ttfat + 5.0, 2)
        return {
            "id": mid,
            "name": name,
            "slug": mid,
            "release_date": "2026-09-15",
            "model_creator": {"id": "c1", "name": "Acme"},
            "evaluations": {"artificial_analysis_intelligence_index": ii},
            "artificial_analysis_intelligence_index_cost": {
                "total_cost": cost_task * 100,
                "cost_per_task": {"total_cost": cost_task},
            },
            "pricing": {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0},
            "performance_v3": {
                "mean_output_tokens_per_second": tps,
                "mean_time_to_first_token_seconds": 0.5,
                "mean_time_to_first_answer_token_seconds": ttfat,
            },
            "performance": {
                "median_end_to_end_response_time_seconds": e2e,
            },
        }

    def test_build_log_ticks_spacing_and_formatting(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": 0,
                    "data": [],
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        # Extract buildLogTicks and shortLabel without running init()
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const costTicks = buildLogTicks(0.01, 100, true);
const timeTicks = buildLogTicks(0.2, 50, false);
console.log(JSON.stringify({{ costTicks, timeTicks }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        cvals = out["costTicks"]["tickvals"]
        ctext = out["costTicks"]["ticktext"]
        self.assertGreaterEqual(len(cvals), 4)
        self.assertTrue(all(t.startswith("$") for t in ctext))
        for a, b in zip(cvals, cvals[1:]):
            self.assertGreaterEqual(math.log10(b) - math.log10(a), 0.259)
        ttext = out["timeTicks"]["ticktext"]
        self.assertTrue(all(t.endswith("s") for t in ttext))

    def test_short_label_and_place_labels_no_overlap_and_edge_flip(self):
        models = [
            self._make_model("m1", "Claude Fable 5.2 (Max, Default Fallback)", 55.0, 10.0),
            self._make_model("m2", "Close Overlap Model", 54.5, 10.2),
            self._make_model("m3", "Left Edge Model", 15.0, 0.05),
            self._make_model("m4", "Mid Pareto Model", 40.0, 1.0),
        ]
        res = self._run_chart_js(models, scale="log", label_mode="auto")
        cost_plot = res["plots"]["chart-cost"]
        anns = [a for a in cost_plot["layout"].get("annotations", []) if a.get("showarrow") is True]
        texts = [a["text"] for a in anns]
        self.assertIn("Claude Fable 5.2", texts)
        self.assertNotIn("Claude Fable 5.2 (Max, Default Fallback)", texts)
        # m1 sits at rightmost edge (10.0) so leader line points left (ax < 0) and x is log10(10.0)
        m1_ann = next(a for a in anns if a["text"] == "Claude Fable 5.2")
        self.assertAlmostEqual(m1_ann["x"], math.log10(10.0), places=6)
        self.assertLess(m1_ann["ax"], 0)
        # Multi-ring leader placement allows nearby Close Overlap Model to also be placed cleanly without colliding
        self.assertIn("Close Overlap Model", texts)
        # Right-side log X-axis range padding >= log10(10.2) + 0.14
        x_range = cost_plot["layout"]["xaxis"]["range"]
        self.assertGreaterEqual(x_range[1], math.log10(10.2) + 0.139)

    def test_min_ii_filter_and_sweet_spot_quadrant(self):
        models = [
            self._make_model("m1", "Low II", 15.0, 0.1),
            self._make_model("m2", "Mid II", 30.0, 0.5),
            self._make_model("m3", "High II Cheap", 45.0, 0.8),
            self._make_model("m4", "High II Expensive", 55.0, 5.0),
        ]
        res_all = self._run_chart_js(models, min_ii="0")
        layout_all = res_all["plots"]["chart-cost"]["layout"]
        self.assertEqual(layout_all.get("shapes", []), [])
        images = layout_all.get("images", [])
        self.assertEqual(len(images), 1)
        img = images[0]
        self.assertTrue(img["source"].startswith("data:image/svg+xml;utf8,"))
        self.assertEqual((img["xref"], img["yref"]), ("paper", "paper"))
        self.assertEqual((img["x"], img["y"]), (0, 1))
        self.assertEqual((img["sizex"], img["sizey"]), (0.72, 0.65))
        self.assertEqual(img["sizing"], "stretch")
        self.assertEqual(img["layer"], "below")
        annotations = res_all["plots"]["chart-cost"]["layout"].get("annotations", [])
        sweet_anns = [a for a in annotations if "Sweet Spot" in a.get("text", "")]
        self.assertEqual(len(sweet_anns), 1)
        self.assertEqual(sweet_anns[0]["xref"], "paper")
        self.assertEqual(sweet_anns[0]["yref"], "paper")
        self.assertLess(sweet_anns[0]["x"], 0.05)
        self.assertGreater(sweet_anns[0]["y"], 0.9)

        # Pareto trace uses hollow rings, precedes Models trace, and sets legendrank
        traces = res_all["plots"]["chart-cost"]["traces"]
        pareto_idx = next(i for i, t in enumerate(traces) if t.get("name") == "Pareto Frontier")
        models_idx = next(i for i, t in enumerate(traces) if t.get("name") == "Models")
        self.assertLess(pareto_idx, models_idx)
        pareto_trace = traces[pareto_idx]
        self.assertNotIn("marker", pareto_trace)
        self.assertEqual(pareto_trace["mode"], "lines")
        self.assertEqual(pareto_trace["hoverinfo"], "skip")
        self.assertEqual(pareto_trace["line"], {"color": "#cbd5e1", "width": 1.5, "dash": "dot"})
        for t in traces:
            if t.get("type") == "scatter" and t.get("mode") == "markers" and t.get("name") != "__hover_family_line":
                self.assertEqual(t.get("hoverinfo"), "none")
                self.assertNotIn("hovertemplate", t)
        tl = res_all["plots"]["chart-timeline"]["traces"]
        for t in tl:
            if t.get("mode") == "markers":
                self.assertEqual(t["hoverinfo"], "none")
                self.assertNotIn("hovertemplate", t)
        self.assertGreaterEqual(pareto_trace.get("legendrank", 0), 100)

        res_35 = self._run_chart_js(models, min_ii="35")
        main_y = [t for t in res_35["plots"]["chart-cost"]["traces"] if t.get("name") == "Models"][0]["y"]
        self.assertEqual(sorted(main_y), [45.0, 55.0])

    def test_theme_toggle_light_drives_tokens_and_plasma_light(self):
        models = self._sample_models()
        res = self._run_chart_js(models, theme="light")
        self.assertEqual(res["doc_attrs"].get("data-theme"), "light")
        cost_plot = res["plots"]["chart-cost"]
        main_trace = [t for t in cost_plot["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(
            main_trace["marker"]["colorscale"],
            [[0, "#2e1065"], [0.33, "#9d174d"], [0.66, "#ea580c"], [1, "#ca8a04"]],
        )
        for cid in (
            "chart-cost",
            "chart-wait",
            "chart-blended",
            "chart-capabilities",
            "chart-timeline",
            "chart-latency-cache",
        ):
            layout = res["plots"][cid]["layout"]
            self.assertEqual(layout["plot_bgcolor"], "#ffffff")
            self.assertEqual(layout["font"]["color"], "#0f172a")

    def test_parse_effort_variant_ranking_and_non_reasoning(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": 0,
                    "data": [],
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const samples = [
  "Claude Fable 5.2 (Low)",
  "Claude Fable 5.2 (Xhigh)",
  "Claude Fable 5.2 (Max, Default Fallback)",
  "GPT-6.1 Terra (Non-reasoning)",
  "GPT-6 Luna (Reasoning)",
  "Qwen3.8 Max (0902)"
];
console.log(JSON.stringify(samples.map(s => parseEffortVariant(s))));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        parsed = json.loads(proc.stdout)
        low, xhigh, max_fb, non_r, r_tag, qwen_date = parsed
        self.assertEqual(low["family"], "Claude Fable 5.2")
        self.assertTrue(low["isReasoning"])
        self.assertEqual(low["rank"], 1)
        self.assertEqual(xhigh["rank"], 4)
        self.assertEqual(max_fb["family"], "Claude Fable 5.2")
        self.assertTrue(max_fb["isReasoning"])
        self.assertEqual(max_fb["rank"], 5)
        self.assertLess(low["rank"], xhigh["rank"])
        self.assertLess(xhigh["rank"], max_fb["rank"])

        self.assertEqual(non_r["family"], "GPT-6.1 Terra")
        self.assertFalse(non_r["isReasoning"])

        self.assertEqual(r_tag["family"], "GPT-6 Luna")
        self.assertTrue(r_tag["isReasoning"])
        self.assertEqual(r_tag["rank"], 3)

        self.assertEqual(qwen_date["family"], "Qwen3.8 Max (0902)")
        self.assertFalse(qwen_date["isReasoning"])

    def test_official_aa_colors_top_creators_timeline_and_family_lines_toggle(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {"synced_at": "x", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []},
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        self.assertIn('id="show-family-lines"', html)
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const labs = ["OpenAI","Anthropic","Google","Meta","Kimi","Alibaba","SpaceXAI","DeepSeek","Z AI"];
const rows = [];
for (const l of ["Zed1","Zed2","Zed3","Zed4"]) for (let i = 0; i < 20; i++) rows.push({{ creator: l }});
for (const l of labs) rows.push({{ creator: l }});
const top = selectTopCreators(rows, 9);
const light = creatorColorMap(labs, {{ isLight: true }});
const dark = creatorColorMap(labs, {{ isLight: false }});
console.log(JSON.stringify({{ top, light: [...light], dark: [...dark] }}));
"""
        res = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(res["top"], ["OpenAI", "Anthropic", "Google", "Meta", "Kimi", "Alibaba", "SpaceXAI", "DeepSeek", "Z AI"])
        light, dark = dict(res["light"]), dict(res["dark"])
        self.assertEqual(light["OpenAI"], "#111827")
        self.assertEqual(dark["OpenAI"], "#f8fafc")
        self.assertEqual(light["Google"], "#16a34a")
        self.assertEqual(dark["Google"], "#22c55e")
        self.assertEqual(light["DeepSeek"], "#4338ca")
        self.assertEqual(dark["DeepSeek"], "#6366f1")
        for c, lcol, dcol in [
            ("Anthropic", "#b94a38", "#e07a5f"),
            ("Meta", "#0284c7", "#38bdf8"),
            ("Kimi", "#0d9488", "#14b8a6"),
            ("Alibaba", "#f59e0b", "#f97316"),
            ("SpaceXAI", "#7c3aed", "#a78bfa"),
            ("Z AI", "#db2777", "#ec4899"),
        ]:
            self.assertEqual(light[c], lcol)
            self.assertEqual(dark[c], dcol)

        def mk(mid, name, creator, ii, cost):
            m = self._make_model(mid, name, ii, cost)
            m["model_creator"] = {"id": creator.lower(), "name": creator}
            m["release_date"] = "2026-01-01"
            return m

        models = [
            mk("k1", "Kimi K9 (Low)", "Kimi", 40.0, 0.5),
            mk("k2", "Kimi K9 (High)", "Kimi", 50.0, 0.9),
            mk("o1", "GPT-9 (Low)", "OpenAI", 42.0, 0.8),
        ]
        res = self._run_chart_js(models, theme="dark")
        tl = res["plots"]["chart-timeline"]["traces"]
        colors = {t["name"]: t["marker"]["color"] for t in tl if t.get("mode") == "markers"}
        self.assertEqual(colors["Kimi"], "#14b8a6")
        self.assertEqual(colors["OpenAI"], "#f8fafc")

        res_off = self._run_chart_js(models, color_mode="speed")
        lines_off = [t for t in res_off["plots"]["chart-cost"]["traces"] if t.get("mode") == "lines" and t.get("name") not in ("Pareto Frontier", "__hover_family_line")]
        self.assertEqual(len(lines_off), 0)
        res_on = self._run_chart_js(models, color_mode="speed", show_family_lines=True)
        traces = res_on["plots"]["chart-cost"]["traces"]
        lines_on = [t for t in traces if t.get("mode") == "lines" and t.get("name") not in ("Pareto Frontier", "__hover_family_line")]
        self.assertEqual(len(lines_on), 1)
        self.assertIs(lines_on[0]["showlegend"], True)
        self.assertEqual(lines_on[0]["name"], "Kimi")
        self.assertEqual(lines_on[0]["legendgroup"], "Kimi")
        self.assertEqual(lines_on[0]["line"]["color"], "#14b8a6")
        self.assertEqual(lines_on[0]["opacity"], 0.48)
        self.assertEqual(lines_on[0]["x"], [0.5, 0.9])
        models_tr = [t for t in traces if t.get("name") == "Models"][0]
        self.assertIsInstance(models_tr["marker"]["colorscale"], list)
        self.assertEqual(models_tr["marker"]["colorbar"]["title"], "tok/s")
        self.assertLess(traces.index(lines_on[0]), traces.index(models_tr))
        res_reset = self._run_chart_js(models, show_family_lines=False, trigger_reset=True)
        self.assertTrue(res_reset["family_lines_checked"])

    def test_creator_color_mode_trajectories_and_reset(self):
        def mk(mid, name, creator, ii, cost_task):
            m = self._make_model(mid, name, ii, cost_task)
            m["model_creator"] = {"id": creator.lower(), "name": creator}
            return m

        models = [
            mk("g-high", "GPT-6.1 Terra (High)", "OpenAI", 50.0, 0.4),
            mk("g-low", "GPT-6.1 Terra (Low)", "OpenAI", 42.0, 0.8),
            mk("g-max", "GPT-6.1 Terra (Max, Default Fallback)", "OpenAI", 54.0, 1.5),
            mk("g-nonr", "GPT-6.1 Terra (Non-reasoning)", "OpenAI", 30.0, 0.2),
            mk("a-1", "Claude Fable 5.2 (Medium)", "Anthropic", 48.0, 0.9),
        ]
        res = self._run_chart_js(models, color_mode="creator", theme="light", label_mode="auto")
        cost_plot = res["plots"]["chart-cost"]
        traces = cost_plot["traces"]

        # Creator marker traces (legend-visible)
        marker_traces = [
            t for t in traces
            if t.get("mode") == "markers" and t.get("showlegend", True) is not False
        ]
        marker_names = {t.get("name") for t in marker_traces}
        self.assertIn("OpenAI", marker_names)
        self.assertIn("Anthropic", marker_names)

        # Reasoning effort trajectory line (showlegend: false, sorted by rank, excludes Non-reasoning)
        traj_traces = [
            t for t in traces
            if t.get("mode") == "lines" and t.get("showlegend") is False
        ]
        self.assertEqual(len(traj_traces), 1)
        # Rank order: Low (0.8, 42.0) -> High (0.4, 50.0) -> Max (1.5, 54.0); Non-reasoning (0.2, 30.0) excluded
        self.assertEqual(traj_traces[0]["x"], [0.8, 0.4, 1.5])
        self.assertEqual(traj_traces[0]["y"], [42.0, 50.0, 54.0])
        self.assertEqual(traj_traces[0]["hoverinfo"], "skip")

        # Pareto dotted frontier present
        pareto = [t for t in traces if "Pareto" in t.get("name", "")][0]
        self.assertEqual(pareto["line"]["dash"], "dot")
        self.assertEqual(pareto["line"], {"color": "#111827", "width": 1.5, "dash": "dot"})

        # Margin top >= 96 in creator mode and timeline
        self.assertGreaterEqual(cost_plot["layout"]["margin"]["t"], 96)
        self.assertGreaterEqual(res["plots"]["chart-timeline"]["layout"]["margin"]["t"], 96)

        # Reset filters resets #color-mode to "speed"
        res_reset = self._run_chart_js(models, color_mode="creator", trigger_reset=True)
        self.assertEqual(res_reset["color_mode_val"], "speed")

    def test_compute_family_hover_update_dims_and_connects_reasoning_levels(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": 0,
                    "data": [],
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const famA = JSON.stringify(["OpenAI", "GPT-6"]);
const famB = JSON.stringify(["Anthropic", "Claude 5"]);
const hoverState = {{
  hoverLineTraceIdx: 3,
  scatterTraces: [
    {{
      traceIdx: 1,
      baseOpacity: [0.95, 0.16, 0.95],
      points: [
        {{ x: 0.8, y: 40, familyKey: famA, isReasoning: true, rank: 1 }},
        {{ x: 1.5, y: 55, familyKey: famA, isReasoning: true, rank: 5 }},
        {{ x: 0.2, y: 28, familyKey: famA, isReasoning: false, rank: -1 }},
      ],
    }},
    {{
      traceIdx: 2,
      baseOpacity: 0.86,
      points: [
        {{ x: 0.5, y: 45, familyKey: famB, isReasoning: true, rank: 3 }},
        {{ x: 1.0, y: 50, familyKey: famA, isReasoning: true, rank: 3 }},
      ],
    }},
  ],
}};
const hovered = computeFamilyHoverUpdate(hoverState, {{ familyKey: famA }});
const unhovered = computeFamilyHoverUpdate(hoverState, null);
console.log(JSON.stringify({{ hovered, unhovered }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        h = out["hovered"]
        self.assertEqual(h["traceIndices"], [1, 2])
        self.assertEqual(h["opacities"][0], [1.0, 1.0, 1.0])
        self.assertEqual(h["opacities"][1], [0.12, 1.0])
        # Sorted by rank (1 -> 3 -> 5), excluding Non-reasoning (0.2, 28)
        self.assertEqual(h["lineX"], [0.8, 1.0, 1.5])
        self.assertEqual(h["lineY"], [40, 50, 55])
        self.assertTrue(h["lineVisible"])

        u = out["unhovered"]
        self.assertEqual(u["traceIndices"], [1, 2])
        self.assertEqual(u["opacities"][0], [0.95, 0.16, 0.95])
        self.assertEqual(u["opacities"][1], 0.86)
        self.assertEqual(u["lineX"], [])
        self.assertEqual(u["lineY"], [])
        self.assertFalse(u["lineVisible"])

    def test_format_inspector_data_and_html_slots(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": 0,
                    "data": [],
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        for k in ("cost", "wait", "blended", "timeline"):
            self.assertIn(f'id="inspector-{k}" class="hover-inspector"', html)
        self.assertIn("#exclude-models { min-width:240px; }", html)
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const full = formatInspectorData({{
  name: "<b>X</b>", creator: "Lab", release_date: "2026-01-02", intelligence_index: 50,
  cost_per_task: 0.5, blended_price_3_to_1: 2, output_tps: 100, ttfat_s: 3, ttft_s: 1,
}});
const empty = formatInspectorData({{ name: "N", creator: "C", release_date: null, intelligence_index: null,
  cost_per_task: null, blended_price_3_to_1: null, output_tps: null, ttfat_s: null, ttft_s: null }});
console.log(JSON.stringify({{ full, empty, none: formatInspectorData(null) }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        o = json.loads(proc.stdout)
        self.assertIn("&lt;b&gt;X&lt;/b&gt;", o["full"])
        self.assertNotIn("<b>X</b>", o["full"])
        for needle in ("Lab", "2026-01-02", "II:", "Cost/Task:", "Blended 3:1:", "100.00 tok/s", "TTFAT:", "TTFT", "Click to hide"):
            self.assertIn(needle, o["full"])
        self.assertIn("n/a", o["empty"])
        self.assertEqual(o["none"], "")

    def test_apply_filters_and_exclusions_presets_and_substrings(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(
                {
                    "synced_at": "2026-11-24T15:00:00+00:00",
                    "tier": "free",
                    "intelligence_index_version": 5,
                    "count": 0,
                    "data": [],
                },
                out_path=out,
            )
            html = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const rows = [
  {{ id: "1", name: "GPT-6 (High)", creator: "OpenAI", release_date: "2026-09-01", intelligence_index: 50, cost_per_task: 0.5 }},
  {{ id: "2", name: "GPT-6 (Low)", creator: "OpenAI", release_date: "2026-09-01", intelligence_index: 40, cost_per_task: 0.2 }},
  {{ id: "3", name: "Claude 5 (Non-reasoning)", creator: "Anthropic", release_date: "2026-09-10", intelligence_index: 35, cost_per_task: 0.3 }},
  {{ id: "4", name: "DeepSeek R2 (Max)", creator: "DeepSeek", release_date: "2026-10-01", intelligence_index: 55, cost_per_task: 0 }},
  {{ id: "5", name: "Acme Small", creator: "Acme", release_date: "2026-10-05", intelligence_index: 25, cost_per_task: 0.1 }},
];
const byProvAndTerm = applyFiltersAndExclusions(rows, {{
  creator: "__ALL__",
  excludedProviders: ["Acme"],
  excludeTerms: "non-reasoning, low",
}}).map(r => r.id);
const big3 = applyFiltersAndExclusions(rows, {{ preset: "big3" }}).map(r => r.id);
const challengers = applyFiltersAndExclusions(rows, {{ preset: "challengers" }}).map(r => r.id);
const reasoningOnly = applyFiltersAndExclusions(rows, {{ preset: "reasoning_only" }}).map(r => r.id);
const paidFrontier = applyFiltersAndExclusions(rows, {{ preset: "paid_frontier" }}).map(r => r.id);
console.log(JSON.stringify({{ byProvAndTerm, big3, challengers, reasoningOnly, paidFrontier }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["byProvAndTerm"], ["1", "4"])
        self.assertEqual(out["big3"], ["1", "2", "3"])
        self.assertEqual(out["challengers"], ["4", "5"])
        self.assertEqual(out["reasoningOnly"], ["1", "4"])
        self.assertEqual(out["paidFrontier"], ["1", "2"])

    def test_preset_filter_and_custom_preset_save_reset_in_dom(self):
        def mk(mid, name, creator, ii, cost_task):
            m = self._make_model(mid, name, ii, cost_task)
            m["model_creator"] = {"id": creator.lower(), "name": creator}
            return m

        models = [
            mk("o1", "GPT-6 (High)", "OpenAI", 50.0, 0.5),
            mk("d1", "DeepSeek R2 (Max)", "DeepSeek", 55.0, 0.0),
            mk("x1", "Acme Beta", "Acme", 25.0, 0.1),
        ]
        res_preset = self._run_chart_js(models, preset="big3")
        cost_y = [t for t in res_preset["plots"]["chart-cost"]["traces"] if t.get("name") == "Models"][0]["y"]
        self.assertEqual(cost_y, [50.0])

        res_reset = self._run_chart_js(models, preset="big3", exclude_models="GPT-6", trigger_reset=True)
        self.assertTrue(res_reset["preset-filter"])
        self.assertEqual(res_reset["preset_val"], "__NONE__")
        self.assertEqual(res_reset["exclude_models_val"], "")

    def test_plotly_event_listeners_survive_redraw_and_timeline_click(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = self._sample_models()
        payload = {
            "synced_at": "2026-11-24T15:00:00+00:00",
            "tier": "free",
            "intelligence_index_version": 5,
            "count": len(models),
            "data": models,
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(payload, out_path=out)
            html = out.read_text(encoding="utf-8")
        data_json = re.search(
            r'<script id="aa-data" type="application/json">(.*?)</script>',
            html,
            re.S,
        ).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        harness = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }}
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
els["creator-filter"] = mkEl("creator-filter");
els["creator-filter"].value = "__ALL__";
els["date-filter"] = mkEl("date-filter");
els["scale-filter"] = mkEl("scale-filter");
els["scale-filter"].value = "log";
els["zero-filter"] = mkEl("zero-filter");
els["zero-filter"].checked = true;
els["label-mode"] = mkEl("label-mode");
els["label-mode"].value = "auto";
els["search-filter"] = mkEl("search-filter");
els["wait-metric"] = mkEl("wait-metric");
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"] = mkEl("min-ii-filter");
els["min-ii-filter"].value = "0";
els["color-mode"] = mkEl("color-mode");
els["color-mode"].value = "speed";
els["theme-toggle"] = mkEl("theme-toggle");
els["theme-toggle"].value = "dark";
els["preset-filter"] = mkEl("preset-filter");
els["preset-filter"].value = "__NONE__";
els["exclude-models"] = mkEl("exclude-models");
els["show-family-lines"] = mkEl("show-family-lines");
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement() {{ return {{ value: "", textContent: "", listeners: {{}}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
}};
global.Plotly = {{
  newPlot(id, traces, layout) {{
    if (els[id]) els[id].listeners = {{}};
    PLOTS[id] = {{ traces, layout }};
  }},
  restyle() {{}},
}};
{js}
// Trigger a redraw via scale-filter change
els["scale-filter"].value = "linear";
for (const fn of els["scale-filter"].listeners.change) fn();

const datumCost = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata[0];
els["chart-cost"].listeners.plotly_hover[0]({{ points: [{{ customdata: datumCost }}] }});
const costInspectorHovered = els["inspector-cost"].innerHTML;
els["chart-cost"].listeners.plotly_unhover[0]();
const costInspectorUnhovered = els["inspector-cost"].innerHTML;

els["chart-cost"].listeners.plotly_click[0]({{ points: [{{ customdata: datumCost }}] }});
const clickedBtnTextAfterCost = els["last-clicked-action"].children[0].textContent;

// Timeline hover, unhover, and click after redraw
const timelineTrace = PLOTS["chart-timeline"].traces.find(t => Array.isArray(t.customdata) && t.customdata.length > 0);
const datumTimeline = timelineTrace.customdata[0];
els["chart-timeline"].listeners.plotly_hover[0]({{ points: [{{ customdata: datumTimeline }}] }});
const timelineInspectorHovered = els["inspector-timeline"].innerHTML;
els["chart-timeline"].listeners.plotly_unhover[0]();
const timelineInspectorUnhovered = els["inspector-timeline"].innerHTML;
els["chart-timeline"].listeners.plotly_click[0]({{ points: [{{ customdata: datumTimeline }}] }});
const clickedBtn = els["last-clicked-action"].children[0];
const clickedBtnTextAfterTimeline = clickedBtn.textContent;
clickedBtn.listeners.click[0]();

console.log(JSON.stringify({{
  costInspectorHovered,
  costInspectorUnhovered,
  clickedBtnTextAfterCost,
  timelineInspectorHovered,
  timelineInspectorUnhovered,
  clickedBtnTextAfterTimeline,
  lastClickedChildrenAfterHide: els["last-clicked-action"].children.length,
  excludeModelsAfterHide: els["exclude-models"].value,
}}));
"""
        proc = subprocess.run(["node"], input=harness, capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertIn("Paid Model", res["costInspectorHovered"])
        self.assertIn("Hover a point", res["costInspectorUnhovered"])
        self.assertEqual(res["clickedBtnTextAfterCost"], "Hide Paid Model")
        self.assertNotIn("Hover a point", res["timelineInspectorHovered"])
        self.assertIn("Hover a point", res["timelineInspectorUnhovered"])
        self.assertTrue(res["clickedBtnTextAfterTimeline"].startswith("Hide "))
        self.assertEqual(res["lastClickedChildrenAfterHide"], 0)
        self.assertNotEqual(res["excludeModelsAfterHide"], "")

    def test_comma_model_hide_and_custom_preset_lifecycle(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("c1", "Claude Fable 5.2 (Max, Default Fallback)", 50.0, 0.2)
        m1["model_creator"] = {"id": "anthropic", "name": "Anthropic"}
        m2 = self._make_model("c2", "Other Model (Low, Default Fallback)", 45.0, 0.1)
        m2["model_creator"] = {"id": "openai", "name": "OpenAI"}
        payload = {
            "synced_at": "2026-11-24T15:00:00+00:00",
            "tier": "free",
            "intelligence_index_version": 5,
            "count": 2,
            "data": [m1, m2],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(payload, out_path=out)
            html = out.read_text(encoding="utf-8")
        data_json = re.search(
            r'<script id="aa-data" type="application/json">(.*?)</script>',
            html,
            re.S,
        ).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        harness = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const store = {{}};
global.localStorage = {{
  getItem(k) {{ return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; }},
  setItem(k, v) {{ store[k] = String(v); }},
}};
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }}
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
els["creator-filter"] = mkEl("creator-filter");
els["creator-filter"].value = "__ALL__";
els["date-filter"] = mkEl("date-filter");
els["scale-filter"] = mkEl("scale-filter");
els["scale-filter"].value = "log";
els["zero-filter"] = mkEl("zero-filter");
els["zero-filter"].checked = true;
els["label-mode"] = mkEl("label-mode");
els["label-mode"].value = "auto";
els["search-filter"] = mkEl("search-filter");
els["wait-metric"] = mkEl("wait-metric");
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"] = mkEl("min-ii-filter");
els["min-ii-filter"].value = "0";
els["color-mode"] = mkEl("color-mode");
els["color-mode"].value = "speed";
els["theme-toggle"] = mkEl("theme-toggle");
els["theme-toggle"].value = "dark";
els["preset-filter"] = mkEl("preset-filter");
els["preset-filter"].value = "__NONE__";
els["exclude-models"] = mkEl("exclude-models");
els["show-family-lines"] = mkEl("show-family-lines");
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement() {{ return {{ value: "", textContent: "", listeners: {{}}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
}};
global.Plotly = {{
  newPlot(id, traces, layout) {{
    if (els[id]) els[id].listeners = {{}};
    PLOTS[id] = {{ traces, layout }};
  }},
  restyle() {{}},
}};
{js}
// 1. Click comma-containing model and hide it
const datum1 = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata.find(d => d.name.includes("Claude Fable"));
els["chart-cost"].listeners.plotly_click[0]({{ points: [{{ customdata: datum1 }}] }});
els["last-clicked-action"].children[0].listeners.click[0]();
const afterCommaHideNames = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata.map(d => d.name);
const excludeValAfterCommaHide = els["exclude-models"].value;

// 2. Save custom preset, then override via exclude-models input
els["save-preset-name"].value = "MyPreset";
els["save-preset-btn"].listeners.click[0]();
const presetAfterSave = els["preset-filter"].value;
els["exclude-models"].value = "";
els["exclude-models"].listeners.input[0]();
const presetAfterManualOverride = els["preset-filter"].value;
const afterOverrideNames = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata.map(d => d.name);

// 3. Re-select custom preset, then switch away to __NONE__ -> clears exclusions
els["preset-filter"].value = "custom:MyPreset";
els["preset-filter"].listeners.change[0]();
const excludeValWhenPresetSelected = els["exclude-models"].value;
els["preset-filter"].value = "__NONE__";
els["preset-filter"].listeners.change[0]();
const excludeValAfterSwitchAway = els["exclude-models"].value;

// 4. Re-select custom preset, then delete it -> clears exclusions
els["preset-filter"].value = "custom:MyPreset";
els["preset-filter"].listeners.change[0]();
els["delete-preset-btn"].listeners.click[0]();
const excludeValAfterDelete = els["exclude-models"].value;
const presetAfterDelete = els["preset-filter"].value;

console.log(JSON.stringify({{
  afterCommaHideNames,
  excludeValAfterCommaHide,
  presetAfterSave,
  presetAfterManualOverride,
  afterOverrideNames,
  excludeValWhenPresetSelected,
  excludeValAfterSwitchAway,
  excludeValAfterDelete,
  presetAfterDelete,
}}));
"""
        proc = subprocess.run(["node"], input=harness, capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertEqual(res["afterCommaHideNames"], ["Other Model (Low, Default Fallback)"])
        self.assertEqual(res["excludeValAfterCommaHide"], '"Claude Fable 5.2 (Max, Default Fallback)"')
        self.assertEqual(res["presetAfterSave"], "custom:MyPreset")
        self.assertEqual(res["presetAfterManualOverride"], "__NONE__")
        self.assertEqual(len(res["afterOverrideNames"]), 2)
        self.assertEqual(res["excludeValWhenPresetSelected"], '"Claude Fable 5.2 (Max, Default Fallback)"')
        self.assertEqual(res["excludeValAfterSwitchAway"], "")
        self.assertEqual(res["excludeValAfterDelete"], "")
        self.assertEqual(res["presetAfterDelete"], "__NONE__")

    def test_phase3_parsing_paid_frontier_log_ticks_colorbar_and_unique_labels(self):
        # 1. (Non-reasoning, High) family grouping + paid_frontier with cost_per_task=None & blended=0
        m_nr = self._make_model("nr1", "Alpha 1 (Non-reasoning, High)", 40.0, 0.2)
        m_free_blended = self._make_model("fb1", "Beta 1 (High)", 50.0, 0.0)
        m_free_blended["pricing"]["total_cost"] = None
        m_free_blended["pricing"]["price_1m_blended_3_to_1"] = 0
        m_paid = self._make_model("p1", "Gamma 1 (High)", 55.0, 0.5)
        m_paid["pricing"]["price_1m_blended_3_to_1"] = 5.0
        # Remove output_tps on all models to test speedRows.length === 0 colorbar
        for m in (m_nr, m_free_blended, m_paid):
            m["performance_v3"] = {"mean_output_tokens_per_second": None, "mean_time_to_first_token_seconds": 0.5, "mean_time_to_first_answer_token_seconds": 0.5}

        res = self._run_chart_js([m_nr, m_free_blended, m_paid], preset="paid_frontier")
        cost_traces = res["plots"]["chart-cost"]["traces"]
        models_trace = [t for t in cost_traces if t.get("name") == "Models"][0]
        no_speed_traces = [t for t in cost_traces if t.get("y") == [55.0]]
        self.assertEqual(models_trace["y"], [])
        self.assertGreaterEqual(len(no_speed_traces), 1)
        self.assertFalse(models_trace["marker"]["showscale"])

        # 2. Check (Non-reasoning, High) parseEffortVariant, log ticks <0.005 & >300, and uniqueLabelMap with null id / prototype names
        from build_charts import render_html
        if not shutil.which("node"):
            self.skipTest("node not available")
        m_proto1 = self._make_model(None, "constructor", 60.0, 0.001)
        m_proto2 = self._make_model(None, "toString", 62.0, 500.0)
        m_proto1["evaluations"] = {"artificial_analysis_intelligence_index": 60.0, "artificial_analysis_coding_index": 50.0}
        m_proto2["evaluations"] = {"artificial_analysis_intelligence_index": 62.0, "artificial_analysis_coding_index": 55.0}
        payload = {"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": [m_nr, m_proto1, m_proto2]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html(payload, out_path=out)
            html = out.read_text(encoding="utf-8")
        js_fn_block = html.split("const PAYLOAD =")[1].split("function initDashboard")[0]
        # Extract just helper functions from <script>
        script = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        helper_js = script[:script.index("function init()")]
        node_code = f"""
global.document = {{ getElementById() {{ return {{ textContent: JSON.stringify({{ rows: [] }}) }}; }} }};
{helper_js}
const nr = parseEffortVariant("Alpha 1 (Non-reasoning, High)");
const ticksLow = buildLogTicks(0.001, 0.004, true);
const ticksHigh = buildLogTicks(400, 1500, true);
const ticksTiny = buildLogTicks(1e-6, 5e-6, true);
const umap = uniqueLabelMap([{{ id: null, name: "constructor", creator: "A" }}, {{ id: null, name: "toString", creator: "B" }}]);
console.log(JSON.stringify({{
  nr,
  ticksLow: ticksLow.tickvals,
  ticksHigh: ticksHigh.tickvals,
  ticksTiny: ticksTiny.tickvals,
  umapSize: umap.size,
}}));
"""
        proc = subprocess.run(["node", "-e", node_code], capture_output=True, text=True, check=True)
        hres = json.loads(proc.stdout)
        self.assertEqual(hres["nr"]["family"], "Alpha 1")
        self.assertFalse(hres["nr"]["isReasoning"])
        self.assertIn(0.001, hres["ticksLow"])
        self.assertIn(500, hres["ticksHigh"])
        self.assertTrue(len(hres["ticksTiny"]) >= 1)
        self.assertEqual(hres["umapSize"], 2)

    def test_phase4_sync_and_build_hardening(self):
        import io
        import urllib.error
        from unittest.mock import patch
        from sync import load_api_key, fetch_page, sync_language_models
        from build_charts import render_html

        # 1. export AA_API_KEY=... in .env
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('export AA_API_KEY="exp-key-123" # comment\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "exp-key-123")

        # 2. URLError and JSONDecodeError context in fetch_page
        def url_err_opener(req, timeout=20):
            raise urllib.error.URLError("dns failed")

        with self.assertRaises(RuntimeError) as ctx1:
            fetch_page("k", 3, opener=url_err_opener)
        self.assertIn("page 3", str(ctx1.exception))

        class BadJsonResp:
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b"{not-json"

        with self.assertRaises(RuntimeError) as ctx2:
            fetch_page("k", 4, opener=lambda req, timeout=20: BadJsonResp())
        self.assertIn("page 4", str(ctx2.exception))

        # 3. "data": null and total_pages=True / huge total_pages cap
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lm.json"
            rec = sync_language_models(
                "k",
                out_path=out,
                fetch_fn=lambda k, p: ({"data": None, "pagination": {"total_pages": True, "has_more": False}}, {}),
            )
            self.assertEqual(rec["count"], 0)

            # huge total_pages=1000 capped at 50
            pages_called = []
            def huge_fetch(k, p):
                pages_called.append(p)
                return ({"data": [], "pagination": {"total_pages": 1000, "has_more": True}}, {})

            with self.assertRaises(RuntimeError) as ctx3:
                sync_language_models("k", out_path=out, fetch_fn=huge_fetch)
            self.assertIn("max_pages=50", str(ctx3.exception))
            self.assertEqual(len(pages_called), 50)

        # 4. Temp-file cleanup on os.replace failure
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lm.json"
            with patch("sync.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    sync_language_models("k", out_path=out, fetch_fn=lambda k, p: ({"data": [], "pagination": {"has_more": False}}, {}))
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

        # 5. NaN / Inf sanitization and "data": null in render_html
        m_nan = self._make_model("n1", "NaN Model", float("nan"), float("inf"))
        with tempfile.TemporaryDirectory() as tmp:
            html_out = Path(tmp) / "charts.html"
            render_html({"data": None}, out_path=html_out)
            render_html({"data": [m_nan]}, out_path=html_out)
            html_text = html_out.read_text(encoding="utf-8")
            aa_data_json = re.search(
                r'<script id="aa-data" type="application/json">(.*?)</script>',
                html_text,
                re.S,
            ).group(1)
            parsed_aa = json.loads(aa_data_json)
            self.assertIsNone(parsed_aa["rows"][0]["intelligence_index"])
            self.assertIsNone(parsed_aa["rows"][0]["cost_per_task"])

    def test_ux_phase1_dot_aware_labels_zero_tick_and_theme_css(self):
        models = [
            self._make_model("g1", "Gemini 4 Neon (Medium)", 52.0, 0.50),
            self._make_model("g2", "Gemini 4 Hydrogen (High)", 52.4, 0.55),
            self._make_model("g3", "Gemini 4 Helium (Low)", 42.0, 0.05),
            self._make_model("z1", "Zero Free Model", 30.0, 0.0),
        ]
        res = self._run_chart_js(models, scale="log", label_mode="auto", include_zero=True)
        cost_plot = res["plots"]["chart-cost"]
        traces = cost_plot["traces"]
        anns = [a for a in cost_plot["layout"].get("annotations", []) if a.get("showarrow") is True]
        texts = [a["text"] for a in anns]
        # Both Gemini 4 Neon and Gemini 4 Hydrogen are placed via family leader-line annotations
        self.assertIn("Gemini 4 Neon", texts)
        self.assertIn("Gemini 4 Hydrogen", texts)
        neon_ann = next(a for a in anns if a["text"] == "Gemini 4 Neon")
        self.assertAlmostEqual(neon_ann["x"], math.log10(0.50), places=6)
        self.assertAlmostEqual(neon_ann["y"], 52.0, places=6)
        self.assertTrue(abs(neon_ann["ax"]) > 0 or abs(neon_ann["ay"]) > 0)
        # $0 log-floor tick is prepended when zero-cost models exist on log scale
        xaxis = cost_plot["layout"]["xaxis"]
        self.assertIn("$0", xaxis["ticktext"])
        self.assertEqual(xaxis["ticktext"][0], "$0")
        self.assertLess(xaxis["tickvals"][0], 0.05)
        # Colorbar styling & color-scheme CSS
        speed_trace = [t for t in traces if t.get("name") == "Models"][0]
        self.assertEqual(speed_trace["marker"]["colorbar"]["thickness"], 13)
        self.assertEqual(speed_trace["marker"]["colorbar"]["outlinewidth"], 0)
        from build_charts import render_html
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn("color-scheme: dark;", html_text)
        self.assertIn("color-scheme: light;", html_text)

    def test_ux_phase2_controls_jump_nav_provider_search_and_theme_storage(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("m1", "Alpha", 50.0, 0.2)
        m1["model_creator"] = {"id": "c1", "name": "Google"}
        m2 = self._make_model("m2", "Beta", 45.0, 0.1)
        m2["model_creator"] = {"id": "c2", "name": "OpenAI"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": [m1, m2]}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        for marker in ('class="jump-nav"', 'id="provider-search"', 'id="active-filters-bar"', 'id="model-count-badge"', 'id="toggle-controls"'):
            self.assertIn(marker, html_text)
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        harness = f"""
const els = {{}};
const store = {{ aa_free_tier_theme_v1: "light" }};
global.localStorage = {{
  getItem(k) {{ return k in store ? store[k] : null; }},
  setItem(k, v) {{ store[k] = String(v); }},
}};
function mkEl(id) {{
  const el = {{
    id, value: "", checked: false, hidden: false, disabled: false, textContent: "", innerHTML: "",
    style: {{}}, children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(t, fn) {{ (this.listeners[t] ||= []).push(fn); }},
    on(t, fn) {{ (this.listeners[t] ||= []).push(fn); }},
    querySelectorAll() {{ return []; }},
    setAttribute() {{}},
  }};
  return el;
}}
for (const id of [
  "creator-filter","date-filter","scale-filter","zero-filter","color-mode","label-mode",
  "search-filter","wait-metric","min-ii-filter","theme-toggle","reset-filters",
  "summary-meta","note-cost","note-cost-time","note-wait","note-blended","chart-cost","chart-cost-time","chart-wait",
  "chart-blended","chart-capabilities","chart-timeline","chart-latency-cache",
  "inspector-cost","inspector-cost-time","inspector-wait","inspector-blended","inspector-timeline",
  "show-family-lines","preset-filter","exclude-models","toggle-exclusions","exclusion-panel",
  "provider-checkboxes","provider-search","providers-all","providers-none","last-clicked-action",
  "save-preset-name","save-preset-btn","delete-preset-btn","active-filters-bar","model-count-badge",
  "toggle-controls","controls-bar","creator-override-note"
]) els[id] = mkEl(id);
els["scale-filter"].value = "log";
els["zero-filter"].checked = true;
els["color-mode"].value = "speed";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["theme-toggle"].value = "dark";
els["creator-filter"].value = "__ALL__";
els["preset-filter"].value = "__NONE__";
const aaData = {json.dumps({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "rows": [
    {"id": "m1", "name": "Alpha", "creator": "Google", "release_date": "2026-09-01", "intelligence_index": 50.0, "cost_per_task": 0.2, "blended_price_3_to_1": 1.0, "output_tps": 80.0, "ttft_s": 0.5, "ttfat_s": 1.0, "thinking_wait_s": 0.5, "cache_discount_pct": 50.0, "price_1m_input": 1.0},
    {"id": "m2", "name": "Beta", "creator": "OpenAI", "release_date": "2026-09-02", "intelligence_index": 45.0, "cost_per_task": 0.1, "blended_price_3_to_1": 0.5, "output_tps": 90.0, "ttft_s": 0.4, "ttfat_s": 0.8, "thinking_wait_s": 0.4, "cache_discount_pct": 40.0, "price_1m_input": 1.0}
], "capabilities": []})};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{
    if (id === "aa-data") return {{ textContent: JSON.stringify(aaData) }};
    return els[id] || null;
  }},
  createElement(tag) {{ return mkEl(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  addEventListener() {{}},
}};
global.Plotly = {{ newPlot() {{}}, restyle() {{}} }};
{js}
const restoredTheme = els["theme-toggle"].value;
const deleteDisabledInitially = els["delete-preset-btn"].disabled;
els["provider-search"].value = "goog";
els["provider-search"].listeners.input[0]();
const providerHiddenStates = els["provider-checkboxes"].children.map(l => ({{ text: l.children[1].textContent.trim(), hidden: l.hidden }}));
els["creator-filter"].value = "Google";
els["creator-filter"].listeners.change[0]();
const chipTexts = els["active-filters-bar"].children.map(c => c.textContent);
console.log(JSON.stringify({{ restoredTheme, deleteDisabledInitially, providerHiddenStates, chipTexts }}));
"""
        proc = subprocess.run(["node"], input=harness, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["restoredTheme"], "light")
        self.assertTrue(out["deleteDisabledInitially"])
        self.assertEqual(out["providerHiddenStates"], [
            {"text": "Google (1)", "hidden": False},
            {"text": "OpenAI (1)", "hidden": True},
        ])
        self.assertIn("× Creator: Google", out["chipTexts"])

    def test_ux_phase3_pinned_inspector_timeline_search_and_empty_states(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("m1", "Alpha (High)", 50.0, 0.2)
        m1["model_creator"] = {"id": "c1", "name": "Google"}
        m2 = self._make_model("m2", "Beta (Low)", 45.0, 0.1)
        m2["model_creator"] = {"id": "c2", "name": "OpenAI"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": [m1, m2]}, out_path=out)
            js = re.findall(r"<script>(.*?)</script>", out.read_text(encoding="utf-8"), re.S)[-1]
        harness = f"""
const els = {{}};
const PLOTS = {{}};
const docListeners = {{}};
function mkEl(id) {{
  return {{
    id, value: "", checked: false, hidden: false, disabled: false, textContent: "", innerHTML: "", className: "",
    style: {{}}, children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(t, fn) {{ (this.listeners[t] ||= []).push(fn); }},
    on(t, fn) {{ (this.listeners[t] ||= []).push(fn); }},
    querySelectorAll() {{ return []; }},
    setAttribute() {{}},
  }};
}}
for (const id of [
  "creator-filter","date-filter","scale-filter","zero-filter","color-mode","label-mode",
  "search-filter","wait-metric","min-ii-filter","theme-toggle","reset-filters",
  "summary-meta","note-cost","note-cost-time","note-wait","note-blended","chart-cost","chart-cost-time","chart-wait",
  "chart-blended","chart-capabilities","chart-timeline","chart-latency-cache",
  "inspector-cost","inspector-cost-time","inspector-wait","inspector-blended","inspector-timeline",
  "show-family-lines","preset-filter","exclude-models","toggle-exclusions","exclusion-panel",
  "provider-checkboxes","providers-all","providers-none","last-clicked-action"
]) els[id] = mkEl(id);
els["scale-filter"].value = "log";
els["zero-filter"].checked = true;
els["color-mode"].value = "speed";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["theme-toggle"].value = "dark";
els["creator-filter"].value = "__ALL__";
els["preset-filter"].value = "__NONE__";
const aaData = {json.dumps({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "rows": [
    {"id": "m1", "name": "Alpha (High)", "creator": "Google", "release_date": "2026-09-01", "intelligence_index": 50.0, "cost_per_task": 0.2, "blended_price_3_to_1": 1.0, "output_tps": 80.0, "ttft_s": 0.5, "ttfat_s": 1.0, "thinking_wait_s": 0.5, "cache_discount_pct": 50.0, "price_1m_input": 1.0},
    {"id": "m2", "name": "Beta (Low)", "creator": "OpenAI", "release_date": "2026-09-02", "intelligence_index": 45.0, "cost_per_task": 0.1, "blended_price_3_to_1": 0.5, "output_tps": 90.0, "ttft_s": 0.4, "ttfat_s": 0.8, "thinking_wait_s": 0.4, "cache_discount_pct": 40.0, "price_1m_input": 1.0}
], "capabilities": []})};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{
    if (id === "aa-data") return {{ textContent: JSON.stringify(aaData) }};
    return els[id] || null;
  }},
  createElement(tag) {{ return mkEl(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  addEventListener(t, fn) {{ (docListeners[t] ||= []).push(fn); }},
}};
global.Plotly = {{
  newPlot(id, traces, layout) {{ if (els[id]) els[id].listeners = {{}}; PLOTS[id] = {{ traces, layout }}; }},
  restyle() {{}},
}};
{js}
// 1. Timeline search dimming
els["search-filter"].value = "Alpha";
els["search-filter"].listeners.input[0]();
const tlGoogleOp = PLOTS["chart-timeline"].traces.find(t => t.name === "Google").marker.opacity;
const tlOpenAIOp = PLOTS["chart-timeline"].traces.find(t => t.name === "OpenAI").marker.opacity;

// 2. Click pins inspector, unhover preserves pin, Escape unpins
const datumCost = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata[0];
els["chart-cost"].listeners.plotly_click[0]({{ points: [{{ customdata: datumCost }}] }});
const pinnedClass = els["inspector-cost"].className;
const pinBtns = els["inspector-cost"].children[0].children.map(b => b.textContent);
els["chart-cost"].listeners.plotly_unhover[0]();
const afterUnhoverHTML = els["inspector-cost"].innerHTML;
docListeners.keydown[0]({{ key: "Escape" }});
const afterEscHTML = els["inspector-cost"].innerHTML;

// 3. Empty state annotation when all rows filtered out
els["min-ii-filter"].value = "999";
els["min-ii-filter"].listeners.change[0]();
const emptyCostAnn = PLOTS["chart-cost"].layout.annotations[0].text;
const emptyTlAnn = PLOTS["chart-timeline"].layout.annotations[0].text;

console.log(JSON.stringify({{ tlGoogleOp, tlOpenAIOp, pinnedClass, pinBtns, afterUnhoverHTML, afterEscHTML, emptyCostAnn, emptyTlAnn }}));
"""
        proc = subprocess.run(["node"], input=harness, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["tlGoogleOp"], [0.95])
        self.assertEqual(out["tlOpenAIOp"], [0.16])
        self.assertIn("is-pinned", out["pinnedClass"])
        self.assertIn("Unpin", out["pinBtns"])
        self.assertIn("Alpha (High)", out["afterUnhoverHTML"])
        self.assertIn("Hover a point", out["afterEscHTML"])
        self.assertEqual(out["emptyCostAnn"], "No models match current filters")
        self.assertEqual(out["emptyTlAnn"], "No models match current filters")

    def test_ux_phase4_sort_model_rows_and_csv_export(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn('id="table-card"', html_text)
        self.assertIn('id="model-table"', html_text)
        self.assertIn('id="export-csv-btn"', html_text)
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const rows = [
  {{ name: 'Model, "Quoted"', creator: 'LabA', release_date: '2026-09-01', intelligence_index: null, cost_per_task: 0.2, blended_price_3_to_1: 1.5, output_tps: 50, ttfat_s: 1.2, ttft_s: 0.4, cache_discount_pct: 25 }},
  {{ name: 'Model Low', creator: 'LabB', release_date: '2026-09-02', intelligence_index: 20, cost_per_task: 0.1, blended_price_3_to_1: 0.5, output_tps: 80, ttfat_s: 0.8, ttft_s: 0.2, cache_discount_pct: null }},
  {{ name: 'Model High', creator: 'LabC', release_date: '2026-09-03', intelligence_index: 55, cost_per_task: 0.5, blended_price_3_to_1: 2.0, output_tps: 40, ttfat_s: 2.0, ttft_s: 0.5, cache_discount_pct: 50 }},
];
const descOrder = sortModelRows(rows, "intelligence_index", "desc").map(r => r.name);
const ascOrder = sortModelRows(rows, "intelligence_index", "asc").map(r => r.name);
const csv = buildFilteredCsv(rows);
console.log(JSON.stringify({{ descOrder, ascOrder, csv }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["descOrder"], ["Model High", "Model Low", 'Model, "Quoted"'])
        self.assertEqual(out["ascOrder"], ["Model Low", "Model High", 'Model, "Quoted"'])
        self.assertIn('"Model, ""Quoted"""', out["csv"])
        self.assertTrue(out["csv"].startswith("Model,Creator,Release Date,Intelligence Index,"))

    def test_perf_phase1_svg_hover_overlay_cleanup_and_inspector_copy(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        def mk(mid, name, ii, cost, cname):
            m = self._make_model(mid, name, ii, cost)
            m["model_creator"] = {"id": cname.lower(), "name": cname}
            return m
        m1 = mk("a1", "Alpha (Low)", 40.0, 0.2, "LabA")
        m2 = mk("a2", "Alpha (High)", 50.0, 0.5, "LabA")
        m3 = mk("b1", "Beta (Low)", 45.0, 0.3, "LabB")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 3, "data": [m1, m2, m3]}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn("hoverdistance: 14", html_text)
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const mkSvgNode = tag => ({{
  tagName: tag, attrs: {{}}, style: {{ opacity: "" }}, children: [],
  setAttribute(k, v) {{ this.attrs[k] = String(v); }},
  getAttribute(k) {{ return this.attrs[k]; }},
  appendChild(c) {{ this.children.push(c); return c; }},
  replaceChildren(...nodes) {{ this.children = nodes; }},
  querySelector(sel) {{
    if (sel === ".aa-hover-family-layer") return this.children.find(c => c.attrs && c.attrs.class === "aa-hover-family-layer") || null;
    return null;
  }},
  querySelectorAll(sel) {{
    if (sel === "g.trace") return this._traceEls || [];
    if (sel === "path.point") return this._ptEls || [];
    return [];
  }},
}});
const scatterLayer = mkSvgNode("g");
const pt1 = Object.assign(mkSvgNode("path"), {{ __data__: {{ i: 0 }} }});
const pt2 = Object.assign(mkSvgNode("path"), {{ __data__: {{ i: 1 }} }});
const pt3 = Object.assign(mkSvgNode("path"), {{ __data__: {{ i: 2 }} }});
const traceEl = Object.assign(mkSvgNode("g"), {{ __data__: [{{ trace: {{ index: 1 }} }}], _ptEls: [pt1, pt2, pt3] }});
scatterLayer._traceEls = [traceEl];
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", innerHTML: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter(f => f !== fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
    querySelector(sel) {{ return sel === ".scatterlayer" ? scatterLayer : null; }},
    _fullLayout: {{ xaxis: {{ d2p: v => v * 100 }}, yaxis: {{ d2p: v => 400 - v * 5 }} }},
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
let restyleCalls = 0;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return {{ tagName: tag, value: "", textContent: "", attrs: {{}}, children: [], listeners: {{}}, setAttribute(k, v) {{ this.attrs[k] = String(v); }}, getAttribute(k) {{ return this.attrs[k]; }}, appendChild(c) {{ this.children.push(c); }}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
  createElementNS(_ns, tag) {{ return mkSvgNode(tag); }},
}};
global.Plotly = {{
  newPlot(id, traces, layout) {{ if (els[id]) els[id].listeners = {{}}; PLOTS[id] = {{ traces, layout }}; }},
  restyle() {{ restyleCalls += 1; }},
}};
{js}
const datumA = PLOTS["chart-cost"].traces.find(t => t.name === "Models").customdata[0];
els["chart-cost"].listeners.plotly_hover[0]({{ points: [{{ customdata: datumA }}] }});
const opHovered = [pt1.style.opacity, pt2.style.opacity, pt3.style.opacity];
const overlayChildrenHovered = scatterLayer.querySelector(".aa-hover-family-layer").children.map(c => c.tagName);
const inspHovered = els["inspector-cost"].innerHTML;
els["chart-cost"].listeners.plotly_relayout[0]();
const opAfterRelayout = [pt1.style.opacity, pt2.style.opacity, pt3.style.opacity];
const overlayAfterRelayout = scatterLayer.querySelector(".aa-hover-family-layer").children.length;
els["chart-cost"].listeners.plotly_hover[0]({{ points: [{{ customdata: datumA }}] }});
els["chart-cost"].listeners.mouseleave[0]();
const opAfterLeave = [pt1.style.opacity, pt2.style.opacity, pt3.style.opacity];
els["chart-cost"].listeners.plotly_click[0]({{ points: [{{ customdata: datumA }}] }});
const inspPinned = els["inspector-cost"].innerHTML;
console.log(JSON.stringify({{ restyleCalls, opHovered, overlayChildrenHovered, inspHovered, opAfterRelayout, overlayAfterRelayout, opAfterLeave, inspPinned }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["restyleCalls"], 0)
        self.assertEqual(out["opHovered"], ["1", "1", "0.12"])
        self.assertEqual(out["overlayChildrenHovered"], ["path", "circle", "text", "circle", "text"])
        self.assertIn("Click to pin actions", out["inspHovered"])
        self.assertEqual(out["opAfterRelayout"], ["", "", ""])
        self.assertEqual(out["overlayAfterRelayout"], 0)
        self.assertEqual(out["opAfterLeave"], ["", "", ""])
        self.assertIn("Pinned", out["inspPinned"])

    def test_perf_phase2_react_merged_family_lines_scoped_redraw_and_debounce(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        def mk(mid, name, ii, cost, cname):
            m = self._make_model(mid, name, ii, cost)
            m["model_creator"] = {"id": cname.lower(), "name": cname}
            return m
        models = [
            mk("a1", "Alpha (Low)", 40.0, 0.2, "OpenAI"),
            mk("a2", "Alpha (High)", 50.0, 0.5, "OpenAI"),
            mk("b1", "Beta (Low)", 42.0, 0.3, "OpenAI"),
            mk("b2", "Beta (High)", 55.0, 0.7, "OpenAI"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 4, "data": models}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", innerHTML: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "creator";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
const callLog = [];
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return {{ tagName: tag, value: "", textContent: "", attrs: {{}}, children: [], listeners: {{}}, setAttribute(k, v) {{ this.attrs[k] = String(v); }}, getAttribute(k) {{ return this.attrs[k]; }}, appendChild(c) {{ this.children.push(c); }}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
}};
global.Plotly = {{
  react(id, traces, layout) {{ callLog.push({{ fn: "react", id, rev: layout.datarevision }}); PLOTS[id] = {{ traces, layout }}; }},
  newPlot(id, traces, layout) {{ callLog.push({{ fn: "newPlot", id }}); PLOTS[id] = {{ traces, layout }}; }},
}};
{js}
const initLog = [...callLog];
callLog.length = 0;
els["wait-metric"].value = "est_500_tok_s";
els["wait-metric"].listeners.change[0]();
const waitScopeIds = callLog.map(c => c.id);
callLog.length = 0;
els["scale-filter"].value = "linear";
els["scale-filter"].listeners.change[0]();
const scaleScopeIds = callLog.map(c => c.id);
const openaiLines = PLOTS["chart-cost"].traces.filter(t => t.mode === "lines" && t.showlegend === false && t.name !== "__hover_family_line");
// Test debounceIfBrowser in simulated browser mode
global.window = {{}};
let debCount = 0;
const debFn = debounceIfBrowser(() => {{ debCount += 1; }}, 100);
debFn(); debFn(); debFn();
setTimeout(() => {{
  console.log(JSON.stringify({{
    initUsesReact: initLog.every(c => c.fn === "react"),
    revs: initLog.map(c => c.rev),
    waitScopeIds,
    scaleScopeIds,
    mergedLineCount: openaiLines.length,
    mergedLineX: openaiLines[0].x,
    debCount,
  }}));
}}, 140);
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertTrue(out["initUsesReact"])
        self.assertEqual(out["revs"], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(out["waitScopeIds"], ["chart-cost-time", "chart-wait"])
        self.assertEqual(out["scaleScopeIds"], ["chart-cost", "chart-blended", "chart-cost-time", "chart-wait"])
        self.assertEqual(out["mergedLineCount"], 1)
        self.assertEqual(out["mergedLineX"], [0.2, 0.5, None, 0.3, 0.7])
        self.assertEqual(out["debCount"], 1)

    def test_perf_phase3_table_delegation_pagination_and_scroll_css(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = [self._make_model(f"m-{i}", f"Model {i}", 10.0 + (i % 50), 0.1 + i * 0.01) for i in range(150)]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 150, "data": models}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertNotIn("backdrop-filter", html_text)
        self.assertIn('id="table-show-all-btn"', html_text)
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", className: "", attrs: {{}}, children: [], listeners: {{}}, parentNode: null,
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k]; }},
    appendChild(c) {{ c.parentNode = this; this.children.push(c); return c; }},
    replaceChildren(...nodes) {{
      this.children = [];
      for (const n of nodes) {{
        if (n.tagName === "#frag") this.children.push(...n.children);
        else this.children.push(n);
      }}
    }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createDocumentFragment() {{ return mkNode("#frag"); }},
}};
global.Plotly = {{ react() {{}}, newPlot() {{}} }};
{js}
const tbody = els["model-table-body"];
const initialRows = tbody.children.length;
const footerHiddenInitial = els["table-footer"].hidden;
const showAllText = els["table-show-all-btn"].textContent;
els["table-show-all-btn"].listeners.click[0]();
const expandedRows = tbody.children.length;
const footerHiddenAfterExpand = els["table-footer"].hidden;
const firstRowHideBtn = tbody.children[0].children[tbody.children[0].children.length - 1].children[0];
const hiddenModelName = firstRowHideBtn.getAttribute("data-name");
tbody.listeners.click[0]({{ target: firstRowHideBtn }});
const excludeAfterDelegatedHide = els["exclude-models"].value;
console.log(JSON.stringify({{ initialRows, footerHiddenInitial, showAllText, expandedRows, footerHiddenAfterExpand, hiddenModelName, excludeAfterDelegatedHide }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["initialRows"], 100)
        self.assertFalse(out["footerHiddenInitial"])
        self.assertIn("150 models", out["showAllText"])
        self.assertEqual(out["expandedRows"], 150)
        self.assertTrue(out["footerHiddenAfterExpand"])
        self.assertIn(out["hiddenModelName"], out["excludeAfterDelegatedHide"])

    def test_polish_phase1_compact_inspector_preset_and_header(self):
        from build_charts import render_html

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn('id="pareto-only"', html_text)
        self.assertIn('<option value="__NONE__" selected>None</option>', html_text)
        self.assertIn(".jump-nav a.is-active", html_text)
        self.assertIn("inspector-text", html_text)

    def test_polish_phase2_speed_clamp_frontier_labels_and_line_dimming(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = []
        for i in range(21):
            m = self._make_model(f"s-{i}", f"SpeedModel {i} (Low)", 20.0 + i * 2.0, 0.1 + i * 0.1)
            m["model_creator"] = {"id": "laba", "name": "LabA"}
            m["performance_v3"]["mean_output_tokens_per_second"] = 10.0 if i == 0 else (750.0 if i == 20 else 50.0 + i * 10.0)
            models.append(m)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": len(models), "data": models}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const mkSvgNode = tag => ({{
  tagName: tag, attrs: {{}}, style: {{ opacity: "" }}, children: [],
  setAttribute(k, v) {{ this.attrs[k] = String(v); }},
  getAttribute(k) {{ return this.attrs[k]; }},
  appendChild(c) {{ this.children.push(c); return c; }},
  replaceChildren(...nodes) {{ this.children = nodes; }},
  querySelector(sel) {{
    if (sel === ".aa-hover-family-layer") return this.children.find(c => c.attrs && c.attrs.class === "aa-hover-family-layer") || null;
    return null;
  }},
  querySelectorAll(sel) {{
    if (sel === "g.trace") return this._traceEls || [];
    if (sel === "path.point") return this._ptEls || [];
    if (sel === "path.js-line") return this._lineEls || [];
    return [];
  }},
}});
const scatterLayer = mkSvgNode("g");
const paretoLine = mkSvgNode("path");
const famLine = mkSvgNode("path");
const paretoTraceEl = Object.assign(mkSvgNode("g"), {{ __data__: [{{ trace: {{ index: 0, mode: "lines", name: "Pareto Frontier" }} }}], _lineEls: [paretoLine] }});
const famTraceEl = Object.assign(mkSvgNode("g"), {{ __data__: [{{ trace: {{ index: 99, mode: "lines", name: "LabA · SpeedModel" }} }}], _lineEls: [famLine] }});
scatterLayer._traceEls = [paretoTraceEl, famTraceEl];
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", innerHTML: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeEventListener() {{}},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
    querySelector(sel) {{ return sel === ".scatterlayer" ? scatterLayer : null; }},
    _fullLayout: {{ xaxis: {{ d2p: v => v * 100 }}, yaxis: {{ d2p: v => 400 - v * 5 }} }},
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return {{ tagName: tag, value: "", textContent: "", attrs: {{}}, children: [], listeners: {{}}, setAttribute(k, v) {{ this.attrs[k] = String(v); }}, getAttribute(k) {{ return this.attrs[k]; }}, appendChild(c) {{ this.children.push(c); }}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
  createElementNS(_ns, tag) {{ return mkSvgNode(tag); }},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const modelsTrace = PLOTS["chart-cost"].traces.find(t => t.name === "Models");
const datum = modelsTrace.customdata[0];
applyFamilyHoverVisual(els["chart-cost"], els["chart-cost"].__aaHoverState, datum);
const hoveredFamLineOp = famLine.style.opacity;
const hoveredParetoLineOp = paretoLine.style.opacity;
applyFamilyHoverVisual(els["chart-cost"], els["chart-cost"].__aaHoverState, null);
const clearedFamLineOp = famLine.style.opacity;
const frontierLbl = placeLabels(
  [{{ id: "f1", name: "Frontier Model", x: 0.5, y: 50 }}],
  "x", "y", "linear",
  {{ xMin: 0, xMax: 1, yMin: 0, yMax: 100 }},
  [{{ id: "f1", x: 0.5, y: 50 }}],
  new Set(["f1"])
);
console.log(JSON.stringify({{
  cauto: modelsTrace.marker.cauto,
  cmin: modelsTrace.marker.cmin,
  cmax: modelsTrace.marker.cmax,
  hoveredFamLineOp,
  hoveredParetoLineOp,
  clearedFamLineOp,
  frontierPos: frontierLbl[0].textposition,
}}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertIs(out["cauto"], False)
        self.assertLess(out["cmin"], 100)
        self.assertLess(out["cmax"], 750)
        self.assertEqual(out["hoveredFamLineOp"], "0.08")
        self.assertEqual(out["hoveredParetoLineOp"], "")
        self.assertEqual(out["clearedFamLineOp"], "")
        self.assertEqual(out["frontierPos"], "top left")

    def test_polish_phase3_pareto_only_and_hash_state_roundtrip(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = [
            self._make_model("p1", "Frontier Low", 30.0, 0.2),
            self._make_model("d1", "Dominated", 20.0, 0.8),
            self._make_model("p2", "Frontier High", 50.0, 1.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 3, "data": models}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkEl(id) {{
  return els[id] = els[id] || {{
    id, value: "", checked: true, textContent: "", innerHTML: "", children: [], listeners: {{}},
    appendChild(c) {{ this.children.push(c); }},
    replaceChildren(...nodes) {{ this.children = nodes; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
  }};
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["pareto-only"] = Object.assign(mkEl("pareto-only"), {{ type: "checkbox", checked: true }});
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return {{ tagName: tag, value: "", textContent: "", attrs: {{}}, children: [], listeners: {{}}, setAttribute(k, v) {{ this.attrs[k] = String(v); }}, getAttribute(k) {{ return this.attrs[k]; }}, appendChild(c) {{ this.children.push(c); }}, addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }} }}; }},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const modelsTrace = PLOTS["chart-cost"].traces.find(t => t.name === "Models");
const defaultHash = serializeFilterState({{ creator: "__ALL__", scale: "log", zero: false, wait: "e2e_s", color: "speed", labels: "auto", lines: true, pareto: false, preset: "__NONE__" }});
const customHash = serializeFilterState({{ creator: "OpenAI", minII: "35", pareto: true, zero: true, lines: false, exclProv: ["Meta", "Z AI"] }});
const parsed = parseFilterStateHash(customHash);
console.log(JSON.stringify({{ paretoOpacities: modelsTrace.marker.opacity, defaultHash, customHash, parsed }}));
"""
        proc = subprocess.run(["node"], input=script, capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["paretoOpacities"], [1.0, 0.1, 1.0])
        self.assertEqual(out["defaultHash"], "")
        self.assertIn("creator=OpenAI", out["customHash"])
        self.assertEqual(out["parsed"]["creator"], "OpenAI")
        self.assertIs(out["parsed"]["pareto"], True)
        self.assertIs(out["parsed"]["zero"], True)
        self.assertIs(out["parsed"]["lines"], False)
        self.assertEqual(out["parsed"]["exclProv"], ["Meta", "Z AI"])

    def test_audit_phase1_family_labels_leader_lines_and_multi_anchor(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")

        def mk(mid, name, creator, ii, cost):
            m = self._make_model(mid, name, ii, cost)
            m["model_creator"] = {"id": creator.lower(), "name": creator}
            return m

        models = [
            mk("t1", "GPT-6.1 Terra (Low)", "OpenAI", 30.0, 0.08),
            mk("t2", "GPT-6.1 Terra (Medium)", "OpenAI", 42.0, 0.25),
            mk("t3", "GPT-6.1 Terra (High)", "OpenAI", 51.0, 0.70),
            mk("n1", "Gemini 4 Neon (Low)", "Google", 44.0, 0.90),
            mk("n2", "Gemini 4 Neon (High)", "Google", 50.0, 2.00),
            mk("s1", "Gemini 3.5 Flash-Lite", "Google", 12.0, 0.65),
        ]
        res_log = self._run_chart_js(models, scale="log", label_mode="auto")
        anns_log = [a for a in res_log["plots"]["chart-cost"]["layout"]["annotations"] if a.get("showarrow") is True]
        texts_log = [a["text"] for a in anns_log]
        # Exactly 1 label per family, including non-Pareto (Gemini 4 Neon) and single-point (Gemini 3.5 Flash-Lite)
        self.assertEqual(len(texts_log), len(set(texts_log)))
        self.assertEqual(set(texts_log), {"GPT-6.1 Terra", "Gemini 4 Neon", "Gemini 3.5 Flash-Lite"})
        terra_ann = next(a for a in anns_log if a["text"] == "GPT-6.1 Terra")
        self.assertAlmostEqual(terra_ann["x"], math.log10(0.70), places=6)

        res_lin = self._run_chart_js(models, scale="linear", label_mode="auto")
        anns_lin = [a for a in res_lin["plots"]["chart-cost"]["layout"]["annotations"] if a.get("showarrow") is True]
        terra_lin = next(a for a in anns_lin if a["text"] == "GPT-6.1 Terra")
        self.assertAlmostEqual(terra_lin["x"], 0.70, places=6)

        # Verify placeFamilyLabels zero-overlap and multi-anchor fallback (to Low endpoint when Max is boxed in)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "x", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{ documentElement: {{ setAttribute() {{}} }}, getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }} }};
{fn_code}
const rows = [];
for (let i = 0; i < 6; i++) {{
  rows.push({{ id: "c" + i, name: "Cluster " + i, creator: "OpenAI", intelligence_index: 50 + (i % 2) * 0.2, cost_per_task: 5.0 + i * 0.01 }});
}}
rows.push({{ id: "m-max", name: "AnchorTest (Max)", creator: "Google", intelligence_index: 50.1, cost_per_task: 5.02 }});
rows.push({{ id: "m-low", name: "AnchorTest (Low)", creator: "Google", intelligence_index: 20.0, cost_per_task: 0.2 }});
preprocessRows(rows);
const fams = buildFamilyLabelCandidates(rows, new Set(), "", () => false, r => r.cost_per_task);
const placed = placeFamilyLabels(fams, "cost_per_task", "intelligence_index", "linear", {{ xMin: 0, xMax: 6, yMin: 10, yMax: 60, plotX: r => r.cost_per_task }}, rows);
let overlaps = 0;
for (let i = 0; i < placed.length; i++) {{
  for (let j = i + 1; j < placed.length; j++) {{
    const a = placed[i].box, b = placed[j].box;
    if (!(a.x1 < b.x0 - 3.9 || a.x0 > b.x1 + 3.9 || a.y1 < b.y0 - 3.9 || a.y0 > b.y1 + 3.9)) overlaps++;
  }}
}}
const anchorTestPlaced = placed.find(p => p.label === "AnchorTest");
console.log(JSON.stringify({{ overlaps, anchorTestId: anchorTestPlaced && anchorTestPlaced.row.id }}));
"""
        out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["overlaps"], 0)
        self.assertIsNotNone(out["anchorTestId"])

    def test_audit_phase2_creator_legend_palette_separation_and_swatches(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("o1", "GPT-6.2 (Low)", 45.0, 0.2)
        m1["model_creator"] = {"id": "o", "name": "OpenAI"}
        m2 = self._make_model("o2", "GPT-6.2 (High)", 55.0, 0.9)
        m2["model_creator"] = {"id": "o", "name": "OpenAI"}
        m3 = self._make_model("d1", "DeepSeek V4", 50.0, 0.5)
        m3["model_creator"] = {"id": "d", "name": "DeepSeek"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "x", "tier": "free", "intelligence_index_version": 5, "count": 3, "data": [m1, m2, m3]}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k]; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners() {{}}
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "creator";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(txt) {{ return mkNode("#text"); }},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const creatorLines = PLOTS["chart-cost"].traces.filter(t => t.mode === "lines" && t.legendgroup === "OpenAI");
const creatorMarkers = PLOTS["chart-cost"].traces.filter(t => t.mode === "markers" && t.legendgroup === "OpenAI");
const swatchesDark = els["provider-checkboxes"].children.map(lbl => {{
  const sw = lbl.children.find(c => c.className === "provider-swatch");
  return [sw.getAttribute("data-swatch-creator"), sw.style.backgroundColor];
}});
els["theme-toggle"].value = "light";
els["theme-toggle"].listeners.change[0]();
const swatchesLight = els["provider-checkboxes"].children.map(lbl => {{
  const sw = lbl.children.find(c => c.className === "provider-swatch");
  return [sw.getAttribute("data-swatch-creator"), sw.style.backgroundColor];
}});
const hexToRgb = h => [parseInt(h.slice(1,3),16), parseInt(h.slice(3,5),16), parseInt(h.slice(5,7),16)];
const minDist = pal => {{
  const cols = AA_FRONTIER_COMPANIES.map(c => hexToRgb(pal[c]));
  let m = Infinity;
  for (let i = 0; i < cols.length; i++) for (let j = i + 1; j < cols.length; j++) {{
    const d = Math.hypot(cols[i][0]-cols[j][0], cols[i][1]-cols[j][1], cols[i][2]-cols[j][2]);
    if (d < m) m = d;
  }}
  return m;
}};
console.log(JSON.stringify({{
  creatorLineShowLegend: creatorLines[0].showlegend,
  creatorMarkerCount: creatorMarkers.length,
  swatchesDark: Object.fromEntries(swatchesDark),
  swatchesLight: Object.fromEntries(swatchesLight),
  minDistDark: minDist(CREATOR_PALETTE_DARK),
  minDistLight: minDist(CREATOR_PALETTE_LIGHT),
}}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertIs(out["creatorLineShowLegend"], False)
        self.assertEqual(out["creatorMarkerCount"], 1)
        self.assertEqual(out["swatchesDark"]["OpenAI"], "#f8fafc")
        self.assertEqual(out["swatchesLight"]["OpenAI"], "#111827")
        self.assertGreaterEqual(out["minDistDark"], 60.0)
        self.assertGreaterEqual(out["minDistLight"], 60.0)

    def test_audit_phase3_hover_effort_badges_pin_persist_preset_ui_and_titles(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = []
        for i in range(10):
            m = self._make_model(f"o-{i}", f"GPT-6.2 Astra ({['Low','Medium','High','Xhigh','Max'][i % 5]})" if i < 3 else f"OtherLab {i}", 40.0 + i, 0.2 + i * 0.2)
            m["model_creator"] = {"id": "o" if i < 3 else f"x{i}", "name": "OpenAI" if i < 3 else f"Lab{i}"}
            m["performance_v3"]["mean_output_tokens_per_second"] = 50.0 + i * 20.0
            models.append(m)
        m_based = self._make_model("hb-1", "HyperNova 60B 2605 (High, Based on gpt-oss-120b)", 38.0, 0.3)
        m_based["model_creator"] = {"id": "m", "name": "Multiverse Computing"}
        models.append(m_based)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "x", "tier": "free", "intelligence_index_version": 5, "count": len(models), "data": models}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const mkSvgNode = tag => ({{
  tagName: tag, attrs: {{}}, style: {{ opacity: "" }}, children: [], textContent: "",
  setAttribute(k, v) {{ this.attrs[k] = String(v); }},
  getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
  appendChild(c) {{ this.children.push(c); return c; }},
  replaceChildren(...nodes) {{ this.children = nodes; }},
  querySelector(sel) {{
    if (sel === ".aa-hover-family-layer") return this.children.find(c => c.attrs && c.attrs.class === "aa-hover-family-layer") || null;
    return null;
  }},
  querySelectorAll() {{ return []; }},
}});
const scatterLayer = mkSvgNode("g");
const ann0 = Object.assign(mkSvgNode("g"), {{ attrs: {{ "data-index": "0" }} }});
const ann1 = Object.assign(mkSvgNode("g"), {{ attrs: {{ "data-index": "1" }} }});
const sweetAnn = Object.assign(mkSvgNode("g"), {{ attrs: {{ "data-index": "99" }} }});
function mkNode(tag) {{
  const cls = new Set();
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    classList: {{
      toggle(c, force) {{ if (force) cls.add(c); else cls.delete(c); }},
      contains(c) {{ return cls.has(c); }},
    }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
    querySelector(sel) {{ return sel === ".scatterlayer" ? scatterLayer : null; }},
    querySelectorAll(sel) {{ return sel.includes("annotation") ? [ann0, ann1, sweetAnn] : []; }},
    _fullLayout: {{ xaxis: {{ d2p: v => v * 100 }}, yaxis: {{ d2p: v => 400 - v * 5 }} }},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "linear";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "big3";
els["show-family-lines"].checked = false;
const docListeners = {{}};
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  createElementNS(_ns, tag) {{ return mkSvgNode(tag); }},
  addEventListener(ev, fn) {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const speedTitle = PLOTS["chart-cost"].layout.title.text;
const chipTexts = els["active-filters-bar"].children.map(c => c.textContent);
const maskedOpenAI = els["provider-checkboxes"].children.find(l => l.children[0].value === "OpenAI").classList.contains("is-preset-masked");
const maskedLab3 = els["provider-checkboxes"].children.find(l => l.children[0].value === "Lab3").classList.contains("is-preset-masked");

// Switch to full dataset + creator mode to test colorbar clamping & title switch
els["preset-filter"].value = "__NONE__";
els["preset-filter"].listeners.change[0]();
const speedModelsTrace = PLOTS["chart-cost"].traces.find(t => t.name === "Models");
const clampedColorbarTitle = speedModelsTrace.marker.colorbar.title;
els["color-mode"].value = "creator";
els["color-mode"].listeners.change[0]();
const creatorTitle = PLOTS["chart-cost"].layout.title.text;

// Test hover effort tags, annotation dimming, persistent pin on unhover, and Esc clear
const gd = els["chart-cost"];
const openaiTrace = PLOTS["chart-cost"].traces.find(t => t.mode === "markers" && t.name === "OpenAI");
const astraDatum = openaiTrace.customdata[0];
gd.__aaHoverState.labelFamilies = [astraDatum.familyKey, "other-family"];
gd.listeners.plotly_click[0]({{ points: [{{ customdata: astraDatum }}] }});
gd.listeners.plotly_unhover[0]();
const overlayAfterUnhover = scatterLayer.querySelector(".aa-hover-family-layer");
const effortTags = overlayAfterUnhover.children.filter(c => c.tagName === "text").map(c => c.textContent);
const ann0PinnedOp = ann0.style.opacity;
const ann1PinnedOp = ann1.style.opacity;
const sweetPinnedOp = sweetAnn.style.opacity;
docListeners.keydown[0]({{ key: "Escape" }});
const overlayCountAfterEsc = scatterLayer.querySelector(".aa-hover-family-layer").children.length;
const ann1AfterEscOp = ann1.style.opacity;
const parsedBased = parseEffortVariant("HyperNova 60B 2605 (High, Based on gpt-oss-120b)");
console.log(JSON.stringify({{
  speedTitle, creatorTitle, clampedColorbarTitle, chipTexts,
  maskedOpenAI, maskedLab3, effortTags,
  ann0PinnedOp, ann1PinnedOp, sweetPinnedOp,
  overlayCountAfterEsc, ann1AfterEscOp, parsedBased
}}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertIn("vs. Output Speed", out["speedTitle"])
        self.assertIn("vs. Creator", out["creatorTitle"])
        self.assertEqual(out["clampedColorbarTitle"], "tok/s (p5–p95)")
        self.assertIn("× Preset: Big 3 US Labs", out["chipTexts"])
        self.assertFalse(out["maskedOpenAI"])
        self.assertTrue(out["maskedLab3"])
        self.assertEqual(out["effortTags"], ["L", "M", "H"])
        self.assertEqual(out["ann0PinnedOp"], "1")
        self.assertEqual(out["ann1PinnedOp"], "0.14")
        self.assertEqual(out["sweetPinnedOp"], "")
        self.assertEqual(out["overlayCountAfterEsc"], 0)
        self.assertEqual(out["ann1AfterEscOp"], "")
        self.assertTrue(out["parsedBased"]["isReasoning"])
        self.assertEqual(out["parsedBased"]["rank"], 3)
        self.assertEqual(out["parsedBased"]["family"], "HyperNova 60B 2605")

    def test_polish_phase4_fixed_inspector_annotation_selector_and_toolbar(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("o1", "Claude Fable 5.2 (Max, Default Fallback)", 64.6, 26.5)
        m1["model_creator"] = {"id": "a", "name": "Anthropic"}
        m2 = self._make_model("o2", "Claude Fable 5.2 (Low)", 53.9, 3.1)
        m2["model_creator"] = {"id": "a", "name": "Anthropic"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "x", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": [m1, m2]}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn("height:62px;", html_text)
        self.assertIn("flex-wrap:nowrap;", html_text)
        self.assertNotIn("min-height:44px;", html_text)
        self.assertIn("select { max-width:195px; }", html_text)
        self.assertIn('<option value="reasoning_only">Reasoning Frontier</option>', html_text)

        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const mkSvgNode = tag => ({{
  tagName: tag, attrs: {{}}, style: {{ opacity: "" }}, children: [], textContent: "",
  setAttribute(k, v) {{ this.attrs[k] = String(v); }},
  getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
  appendChild(c) {{ this.children.push(c); return c; }},
  replaceChildren(...nodes) {{ this.children = nodes; }},
  querySelector(sel) {{
    if (sel === ".aa-hover-family-layer") return this.children.find(c => c.attrs && c.attrs.class === "aa-hover-family-layer") || null;
    return null;
  }},
  querySelectorAll() {{ return []; }},
}});
const scatterLayer = mkSvgNode("g");
const gAnn0 = Object.assign(mkSvgNode("g"), {{ attrs: {{ class: "annotation", "data-index": "0" }} }});
const gAnn1 = Object.assign(mkSvgNode("g"), {{ attrs: {{ class: "annotation", "data-index": "1" }} }});
const gSweet = Object.assign(mkSvgNode("g"), {{ attrs: {{ class: "annotation", "data-index": "99" }} }});
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", title: "", className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners(ev) {{ if (ev) delete this.listeners[ev]; else this.listeners = {{}}; }},
    querySelector(sel) {{ return sel === ".scatterlayer" ? scatterLayer : null; }},
    querySelectorAll(sel) {{ return sel.includes("g.annotation") ? [gAnn0, gAnn1, gSweet] : []; }},
    _fullLayout: {{ xaxis: {{ d2p: v => v * 20 }}, yaxis: {{ d2p: v => 400 - v * 5 }} }},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "linear";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
const PLOTS = {{}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  createElementNS(_ns, tag) {{ return mkSvgNode(tag); }},
  addEventListener() {{}},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const gd = els["chart-cost"];
const modelsTrace = PLOTS["chart-cost"].traces.find(t => t.name === "Models");
const datum = modelsTrace.customdata[0];
gd.__aaHoverState.labelFamilies = [datum.familyKey, "other-fam"];
gd.listeners.plotly_click[0]({{ points: [{{ customdata: datum }}] }});
const pinBtns = els["inspector-cost"].children[0].children.map(b => ({{ text: b.textContent, title: b.title }}));
const circles = scatterLayer.querySelector(".aa-hover-family-layer").children.filter(c => c.tagName === "circle");
const texts = scatterLayer.querySelector(".aa-hover-family-layer").children.filter(c => c.tagName === "text");
console.log(JSON.stringify({{
  pinBtns,
  gAnn0Op: gAnn0.style.opacity,
  gAnn1Op: gAnn1.style.opacity,
  gSweetOp: gSweet.style.opacity,
  circleYs: circles.map(c => Number(c.attrs.cy)),
  textYs: texts.map(t => Number(t.attrs.y)),
}}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["pinBtns"][0]["text"], "Hide model")
        self.assertIn("Claude Fable 5.2 (Max, Default Fallback)", out["pinBtns"][0]["title"])
        self.assertEqual(out["gAnn0Op"], "1")
        self.assertEqual(out["gAnn1Op"], "0.14")
        self.assertEqual(out["gSweetOp"], "")
        self.assertTrue(all(ty < cy for ty, cy in zip(out["textYs"], out["circleYs"])))

    def test_polish_phase5_exact_bounds_legend_order_and_other_hierarchy(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        models = []
        # Include 7+ labs + an "Other" lab (listed first in input order!) so legend wraps and "Other" must be sorted last
        labs = ["SmallLab", "OpenAI", "Anthropic", "Google", "Meta", "Kimi", "Alibaba", "SpaceXAI", "DeepSeek", "Z AI"]
        for i, lab in enumerate(labs):
            m_low = self._make_model(f"{i}-l", f"{lab} Model (Low)", 25.0 + i * 3.0, 0.1 + i * 0.2)
            m_low["model_creator"] = {"id": f"c{i}", "name": lab}
            m_hi = self._make_model(f"{i}-h", f"{lab} Model (High)", 35.0 + i * 3.0, 0.3 + i * 0.4)
            m_hi["model_creator"] = {"id": f"c{i}", "name": lab}
            models.extend([m_low, m_hi])
        res = self._run_chart_js(models, color_mode="speed", show_family_lines=True, label_mode="auto", theme="dark")
        c1 = res["plots"]["chart-cost"]
        legend_lines = [t for t in c1["traces"] if t.get("mode") == "lines" and t.get("showlegend") is True]
        self.assertEqual(legend_lines[-1]["name"], "Other")
        self.assertEqual(legend_lines[-1]["legendrank"], 30)
        self.assertTrue(all(t["legendrank"] == 20 for t in legend_lines[:-1]))
        self.assertGreaterEqual(c1["layout"]["margin"]["t"], 112)
        y_range = c1["layout"]["yaxis"].get("range")
        self.assertIsInstance(y_range, list)
        self.assertLess(y_range[0], 25.0)
        self.assertGreater(y_range[1], 62.0)

        anns = [a for a in c1["layout"]["annotations"] if a.get("showarrow") is True]
        other_ann = next(a for a in anns if a["text"] == "SmallLab Model")
        self.assertEqual(other_ann["bordercolor"], "#475569")
        self.assertEqual(other_ann["arrowcolor"], "#475569")

        # Also verify real dataset invariants when cached data/language_models.json exists
        real_data = Path("data/language_models.json")
        if real_data.exists():
            payload = json.loads(real_data.read_text(encoding="utf-8"))
            with tempfile.TemporaryDirectory() as tmp:
                out_path = Path(tmp) / "charts.html"
                render_html(payload, out_path=out_path)
                html_text = out_path.read_text(encoding="utf-8")
            data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
            js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
            for preset in ("big3", "__NONE__"):
                script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
function mkNode(tag) {{
  const cls = new Set();
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    classList: {{ toggle(c,f) {{ if (f) cls.add(c); else cls.delete(c); }}, contains(c) {{ return cls.has(c); }} }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}, getAttribute(k) {{ return this.attrs[k]; }},
    appendChild(c) {{ this.children.push(c); return c; }}, replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
  }};
}}
function mkEl(id) {{ return els[id] = els[id] || Object.assign(mkNode("div"), {{ id, checked: true, hidden: false, clientWidth: 1120, clientHeight: 540, on() {{}}, removeAllListeners() {{}} }}); }}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "ttfat_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "{preset}";
els["show-family-lines"].checked = true;
const PLOTS = {{}};
global.document = {{ documentElement: {{ setAttribute() {{}} }}, getElementById(id) {{ return els[id] || mkEl(id); }}, createElement(t) {{ return mkNode(t); }}, createTextNode() {{ return mkNode("#text"); }} }};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const p1 = PLOTS["chart-cost"];
const placedCount = p1.layout.annotations.filter(a => a.showarrow).length;
const lineNames = p1.traces.filter(t => t.mode === "lines" && t.showlegend).map(t => t.name);
console.log(JSON.stringify({{ placedCount, lineNames }}));
"""
                real_out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
                self.assertGreater(real_out["placedCount"], 0)
                if "Other" in real_out["lineNames"]:
                    self.assertEqual(real_out["lineNames"][-1], "Other")

    def test_phase1_e2e_and_token_proxies_extraction(self):
        from build_charts import extract_chart_rows

        rows = extract_chart_rows(self._sample_models())
        zero, paid = rows[0], rows[1]
        self.assertIsNone(zero["e2e_s"])
        self.assertIsNone(zero["out_equiv_tokens_k"])
        self.assertIsNone(zero["est_task_gen_s"])

        self.assertEqual(paid["e2e_s"], 12.5)
        # cost_per_task = 1.25, p_out = 10.0 -> (1.25 / 10.0) * 1000 = 125.0k
        self.assertEqual(paid["out_equiv_tokens_k"], 125.0)
        # 125_000 / 90.0 = 1388.89s
        self.assertAlmostEqual(paid["est_task_gen_s"], 1388.89, places=2)

    def test_phase1_wait_metric_and_color_time_mode(self):
        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("m1", "Alpha", 45.0, 2.0, ttfat=1.5, tps=100.0, e2e=10.0)
        m2 = self._make_model("m2", "Beta", 55.0, 4.0, ttfat=5.0, tps=50.0, e2e=40.0)
        # m1: out_equiv_k = (2/2)*1000 = 1000k, est_task_gen_s = 1_000_000 / 100 = 10000s
        # m2: out_equiv_k = (4/2)*1000 = 2000k, est_task_gen_s = 2_000_000 / 50 = 40000s
        res_e2e = self._run_chart_js([m1, m2], wait_metric="e2e_s", color_mode="time")
        wait_e2e = [t for t in res_e2e["plots"]["chart-wait"]["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(wait_e2e["x"], [10.0, 40.0])
        self.assertIn("E2E", res_e2e["plots"]["chart-wait"]["layout"]["title"]["text"])
        # chart-wait in colorMode=time colors by log10(cost_per_task)
        self.assertEqual(wait_e2e["marker"]["colorbar"]["title"], "Cost/Task ($)")
        self.assertTrue(wait_e2e["marker"]["reversescale"])

        cost_time = [t for t in res_e2e["plots"]["chart-cost"]["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(cost_time["marker"]["colorbar"]["title"], "E2E (s)")
        self.assertEqual([round(c, 4) for c in cost_time["marker"]["color"]], [1.0, round(math.log10(40.0), 4)])

        res_gen = self._run_chart_js([m1, m2], wait_metric="est_task_gen_s", color_mode="time")
        wait_gen = [t for t in res_gen["plots"]["chart-wait"]["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(wait_gen["x"], [10000.0, 40000.0])
        self.assertIn("Est. Task Gen Time*", res_gen["plots"]["chart-wait"]["layout"]["title"]["text"])

    def test_phase1_table_inspector_and_csv_include_e2e_and_tokens(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": self._sample_models()}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        for col in ('data-sort="e2e_s"', 'data-sort="out_equiv_tokens_k"', 'data-sort="est_task_gen_s"'):
            self.assertIn(col, html_text)
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const rows = preprocessRows([
  {{ name: 'Paid', creator: 'Acme', release_date: '2026-09-28', intelligence_index: 35, cost_per_task: 1.25, price_1m_output: 10, blended_price_3_to_1: 4, output_tps: 90, ttfat_s: 6.5, ttft_s: 1.5, e2e_s: 12.5, cache_discount_pct: 75 }},
]);
const insp = formatInspectorData(rows[0], false);
const csv = buildFilteredCsv(rows);
console.log(JSON.stringify({{ insp, csv }}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertIn("E2E: 12.5s", out["insp"])
        self.assertIn("Out-Equiv Tok: 125k", out["insp"])
        self.assertIn("Est. Gen*: 23.1m", out["insp"])
        self.assertIn("E2E (s),Out-Equiv Tok/Task (k),Est. Task Gen* (s)", out["csv"])
        self.assertIn("12.5,125,1388.89", out["csv"])

    def test_phase2_pareto_min_min_and_3d_math(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        fn_code = js.split("function init()")[0]
        script = f"""
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById() {{ return {{ textContent: '{{"rows":[],"capabilities":[],"intelligence_index_version":5,"synced_at":""}}' }}; }},
}};
{fn_code}
const pts = [
  {{ id: "a", cost: 1.0, time: 10.0, ii: 50 }},
  {{ id: "b", cost: 2.0, time: 5.0, ii: 50 }},
  {{ id: "c", cost: 2.0, time: 12.0, ii: 45 }},  // dominated in 2D by a, and in 3D by a
  {{ id: "d", cost: 3.0, time: 15.0, ii: 62 }},  // dominated in 2D, but non-dominated in 3D (highest II)
  {{ id: "e", cost: 1.0, time: 10.0, ii: 55 }},  // dominates a in 3D, ties a in 2D (different II)
];
const f2 = paretoFrontierMinMin(pts, "cost", "time").map(p => p.id);
const f3 = paretoFrontier3D(pts, "cost", "time", "ii").map(p => p.id);
console.log(JSON.stringify({{ f2, f3 }}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["f2"], ["a", "b"])
        self.assertEqual(set(out["f3"]), {"b", "d", "e"})

    def test_phase2_cost_time_chart_rendering_and_pareto_only(self):
        if not shutil.which("node"):
            self.skipTest("node not available")
        # a: cheap+fast low-II; b: dominated; c: expensive+slow high-II (3D Pareto)
        m1 = self._make_model("a", "Model A", 40.0, 0.5, ttfat=1.0, tps=100.0, e2e=5.0)
        m2 = self._make_model("b", "Model B", 35.0, 1.0, ttfat=2.0, tps=80.0, e2e=10.0)
        m3 = self._make_model("c", "Model C", 62.0, 4.0, ttfat=8.0, tps=90.0, e2e=40.0)
        res = self._run_chart_js([m1, m2, m3], wait_metric="e2e_s", color_mode="speed")
        ct = res["plots"]["chart-cost-time"]
        self.assertIn("Intelligence Index vs. Cost per Task vs. E2E Response Time", ct["layout"]["title"]["text"])
        self.assertEqual(ct["layout"]["xaxis"]["type"], "log")
        self.assertEqual(ct["layout"]["yaxis"]["title"], "Intelligence Index")
        self.assertNotIn("type", ct["layout"]["yaxis"])
        models_tr = [t for t in ct["traces"] if t.get("name") == "Models"][0]
        self.assertEqual(models_tr["x"], [0.5, 1.0, 4.0])
        self.assertEqual(models_tr["y"], [40.0, 35.0, 62.0])
        self.assertEqual([round(v, 4) for v in models_tr["marker"]["color"]], [round(math.log10(v), 4) for v in (5.0, 10.0, 40.0)])
        self.assertTrue(models_tr["marker"]["reversescale"])
        self.assertEqual(models_tr["marker"]["colorbar"]["title"], "E2E (s)")
        frontier_tr = [t for t in ct["traces"] if t.get("name") == "Pareto Frontier"][0]
        self.assertEqual(frontier_tr["x"], [0.5, 4.0])
        self.assertEqual(frontier_tr["y"], [40.0, 62.0])

        # Creator color mode
        res_creator = self._run_chart_js([m1, m2, m3], wait_metric="e2e_s", color_mode="creator")
        ct_c = res_creator["plots"]["chart-cost-time"]
        self.assertIn("Creator", ct_c["layout"]["title"]["text"])

    def test_phase2_cost_time_zero_cost_and_est_gen_exclusion(self):
        if not shutil.which("node"):
            self.skipTest("node not available")
        models = self._sample_models()
        # Give zero-cost model e2e_s so it plots on cost-time with E2E, but is excluded under est_task_gen_s
        models[0]["performance"] = {"median_end_to_end_response_time_seconds": 3.0}
        models[0]["performance_v3"] = {
            "mean_output_tokens_per_second": 50.0,
            "mean_time_to_first_token_seconds": 0.5,
            "mean_time_to_first_answer_token_seconds": 1.0,
        }
        res_e2e = self._run_chart_js(models, wait_metric="e2e_s", include_zero=True)
        ct_traces = res_e2e["plots"]["chart-cost-time"]["traces"]
        zero_tr = [t for t in ct_traces if "$0 Models" in t.get("name", "")]
        self.assertEqual(len(zero_tr), 1)
        self.assertEqual(zero_tr[0]["y"], [20])

        res_gen = self._run_chart_js(models, wait_metric="est_task_gen_s", include_zero=True)
        ct_gen_traces = res_gen["plots"]["chart-cost-time"]["traces"]
        zero_gen = [t for t in ct_gen_traces if "$0 Models" in t.get("name", "")]
        self.assertEqual(len(zero_gen), 0)

    def test_phase2_cost_time_log_y_labels_and_min_ii_options(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("a1", "Alpha (Low)", 40.0, 0.5, ttfat=1.0, tps=100.0, e2e=6.0)
        m2 = self._make_model("a2", "Alpha (High)", 58.0, 2.0, ttfat=4.0, tps=100.0, e2e=24.0)
        m3 = self._make_model("b1", "Beta (High)", 61.0, 4.0, ttfat=6.0, tps=80.0, e2e=60.0)
        res = self._run_chart_js([m1, m2, m3], scale="log", label_mode="auto", wait_metric="e2e_s")
        ct = res["plots"]["chart-cost-time"]
        anns = [a for a in ct["layout"]["annotations"] if a.get("showarrow") is True]
        self.assertGreaterEqual(len(anns), 2)
        for a in anns:
            self.assertTrue(math.isfinite(a["x"]))
            self.assertTrue(math.isfinite(a["y"]))
            # Linear II Y-axis: labels sit near II values (40..61)
            self.assertGreaterEqual(a["y"], 35.0)
            self.assertLessEqual(a["y"], 65.0)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 0, "data": []}, out_path=out)
            html_text = out.read_text(encoding="utf-8")
        self.assertIn('id="chart-cost-time"', html_text)
        self.assertIn('<option value="55">55+</option>', html_text)
        self.assertIn('<option value="60">60+</option>', html_text)

    def test_ui_polish_timeline_inspector_contrast_a11y_and_cdn(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m1 = self._make_model("a1", "Alpha (Low)", 40.0, 0.5, ttfat=1.0, tps=100.0, e2e=6.0)
        m1["model_creator"] = {"id": "a", "name": "LabA"}
        m1["pricing"] = {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0, "price_1m_cached_input_tokens": 0.25}
        m2 = self._make_model("a2", "Alpha (High)", 58.0, 2.0, ttfat=4.0, tps=100.0, e2e=24.0)
        m2["model_creator"] = {"id": "a", "name": "LabA"}
        m2["pricing"] = {"price_1m_input_tokens": 1.0, "price_1m_output_tokens": 2.0, "price_1m_cached_input_tokens": 0.25}

        res_light = self._run_chart_js([m1, m2], theme="light")
        tl_trace = [t for t in res_light["plots"]["chart-timeline"]["traces"] if t.get("mode") == "markers"][0]
        tl_datum = tl_trace["customdata"][0]
        for key in ("e2e_s", "out_equiv_tokens_k", "est_task_gen_s"):
            self.assertIn(key, tl_datum)
            self.assertIsNotNone(tl_datum[key])

        lc_colors = [t["marker"]["color"] for t in res_light["plots"]["chart-latency-cache"]["traces"]]
        self.assertEqual(lc_colors, ["#0284c7", "#b45309", "#059669"])

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "charts.html"
            render_html({"synced_at": "2026-11-24T15:00:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": 2, "data": [m1, m2]}, out_path=out)
            html_text = out.read_text(encoding="utf-8")

        for needle in (
            "--warn:#b45309;",
            ":focus-visible",
            "@media (max-width: 900px)",
            "#model-table td:first-child, #model-table th:first-child",
            'aria-controls="exclusion-panel"',
            'aria-sort="descending"',
            'tabindex="0" aria-sort="none"',
            '<link rel="icon" type="image/svg+xml"',
            "unchecked in Providers below.",
            '<span id="model-count-badge" class="model-badge">0/0 models</span>',
        ):
            self.assertIn(needle, html_text)
        self.assertNotIn('role="button"', html_text)

        data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
        js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
        script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const mkSvgNode = tag => ({{
  tagName: tag, attrs: {{}}, style: {{ opacity: "" }}, children: [], textContent: "",
  setAttribute(k, v) {{ this.attrs[k] = String(v); }},
  getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
  appendChild(c) {{ this.children.push(c); return c; }},
  replaceChildren(...cs) {{ this.children = cs; }},
  querySelector(sel) {{ return sel === ".aa-hover-family-layer" ? (this.children.find(c => c.attrs.class === "aa-hover-family-layer") || null) : null; }},
  querySelectorAll() {{ return []; }},
}});
const scatterLayer = mkSvgNode("g");
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", dataset: {{}}, className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    querySelectorAll() {{ return []; }},
  }};
}}
const thName = Object.assign(mkNode("th"), {{ textContent: "Model", attrs: {{ "data-sort": "name", "aria-sort": "none" }} }});
const thII = Object.assign(mkNode("th"), {{ textContent: "II ↓", attrs: {{ "data-sort": "intelligence_index", "aria-sort": "descending" }} }});
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: id === "exclusion-panel",
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners() {{}},
    querySelector(sel) {{ return sel === ".scatterlayer" ? scatterLayer : null; }},
    querySelectorAll(sel) {{ return id === "model-table" && sel === "th[data-sort]" ? [thName, thII] : []; }},
    _fullLayout: {{ xaxis: {{ d2p: v => v * 20 }}, yaxis: {{ d2p: v => 400 - v * 5 }} }},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines","toggle-exclusions","exclusion-panel","model-table"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "e2e_s";
els["min-ii-filter"].value = "0";
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  createElementNS(_ns, tag) {{ return mkSvgNode(tag); }},
  addEventListener() {{}},
}};
{js}
const cdnMsg = els["chart-cost"].innerHTML;
els["toggle-exclusions"].listeners.click[0]();
const exclExpanded = els["toggle-exclusions"].getAttribute("aria-expanded");
thName.listeners.keydown[0]({{ key: "Enter", preventDefault() {{}} }});
const nameSortAfterEnter = thName.getAttribute("aria-sort");
const iiSortAfterEnter = thII.getAttribute("aria-sort");
const overlay = mkSvgNode("g");
overlay.setAttribute("class", "aa-hover-family-layer");
scatterLayer.appendChild(overlay);
const st = {{ hoverLineColor: "#f8fafc", haloColor: "#0f172a", scatterTraces: [{{ traceIdx: 0, points: [{{ x: 0.5, y: 40, familyKey: "f1", isReasoning: true, rank: 1, tag: "L" }}, {{ x: 2.0, y: 58, familyKey: "f1", isReasoning: true, rank: 3, tag: "H" }}] }}] }};
applyFamilyHoverVisual(els["chart-cost"], st, {{ familyKey: "f1" }});
const overlayStyle = overlay.getAttribute("style") || "";
const overlayTags = overlay.children.map(c => c.tagName);
console.log(JSON.stringify({{ cdnMsg, exclExpanded, nameSortAfterEnter, iiSortAfterEnter, overlayStyle, overlayTags }}));
"""
        out = json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)
        self.assertIn("cdn-error", out["cdnMsg"])
        self.assertEqual(out["exclExpanded"], "true")
        self.assertEqual(out["nameSortAfterEnter"], "ascending")
        self.assertEqual(out["iiSortAfterEnter"], "none")
        self.assertIn("drop-shadow", out["overlayStyle"])
        self.assertEqual(out["overlayTags"], ["path", "circle", "text", "circle", "text"])

    def test_live_fixes_e2e_fallback_and_empty_plot_axes(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")
        m_no_e2e = self._make_model("a1", "Alpha", 45.0, 0.5, ttfat=1.0, tps=100.0)
        m_no_e2e["performance"]["median_end_to_end_response_time_seconds"] = None
        m_with_e2e = self._make_model("a2", "Beta", 50.0, 1.0, ttfat=1.5, tps=80.0, e2e=12.0)

        def run_case(models, min_ii="0"):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "charts.html"
                render_html({"synced_at": "2026-12-19T14:08:00+00:00", "tier": "free", "intelligence_index_version": 5, "count": len(models), "data": models}, out_path=out)
                html_text = out.read_text(encoding="utf-8")
            data_json = re.search(r'<script id="aa-data" type="application/json">(.*?)</script>', html_text, re.S).group(1).replace("<\\/", "</")
            js = re.findall(r"<script>(.*?)</script>", html_text, re.S)[-1]
            script = f"""
const DATA_TEXT = {json.dumps(data_json)};
const els = {{}};
const PLOTS = {{}};
const e2eOpt = {{ value: "e2e_s", textContent: "E2E Response (s)" }};
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", dataset: {{}}, className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    querySelectorAll() {{ return []; }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners() {{}},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines"]) mkEl(id);
els["creator-filter"].value = "__ALL__";
els["scale-filter"].value = "log";
els["label-mode"].value = "auto";
els["wait-metric"].value = "e2e_s";
els["wait-metric"].options = [e2eOpt];
els["min-ii-filter"].value = {json.dumps(min_ii)};
els["color-mode"].value = "speed";
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  addEventListener() {{}},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
console.log(JSON.stringify({{
  waitVal: els["wait-metric"].value,
  e2eOptText: e2eOpt.textContent,
  ctTitle: PLOTS["chart-cost-time"].layout.title.text,
  ctModels: (PLOTS["chart-cost-time"].traces.find(t => t.name === "Models") || {{ x: [] }}).x,
  costXTickLabels: PLOTS["chart-cost"].layout.xaxis.showticklabels,
  costYTickLabels: PLOTS["chart-cost"].layout.yaxis.showticklabels,
  ctXTickLabels: PLOTS["chart-cost-time"].layout.xaxis.showticklabels,
  ctYTickLabels: PLOTS["chart-cost-time"].layout.yaxis.showticklabels,
}}));
"""
            return json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)

        no_e2e = run_case([m_no_e2e])
        self.assertEqual(no_e2e["waitVal"], "est_task_gen_s")
        self.assertIn("no data", no_e2e["e2eOptText"])
        self.assertIn("Est. Task Gen Time*", no_e2e["ctTitle"])
        self.assertEqual(no_e2e["ctModels"], [0.5])

        with_e2e = run_case([m_with_e2e])
        self.assertEqual(with_e2e["waitVal"], "e2e_s")
        self.assertEqual(with_e2e["e2eOptText"], "E2E Response (s)")

        empty = run_case([m_with_e2e], min_ii="99")
        self.assertIs(empty["costXTickLabels"], False)
        self.assertIs(empty["costYTickLabels"], False)
        self.assertIs(empty["ctXTickLabels"], False)
        self.assertIs(empty["ctYTickLabels"], False)

    def test_ui_critique_phase1_and_phase2_fixes(self):
        from build_charts import render_html

        if not shutil.which("node"):
            self.skipTest("node not available")

        m_zero = self._make_model("z0", "Zero Model (Low, Default Fallback)", 30.0, 0.0, ttfat=1.0, tps=100.0)
        m_zero["performance"] = {}
        m_zero["model_creator"] = {"id": "oai", "name": "OpenAI"}
        m_zero["release_date"] = "2026-01-10"
        m_a = self._make_model("a1", "Alpha Pro (Max, Default Fallback)", 60.0, 1.0, ttfat=2.0, tps=80.0)
        m_a["performance"] = {}
        m_a["model_creator"] = {"id": "oai", "name": "OpenAI"}
        m_a["release_date"] = "2026-02-15"
        m_a["performance_v3"] = {
            "mean_output_tokens_per_second": 80.0,
            "mean_time_to_first_token_seconds": 0.4,
            "mean_time_to_first_answer_token_seconds": 2.0,
        }
        m_b = self._make_model("b1", "Beta NoTTFT", 40.0, 2.0, ttfat=5.0, tps=50.0)
        m_b["performance"] = {}
        m_b["model_creator"] = {"id": "ant", "name": "Anthropic"}
        m_b["release_date"] = "2026-09-20"
        m_b["performance_v3"] = {
            "mean_output_tokens_per_second": 50.0,
            "mean_time_to_first_token_seconds": None,
            "mean_time_to_first_answer_token_seconds": 5.0,
        }

        payload = {
            "synced_at": "2026-12-19T13:28:49.159647+00:00",
            "tier": "free",
            "intelligence_index_version": "4.0",
            "data": [m_zero, m_a, m_b],
        }
        out_path = render_html(payload)
        html_text = out_path.read_text(encoding="utf-8")

        # Static HTML checks
        self.assertIn('<meta name="description"', html_text)
        self.assertNotIn("opacity:0.7", html_text)
        self.assertIn('<th scope="col">Action</th>', html_text)
        self.assertIn('data-col="e2e_s"', html_text)
        self.assertIn("Synced 2026-12-19 13:28 UTC", html_text)
        self.assertIn("overflow-x:auto", html_text)

        js = html_text.split("<script>\n", 1)[1].split("\n  </script>", 1)[0]
        data_text = html_text.split('<script id="aa-data" type="application/json">', 1)[1].split("</script>", 1)[0]

        def run_js(pareto=False, color="speed", creator="__ALL__", hash_str="", width=1440):
            script = f"""
const DATA_TEXT = {json.dumps(data_text)};
const els = {{}};
const PLOTS = {{}};
const e2eOpt = {{ value: "e2e_s", textContent: "E2E Response (s)", disabled: false }};
const e2eTh = {{ hidden: false }};
const winListeners = {{}};
function mkNode(tag) {{
  return {{
    tagName: tag, value: "", textContent: "", innerHTML: "", dataset: {{}}, className: "", style: {{}}, attrs: {{}}, children: [], listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return k in this.attrs ? this.attrs[k] : null; }},
    appendChild(c) {{ this.children.push(c); return c; }},
    replaceChildren(...cs) {{ this.children = cs; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    querySelectorAll() {{ return []; }},
    querySelector(sel) {{ return sel === 'th[data-col="e2e_s"]' ? e2eTh : null; }},
  }};
}}
function mkEl(id) {{
  return els[id] = els[id] || Object.assign(mkNode("div"), {{
    id, checked: true, hidden: false,
    on(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeAllListeners() {{}},
  }});
}}
els["aa-data"] = {{ textContent: DATA_TEXT }};
for (const id of ["creator-filter","date-filter","scale-filter","zero-filter","label-mode","search-filter","wait-metric","min-ii-filter","color-mode","theme-toggle","preset-filter","exclude-models","show-family-lines","pareto-only","model-table","model-table-body","controls-bar","toggle-controls","model-count-badge","note-cost","note-cost-time","note-latency-cache"]) mkEl(id);
els["creator-filter"].value = {json.dumps(creator)};
els["scale-filter"].value = "log";
els["zero-filter"].checked = true;
els["label-mode"].value = "auto";
els["wait-metric"].value = "e2e_s";
els["wait-metric"].options = [e2eOpt];
els["min-ii-filter"].value = "0";
els["color-mode"].value = {json.dumps(color)};
els["theme-toggle"].value = "dark";
els["preset-filter"].value = "__NONE__";
els["show-family-lines"].checked = false;
els["pareto-only"].type = "checkbox";
els["pareto-only"].checked = {json.dumps(pareto)};
global.location = {{ hash: {json.dumps(hash_str)}, pathname: "/charts.html", search: "" }};
global.history = {{ replaceState(_s, _t, u) {{ global.location.hash = String(u).startsWith("#") ? u : ""; }} }};
global.window = {{
  innerWidth: {width},
  addEventListener(ev, fn) {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }},
}};
global.document = {{
  documentElement: {{ setAttribute() {{}} }},
  getElementById(id) {{ return els[id] || mkEl(id); }},
  createElement(tag) {{ return mkNode(tag); }},
  createTextNode(t) {{ return {{ textContent: t }}; }},
  addEventListener() {{}},
}};
global.Plotly = {{ react(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }}, newPlot(id, traces, layout) {{ PLOTS[id] = {{ traces, layout }}; }} }};
{js}
const firstRow = els["model-table-body"].children[0];
const firstRowHideAria = firstRow ? firstRow.children[firstRow.children.length - 1].children[0].getAttribute("aria-label") : null;
const firstRowCells = firstRow ? firstRow.children.length : 0;
const firstRowII = firstRow ? firstRow.children[3].textContent : null;
const firstRowSpeed = firstRow ? firstRow.children[6].textContent : null;
const lcTitleBefore = PLOTS["chart-latency-cache"].layout.title.text;
const lcNote = els["note-latency-cache"].textContent;
const tlLegend = PLOTS["chart-timeline"].traces.filter(t => t.name !== "Cumulative Frontier").map(t => ({{ name: t.name, showlegend: t.showlegend }}));
const tlTickFormat = PLOTS["chart-timeline"].layout.xaxis.tickformat;
const costShapes = PLOTS["chart-cost"].layout.shapes || [];
const costNote = els["note-cost"].textContent;
const ctNote = els["note-cost-time"].textContent;
const badge = els["model-count-badge"].textContent;
const themeHash = serializeFilterState({{ theme: "light" }});
const darkHash = serializeFilterState({{ theme: "dark" }});
const noSpeedLeg = (PLOTS["chart-cost"].traces.find(t => t.name === "No speed data") || {{}}).showlegend;
const zeroLeg = (PLOTS["chart-cost"].traces.find(t => t.name && t.name.includes("$0 Models")) || {{}}).showlegend;
const umap = uniqueLabelMap([{{ id: "1", name: "Claude (Max, Default Fallback)", creator: "A" }}, {{ id: "2", name: "constructor", creator: "A" }}, {{ id: "3", name: "constructor", creator: "B" }}]);
const controlsHidden = els["controls-bar"].hidden;
const toggleExpanded = els["toggle-controls"].getAttribute("aria-expanded");

// Simulate hashchange back to OpenAI + light
global.location.hash = "#creator=OpenAI&theme=light";
for (const fn of (winListeners.hashchange || [])) fn();
const afterHashCreator = els["creator-filter"].value;
const afterHashTheme = els["theme-toggle"].value;
const afterHashTlLegend = PLOTS["chart-timeline"].traces.filter(t => t.name !== "Cumulative Frontier").map(t => ({{ name: t.name, showlegend: t.showlegend }}));

console.log(JSON.stringify({{
  e2eDisabled: e2eOpt.disabled,
  e2eThHidden: e2eTh.hidden,
  firstRowCells,
  firstRowHideAria,
  firstRowII,
  firstRowSpeed,
  lcTitleBefore,
  lcNote,
  tlLegend,
  tlTickFormat,
  costShapesLen: costShapes.length,
  costNote,
  ctNote,
  badge,
  themeHash,
  darkHash,
  noSpeedLeg,
  zeroLeg,
  umapVals: [...umap.values()],
  controlsHidden,
  toggleExpanded,
  afterHashCreator,
  afterHashTheme,
  afterHashTlLegend,
}}));
"""
            return json.loads(subprocess.run(["node"], input=script, capture_output=True, text=True, check=True).stdout)

        base = run_js(pareto=False, color="creator", width=390)
        self.assertTrue(base["e2eDisabled"])
        self.assertTrue(base["e2eThHidden"])
        self.assertEqual(base["firstRowCells"], 12)  # 13 minus hidden E2E column
        self.assertEqual(base["firstRowHideAria"], "Hide Alpha Pro (Max, Default Fallback)")
        self.assertEqual(base["firstRowII"], "60")
        self.assertEqual(base["firstRowSpeed"], "80 tok/s")
        self.assertIn("Top 2 split", base["lcTitleBefore"])
        self.assertIn("TTFT missing or equals TTFAT", base["lcNote"])
        self.assertTrue(all(x["showlegend"] for x in base["tlLegend"]))
        self.assertEqual(base["tlTickFormat"], "%b %Y")
        self.assertEqual(base["costShapesLen"], 1)
        self.assertIn("mirrors Cost/Task above in Creator color mode", base["ctNote"])
        self.assertEqual(base["badge"], "3/3 models · 3 plotted")
        self.assertEqual(base["themeHash"], "#theme=light")
        self.assertEqual(base["darkHash"], "")
        self.assertEqual(base["umapVals"], ["Claude (Max)", "constructor (A)", "constructor (B)"])
        self.assertTrue(base["controlsHidden"])
        self.assertEqual(base["toggleExpanded"], "false")
        self.assertEqual(base["afterHashCreator"], "OpenAI")
        self.assertEqual(base["afterHashTheme"], "light")
        self.assertEqual(len(base["afterHashTlLegend"]), 1)
        self.assertFalse(base["afterHashTlLegend"][0]["showlegend"])

        par = run_js(pareto=True, color="time")
        self.assertIn("Showing 2 Pareto models (of 3 scored", par["costNote"])
        self.assertIn("mirrors Cost/Task above in Time color mode", par["ctNote"])
        self.assertFalse(par["controlsHidden"])


if __name__ == "__main__":
    unittest.main()
