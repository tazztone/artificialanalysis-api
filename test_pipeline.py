import io
import json
import os
import re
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

            env_file.write_text('export AA_API_KEY="exp-key-123" # comment\n', encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "exp-key-123")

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

    def test_sync_hardening_network_errors_and_caps(self):
        from sync import fetch_page, sync_language_models

        def url_err_opener(req, timeout=20):
            raise urllib.error.URLError("dns failed")

        with self.assertRaises(RuntimeError) as ctx1:
            fetch_page("k", 3, opener=url_err_opener)
        self.assertIn("page 3", str(ctx1.exception))

        class BadJsonResp:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"{not-json"

        with self.assertRaises(RuntimeError) as ctx2:
            fetch_page("k", 4, opener=lambda req, timeout=20: BadJsonResp())
        self.assertIn("page 4", str(ctx2.exception))

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lm.json"
            rec = sync_language_models(
                "k",
                out_path=out,
                fetch_fn=lambda k, p: ({"data": None, "pagination": {"total_pages": True, "has_more": False}}, {}),
            )
            self.assertEqual(rec["count"], 0)

            pages_called = []

            def huge_fetch(k, p):
                pages_called.append(p)
                return ({"data": [], "pagination": {"total_pages": 1000, "has_more": True}}, {})

            with self.assertRaises(RuntimeError) as ctx3:
                sync_language_models("k", out_path=out, fetch_fn=huge_fetch)
            self.assertIn("max_pages=50", str(ctx3.exception))
            self.assertEqual(len(pages_called), 50)

            with patch("sync.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    sync_language_models(
                        "k",
                        out_path=out,
                        fetch_fn=lambda k, p: ({"data": [], "pagination": {"has_more": False}}, {}),
                    )
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])


class BuildChartsTests(unittest.TestCase):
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

    def _template_path(self) -> Path:
        built = Path("dist/index.html")
        return built if built.exists() else Path("index.html")

    def test_extract_chart_rows_handles_nulls_zero_cost_and_proxies(self):
        from build_charts import extract_chart_rows

        rows = extract_chart_rows(self._sample_models())
        self.assertEqual(len(rows), 2)

        zero, paid = rows[0], rows[1]
        self.assertEqual(zero["creator"], "Unknown")
        self.assertIsNone(zero["release_date"])
        self.assertEqual(zero["cost_per_task"], 0)
        self.assertEqual(zero["blended_price_3_to_1"], 0)
        self.assertIsNone(zero["cache_discount_pct"])
        self.assertIsNone(zero["output_tps"])
        self.assertIsNone(zero["thinking_wait_s"])
        self.assertIsNone(zero["e2e_s"])
        self.assertIsNone(zero["out_equiv_tokens_k"])
        self.assertIsNone(zero["est_task_gen_s"])

        self.assertEqual(paid["creator"], "Acme")
        self.assertEqual(paid["blended_price_3_to_1"], 4.0)
        self.assertEqual(paid["thinking_wait_s"], 5.0)
        self.assertEqual(paid["cache_discount_pct"], 75.0)
        self.assertEqual(paid["e2e_s"], 12.5)
        self.assertEqual(paid["out_equiv_tokens_k"], 125.0)
        self.assertAlmostEqual(paid["est_task_gen_s"], 1388.89, places=2)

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

    def test_render_html_injects_payload_metadata_and_sanitizes_non_finite(self):
        from build_charts import render_html

        m_nan = {
            "id": "n1",
            "name": "NaN Model </script> \\u0020",
            "evaluations": {"artificial_analysis_intelligence_index": float("nan")},
            "artificial_analysis_intelligence_index_cost": {"cost_per_task": {"total_cost": float("inf")}},
        }
        payload = {
            "synced_at": "2026-11-24T15:00:00+00:00",
            "tier": "free",
            "intelligence_index_version": 5,
            "data": [m_nan],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dist" / "charts.html"
            written = render_html(payload, out_path=out, template_path=self._template_path())
            self.assertEqual(written, out)
            html_text = out.read_text(encoding="utf-8")
            self.assertIn("plotly-2.35.2.min.js", html_text)
            self.assertIn("https://artificialanalysis.ai/", html_text)
            self.assertIn("<title>Artificial Analysis Free-Tier Charts (II v5)</title>", html_text)
            self.assertIn("II v5 · synced 2026-11-24 15:00 UTC", html_text)
            for chart_id in (
                "chart-cost",
                "chart-cost-time",
                "chart-wait",
                "chart-blended",
                "chart-capabilities",
                "chart-timeline",
                "chart-latency-cache",
            ):
                self.assertIn(chart_id, html_text)

            aa_json = re.search(
                r'<script id="aa-data" type="application/json">(.*?)</script>',
                html_text,
                re.S,
            ).group(1)
            self.assertNotIn("</script>", aa_json)
            parsed = json.loads(aa_json.replace("<\\/", "</"))
            self.assertIsNone(parsed["rows"][0]["intelligence_index"])
            self.assertIsNone(parsed["rows"][0]["cost_per_task"])
            self.assertEqual(parsed["rows"][0]["name"], "NaN Model </script> \\u0020")

            # Idempotent re-injection with data: null
            render_html({"data": None}, out_path=out, template_path=out)
            aa_json2 = re.search(
                r'<script id="aa-data" type="application/json">(.*?)</script>',
                out.read_text(encoding="utf-8"),
                re.S,
            ).group(1)
            self.assertEqual(json.loads(aa_json2)["rows"], [])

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
                # Missing dist/index.html template exits cleanly
                with self.assertRaises(SystemExit):
                    build_charts.main()

                dist_dir = Path(tmp) / "dist"
                dist_dir.mkdir()
                (dist_dir / "index.html").write_text(
                    Path(old_cwd, "index.html").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                rc = build_charts.main()
                self.assertEqual(rc, 0)
                self.assertTrue((dist_dir / "charts.html").exists())
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
