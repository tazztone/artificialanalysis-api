#!/usr/bin/env python3
"""On-demand sync for Artificial Analysis v2 free-tier language models."""

from __future__ import annotations

import json
import os
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://artificialanalysis.ai/api/v2/language/models/free"


def load_api_key(env_path: Path = Path(".env")) -> str:
    """Return AA_API_KEY from environment or .env file."""
    if val := os.environ.get("AA_API_KEY", "").strip():
        return val
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key_name = key.strip()
            if key_name.startswith("export "):
                key_name = key_name[7:].strip()
            if key_name != "AA_API_KEY":
                continue
            value = value.strip()
            if value and value[0] in ('"', "'"):
                quote = value[0]
                end = value.find(quote, 1)
                value = value[1:end] if end != -1 else value[1:].strip()
            else:
                value = value.split("#", 1)[0].strip()
            if value:
                return value
    raise ValueError("AA_API_KEY not found in environment or .env")


def fetch_page(
    api_key: str,
    page: int,
    opener=urllib.request.urlopen,
) -> tuple[dict, dict[str, str]]:
    """Fetch one page of free-tier language models and return (json_body, headers)."""
    req = urllib.request.Request(
        f"{BASE_URL}?page={page}",
        headers={
            "x-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "aa-charts/1.0",
        },
    )
    try:
        with opener(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            headers = {k: v for k, v in resp.headers.items()}
            return body, headers
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        retry_msg = f" (Retry-After: {retry_after}s)" if retry_after else ""
        raise RuntimeError(f"HTTP {exc.code} on page {page}{retry_msg}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Request/parse error on page {page}: {exc}") from exc


def sync_language_models(
    api_key: str,
    out_path: Path = Path("data/language_models.json"),
    fetch_fn=fetch_page,
) -> dict:
    """Fetch all pages, deduplicate by model id, and write cache atomically."""
    models_by_id: dict[str, dict] = {}
    tier = "free"
    ii_version = None
    page = 1
    max_pages = 10
    has_more = False

    while page <= max_pages:
        payload, _headers = fetch_fn(api_key, page)
        if not isinstance(payload, dict):
            raise RuntimeError(f"Invalid API response on page {page}: expected JSON object")
        tier = payload.get("tier", tier)
        ii_version = payload.get("intelligence_index_version", ii_version)
        for item in (payload.get("data") or []):
            model_id = item.get("id")
            if model_id and model_id not in models_by_id:
                models_by_id[model_id] = item
        pagination = payload.get("pagination") or {}
        total_pages = pagination.get("total_pages")
        if isinstance(total_pages, int) and not isinstance(total_pages, bool) and total_pages > 0:
            max_pages = min(total_pages + 5, 50)
        has_more = bool(pagination.get("has_more"))
        if not has_more:
            break
        page += 1

    if has_more:
        raise RuntimeError(f"Pagination exceeded max_pages={max_pages} with has_more still true.")

    models = list(models_by_id.values())
    record = {
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "tier": tier,
        "intelligence_index_version": ii_version,
        "count": len(models),
        "data": models,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=out_path.parent, delete=False, suffix=".tmp"
        ) as tmp_file:
            tmp_file.write(json.dumps(record, indent=2))
            tmp_name = tmp_file.name
        os.replace(tmp_name, out_path)
    except Exception:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise
    return record


def main() -> int:
    api_key = load_api_key()
    out_path = Path("data/language_models.json")
    last_headers: dict[str, str] = {}

    def tracked_fetch(key: str, page: int) -> tuple[dict, dict[str, str]]:
        body, hdrs = fetch_page(key, page)
        last_headers.clear()
        last_headers.update({k.lower(): v for k, v in hdrs.items()})
        return body, hdrs

    record = sync_language_models(api_key, out_path=out_path, fetch_fn=tracked_fetch)
    remaining = last_headers.get("x-ratelimit-remaining", "?")
    reset = last_headers.get("x-ratelimit-reset", "?")
    print(
        f"Synced {record['count']} models (tier={record['tier']}, "
        f"II v{record['intelligence_index_version']}) -> {out_path} | "
        f"rate limit remaining={remaining}, reset={reset}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
