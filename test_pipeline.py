import io
import json
import os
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
                "chart-wait",
                "chart-blended",
                "chart-capabilities",
                "chart-timeline",
                "chart-latency-cache",
            ):
                self.assertIn(chart_id, html)


if __name__ == "__main__":
    unittest.main()
