#!/usr/bin/env python3
"""Normalize cached Artificial Analysis data and inject it into the built single-file HTML."""

from __future__ import annotations

import html
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CAPABILITY_FIELDS = (
    ("finance", "artificial_analysis_finance_and_accounting_index", "Finance & Accounting"),
    ("strategy", "artificial_analysis_strategy_and_ops_index", "Strategy & Ops"),
    ("legal", "artificial_analysis_legal_index", "Legal"),
    ("healthcare", "artificial_analysis_healthcare_and_medical_index", "Healthcare & Medical"),
    ("engineering", "artificial_analysis_engineering_index", "Engineering"),
    ("economics", "artificial_analysis_economics_index", "Economics"),
)

DEFAULT_TEMPLATE_PATH = Path("dist/index.html")
DEFAULT_OUT_PATH = Path("dist/charts.html")

_DATA_SCRIPT_RE = re.compile(
    r'(<script id="aa-data" type="application/json">)(.*?)(</script>)',
    re.DOTALL,
)
_TITLE_RE = re.compile(r"<title>.*?</title>", re.DOTALL)
_SUMMARY_META_RE = re.compile(
    r'<div class="meta" id="summary-meta"[^>]*>.*?</div>',
    re.DOTALL,
)
_FOOTER_RE = re.compile(
    r'<footer id="page-footer">.*?</footer>',
    re.DOTALL,
)


def extract_chart_rows(models: list[dict]) -> list[dict]:
    """Normalize raw API model objects into flat chart rows preserving None."""
    rows: list[dict] = []
    for m in models:
        evals = m.get("evaluations") or {}
        cost_obj = m.get("artificial_analysis_intelligence_index_cost") or {}
        cpt_obj = cost_obj.get("cost_per_task")
        cost_per_task = cpt_obj.get("total_cost") if isinstance(cpt_obj, dict) else None
        pricing = m.get("pricing") or {}
        p_in = pricing.get("price_1m_input_tokens")
        p_out = pricing.get("price_1m_output_tokens")
        p_cache = pricing.get("price_1m_cache_hit_tokens")

        blended = (
            round((3.0 * p_in + p_out) / 4.0, 6)
            if p_in is not None and p_out is not None
            else None
        )
        cache_discount = (
            round((1.0 - (p_cache / p_in)) * 100.0, 2)
            if p_in is not None and p_in > 0 and p_cache is not None
            else None
        )

        pv3 = m.get("performance_v3") or {}
        tps = pv3.get("mean_output_tokens_per_second")
        ttft = pv3.get("mean_time_to_first_token_seconds")
        ttfat = pv3.get("mean_time_to_first_answer_token_seconds")
        thinking_wait = (
            round(ttfat - ttft, 4)
            if ttfat is not None and ttft is not None
            else None
        )
        perf = m.get("performance") or {}
        e2e_s = perf.get("median_end_to_end_response_time_seconds")
        out_equiv_tokens_k = (
            round((cost_per_task / p_out) * 1000.0, 2)
            if cost_per_task is not None and cost_per_task > 0 and p_out is not None and p_out > 0
            else None
        )
        est_task_gen_s = (
            round(((cost_per_task / p_out) * 1_000_000.0) / tps, 2)
            if cost_per_task is not None
            and cost_per_task > 0
            and p_out is not None
            and p_out > 0
            and tps is not None
            and tps > 0
            else None
        )

        creator_obj = m.get("model_creator")
        creator = (
            creator_obj.get("name")
            if isinstance(creator_obj, dict) and creator_obj.get("name")
            else "Unknown"
        )

        row = {
            "id": m.get("id"),
            "name": m.get("name") or m.get("slug") or "Unknown",
            "slug": m.get("slug"),
            "creator": creator,
            "release_date": m.get("release_date"),
            "intelligence_index": evals.get("artificial_analysis_intelligence_index"),
            "cost_per_task": cost_per_task,
            "suite_total_cost": cost_obj.get("total_cost"),
            "price_1m_input": p_in,
            "price_1m_output": p_out,
            "price_1m_cache_hit": p_cache,
            "blended_price_3_to_1": blended,
            "cache_discount_pct": cache_discount,
            "output_tps": tps,
            "ttft_s": ttft,
            "ttfat_s": ttfat,
            "thinking_wait_s": thinking_wait,
            "e2e_s": e2e_s,
            "out_equiv_tokens_k": out_equiv_tokens_k,
            "est_task_gen_s": est_task_gen_s,
        }
        for short_key, api_key, _ in CAPABILITY_FIELDS:
            row[f"cap_{short_key}"] = evals.get(api_key)
        rows.append(row)
    return rows


def compute_pareto_frontier(points: list[dict], x_key: str, y_key: str) -> list[dict]:
    """Return non-dominated points minimizing x (>= 0) and maximizing y."""
    valid = [
        p
        for p in points
        if p.get(x_key) is not None and p.get(y_key) is not None and p[x_key] >= 0
    ]
    valid.sort(key=lambda p: (p[x_key], -p[y_key]))
    frontier: list[dict] = []
    best_y = float("-inf")
    for p in valid:
        if p[y_key] > best_y:
            frontier.append(p)
            best_y = p[y_key]
    return frontier


def _sanitize_non_finite(obj):
    """Recursively replace non-finite floats (NaN/Inf) with None for valid JSON."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_non_finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_non_finite(v) for v in obj]
    return obj


def _format_sync_time(iso: str) -> str:
    """Format ISO-8601 timestamp as 'YYYY-MM-DD HH:MM UTC' matching JS formatSyncTime."""
    if not iso:
        return "unknown"
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return str(iso)


def render_html(
    payload: dict,
    out_path: Path = DEFAULT_OUT_PATH,
    template_path: Path = DEFAULT_TEMPLATE_PATH,
) -> Path:
    """Inject normalized Artificial Analysis data into the Vite single-file HTML template."""
    if not template_path.exists():
        raise FileNotFoundError(
            f"Missing HTML template {template_path}. Run `npm run build` first."
        )
    template = template_path.read_text(encoding="utf-8")

    rows = _sanitize_non_finite(extract_chart_rows(payload.get("data") or []))
    cap_meta = [{"key": f"cap_{k}", "label": lbl} for k, _, lbl in CAPABILITY_FIELDS]
    data_blob = {
        "synced_at": payload.get("synced_at", "unknown"),
        "tier": payload.get("tier", "free"),
        "intelligence_index_version": payload.get("intelligence_index_version", "?"),
        "rows": rows,
        "capabilities": cap_meta,
    }
    safe_json = json.dumps(data_blob, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    title_ver = html.escape(str(data_blob["intelligence_index_version"]))
    synced_str = html.escape(str(data_blob["synced_at"]))
    synced_display = html.escape(_format_sync_time(str(data_blob["synced_at"])))

    if not _DATA_SCRIPT_RE.search(template):
        raise ValueError(f"Template {template_path} is missing <script id=\"aa-data\"> placeholder.")

    html_doc = _DATA_SCRIPT_RE.sub(
        lambda m: f"{m.group(1)}{safe_json}{m.group(3)}",
        template,
        count=1,
    )
    html_doc = _TITLE_RE.sub(
        lambda _: f"<title>Artificial Analysis Free-Tier Charts (II v{title_ver})</title>",
        html_doc,
        count=1,
    )
    html_doc = _SUMMARY_META_RE.sub(
        lambda _: (
            f'<div class="meta" id="summary-meta" title="{synced_str}">'
            f"II v{title_ver} · synced {synced_display}</div>"
        ),
        html_doc,
        count=1,
    )
    html_doc = _FOOTER_RE.sub(
        lambda _: (
            '<footer id="page-footer">\n'
            '    Data sourced from <a href="https://artificialanalysis.ai/" target="_blank" '
            'rel="noopener noreferrer">Artificial Analysis</a>\n'
            f'    (Free tier API v2 · Intelligence Index v{title_ver} · '
            f'<span title="{synced_str}">Synced {synced_display}</span>).\n'
            "  </footer>"
        ),
        html_doc,
        count=1,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=out_path.parent, delete=False, suffix=".tmp"
        ) as tmp_file:
            tmp_file.write(html_doc)
            tmp_name = tmp_file.name
        os.replace(tmp_name, out_path)
    except Exception:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise
    return out_path


def main() -> int:
    in_path = Path("data/language_models.json")
    if not in_path.exists():
        raise SystemExit(f"Missing {in_path}. Run `python3 sync.py` first.")
    if not DEFAULT_TEMPLATE_PATH.exists():
        raise SystemExit(f"Missing {DEFAULT_TEMPLATE_PATH}. Run `npm run build` first.")
    payload = json.loads(in_path.read_text(encoding="utf-8"))
    out_path = render_html(payload)
    print(f"Generated {out_path} ({len(payload.get('data') or [])} models)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
