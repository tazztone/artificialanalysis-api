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


if __name__ == "__main__":
    unittest.main()
