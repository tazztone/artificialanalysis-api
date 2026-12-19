#!/usr/bin/env python3
"""Build interactive Plotly HTML charts from cached Artificial Analysis free-tier data."""

from __future__ import annotations

import html
import json
import math
import os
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

PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js"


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
            if cost_per_task is not None and cost_per_task > 0 and p_out is not None and p_out > 0 and tps is not None and tps > 0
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


def render_html(payload: dict, out_path: Path = Path("dist/charts.html")) -> Path:
    """Render self-contained interactive Plotly HTML dashboard from cached payload."""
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

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="description" content="Interactive Pareto frontier dashboard for Artificial Analysis free-tier LLM benchmarks: Intelligence Index, cost per task, wait time, speed, capabilities, and release timeline." />
  <title>Artificial Analysis Free-Tier Charts (II v{title_ver})</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%230f172a'/%3E%3Cpath d='M7 22L13 15L18 18L25 9' fill='none' stroke='%2338bdf8' stroke-width='3' stroke-linecap='round' stroke-linejoin='round'/%3E%3Ccircle cx='25' cy='9' r='2.5' fill='%2322c55e'/%3E%3C/svg%3E" />
  <script src="{PLOTLY_CDN}"></script>
  <style>
    :root {{ color-scheme: dark; --bg:#0f172a; --card:#1e293b; --text:#e2e8f0; --muted:#94a3b8; --border:#334155; --accent:#38bdf8; --accent-soft:rgba(56,189,248,0.12); --warn:#f59e0b; --controls-bg:rgba(15,23,42,0.98); --inspector-bg:rgba(15,23,42,0.48); --btn-bg:#334155; --btn-text:#e2e8f0; }}
    :root[data-theme="light"] {{ color-scheme: light; --bg:#f8fafc; --card:#ffffff; --text:#0f172a; --muted:#475569; --border:#cbd5e1; --accent:#0284c7; --accent-soft:rgba(2,132,199,0.10); --warn:#b45309; --controls-bg:rgba(248,250,252,0.98); --inspector-bg:#f1f5f9; --btn-bg:#e2e8f0; --btn-text:#0f172a; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); }}
    header {{ padding:10px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; }}
    .header-actions {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; font-size:0.84rem; }}
    .model-badge {{ background:var(--card); border:1px solid var(--border); border-radius:999px; padding:4px 10px; font-size:0.8rem; color:var(--text); font-weight:500; }}
    h1 {{ margin:0; font-size:1.15rem; }}
    .meta {{ font-size:0.85rem; color:var(--muted); }}
    .jump-nav {{ position:sticky; top:0; z-index:10; background:var(--controls-bg); padding:5px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:0.8rem; }}
    .jump-nav a {{ color:var(--muted); text-decoration:none; padding:3px 9px; border-radius:999px; border:1px solid transparent; transition:color 0.15s, border-color 0.15s, background 0.15s; }}
    .jump-nav a:hover {{ color:var(--text); border-color:var(--border); }}
    .jump-nav a.is-active {{ color:var(--text); border-color:var(--accent); background:var(--accent-soft); }}
    .controls {{ background:var(--controls-bg); padding:8px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:8px 16px; align-items:center; font-size:0.84rem; }}
    .controls[hidden] {{ display:none; }}
    .control-group {{ display:flex; flex-wrap:wrap; gap:10px 12px; align-items:center; }}
    .group-label {{ font-size:0.72rem; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); font-weight:600; }}
    .controls label {{ display:flex; align-items:center; gap:6px; }}
    select, input[type="date"], input[type="search"], input[type="text"] {{ background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:4px 8px; }}
    select {{ max-width:195px; }}
    .btn-sm {{ background:var(--btn-bg); color:var(--btn-text); border:1px solid transparent; border-radius:6px; padding:5px 10px; cursor:pointer; font-size:0.82rem; }}
    .btn-sm:hover:not(:disabled) {{ border-color:var(--accent); filter:brightness(1.08); }}
    .btn-sm:disabled {{ opacity:0.45; cursor:not-allowed; }}
    a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, th[data-sort]:focus-visible {{ outline:2px solid var(--accent); outline-offset:2px; }}
    .active-filters-bar {{ background:var(--bg); padding:8px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:0.8rem; }}
    .active-filters-bar[hidden] {{ display:none; }}
    .filter-chip {{ display:inline-flex; align-items:center; gap:6px; background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:999px; padding:3px 10px; cursor:pointer; font-size:0.78rem; }}
    .filter-chip:hover {{ border-color:var(--accent); }}
    .exclusion-panel {{ background:var(--card); border-bottom:1px solid var(--border); padding:12px 24px; display:flex; flex-direction:column; gap:10px; font-size:0.85rem; }}
    .exclusion-panel[hidden] {{ display:none; }}
    .exclusion-row {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; }}
    .exclusion-subgroup {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; }}
    .exclusion-subgroup--presets {{ padding-left:12px; border-left:1px solid var(--border); }}
    .provider-grid {{ display:flex; flex-wrap:wrap; gap:6px 8px; align-items:center; max-height:180px; overflow-y:auto; width:100%; padding:4px 0; }}
    .provider-pill {{ display:inline-flex; align-items:center; gap:5px; cursor:pointer; background:var(--bg); border:1px solid var(--border); border-radius:999px; padding:2px 9px; font-size:0.78rem; }}
    .provider-pill[hidden] {{ display:none; }}
    .provider-swatch {{ width:8px; height:8px; border-radius:50%; display:inline-block; flex:0 0 auto; }}
    .provider-pill.is-preset-masked {{ opacity:0.38; }}
    .inline-note {{ font-size:0.78rem; color:var(--warn); }}
    main {{ padding:20px 24px; display:grid; grid-template-columns:1fr; gap:20px; max-width:1400px; margin:0 auto; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; scroll-margin-top:46px; }}
    .card-note {{ font-size:0.8rem; color:var(--muted); margin:4px 0 8px; }}
    .chart {{ width:100%; height:540px; }}
    .cdn-error {{ display:flex; align-items:center; justify-content:center; height:100%; min-height:140px; padding:16px; text-align:center; color:var(--muted); border:1px dashed var(--border); border-radius:8px; font-size:0.9rem; }}
    .hover-inspector {{ display:flex; flex-wrap:nowrap; align-items:center; justify-content:space-between; gap:10px; height:62px; box-sizing:border-box; padding:6px 12px; margin:0 0 8px; font-size:0.78rem; line-height:1.35; color:var(--muted); background:var(--inspector-bg); border:1px solid var(--border); border-radius:8px; overflow:hidden; }}
    .hover-inspector.is-pinned {{ border-color:var(--accent); color:var(--text); }}
    .inspector-text {{ flex:1 1 auto; min-width:0; max-height:48px; overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }}
    .inspector-actions {{ display:flex; flex-wrap:nowrap; flex:0 0 auto; gap:6px; margin-top:0; align-items:center; }}
    .inspector-btn {{ background:var(--btn-bg); color:var(--btn-text); border:1px solid var(--border); border-radius:5px; padding:2px 8px; cursor:pointer; font-size:0.75rem; white-space:nowrap; }}
    .inspector-btn:hover {{ border-color:var(--accent); }}
    .hover-inspector b {{ color:var(--text, inherit); }}
    .table-header {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; margin-bottom:10px; }}
    .table-scroll {{ max-height:480px; overflow:auto; border:1px solid var(--border); border-radius:8px; }}
    .table-footer {{ display:flex; justify-content:center; padding-top:10px; }}
    .table-footer[hidden] {{ display:none; }}
    #model-table {{ width:100%; border-collapse:collapse; font-size:0.8rem; }}
    #model-table th {{ position:sticky; top:0; background:var(--card); text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); cursor:pointer; user-select:none; white-space:nowrap; }}
    #model-table th[data-sort]:hover {{ color:var(--accent); }}
    #model-table td {{ padding:6px 10px; border-bottom:1px solid var(--border); white-space:nowrap; }}
    #model-table td.num, #model-table th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
    #model-table td:first-child, #model-table th:first-child {{ position:sticky; left:0; background:var(--card); box-shadow:1px 0 0 var(--border); }}
    #model-table td:first-child {{ z-index:1; }}
    #model-table th:first-child {{ z-index:3; }}
    #model-table tbody tr:hover {{ background:rgba(148,163,184,0.08); }}
    .table-model-link {{ background:none; border:0; color:var(--accent); cursor:pointer; padding:0; font:inherit; text-align:left; }}
    .table-model-link:hover {{ text-decoration:underline; }}
    #exclude-models {{ min-width:240px; }}
    footer {{ padding:16px 24px 28px; text-align:center; font-size:0.85rem; color:var(--muted); border-top:1px solid var(--border); }}
    a {{ color:var(--accent); }}
    @media (max-width: 900px) {{
      header, .jump-nav, .controls, .active-filters-bar, .exclusion-panel, main {{ padding-left:12px; padding-right:12px; }}
      .jump-nav {{ flex-wrap:nowrap; overflow-x:auto; white-space:nowrap; -webkit-overflow-scrolling:touch; scrollbar-width:thin; }}
      .jump-nav a {{ flex:0 0 auto; }}
      .card {{ scroll-margin-top:76px; }}
      .chart {{ height:420px; }}
      .hover-inspector {{ height:auto; min-height:62px; flex-wrap:wrap; }}
      .inspector-actions {{ flex-wrap:wrap; }}
      .exclusion-subgroup--presets {{ padding-left:0; border-left:0; }}
      #exclude-models {{ min-width:0; width:100%; }}
    }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Artificial Analysis — Free-Tier Model Explorer</h1>
      <div class="meta" id="summary-meta" title="{synced_str}">II v{title_ver} · synced {synced_display}</div>
    </div>
    <div class="header-actions">
      <span id="model-count-badge" class="model-badge">0/0 models</span>
      <label>Theme:
        <select id="theme-toggle">
          <option value="dark" selected>Dark</option>
          <option value="light">Light (AA)</option>
        </select>
      </label>
      <button id="toggle-controls" type="button" class="btn-sm" aria-expanded="true">Hide Filters</button>
    </div>
  </header>
  <nav class="jump-nav" aria-label="Chart sections">
    <a href="#card-cost">Cost/Task</a>
    <a href="#card-cost-time">II × Cost × Time</a>
    <a href="#card-wait">Wait Time</a>
    <a href="#card-blended">Blended Price</a>
    <a href="#card-capabilities">Capabilities</a>
    <a href="#card-timeline">Timeline</a>
    <a href="#card-latency-cache">Latency &amp; Cache</a>
    <a href="#table-card">Model Table</a>
  </nav>
  <section id="controls-bar" class="controls">
    <div class="control-group">
      <span class="group-label">Filter</span>
      <label>Creator:
        <select id="creator-filter"><option value="__ALL__">All Creators</option></select>
      </label>
      <label>Released from:
        <input id="date-filter" type="date" />
      </label>
      <label>Min II:
        <select id="min-ii-filter">
          <option value="0" selected>All II</option>
          <option value="20">20+</option>
          <option value="35">35+</option>
          <option value="50">50+</option>
          <option value="55">55+</option>
          <option value="60">60+</option>
        </select>
      </label>
      <label>Search:
        <input id="search-filter" type="search" placeholder="Model or creator... (/)" />
      </label>
      <label title="Include $0 models (cost charts)"><input id="zero-filter" type="checkbox" checked /> Include $0</label>
      <label>Preset:
        <select id="preset-filter">
          <option value="__NONE__" selected>None</option>
          <option value="top_labs">Top Frontier Labs</option>
          <option value="big3">Big 3 US Labs</option>
          <option value="challengers">Challenger Labs</option>
          <option value="reasoning_only">Reasoning Frontier</option>
          <option value="paid_frontier">Paid Frontier</option>
        </select>
      </label>
      <button id="toggle-exclusions" type="button" class="btn-sm" aria-expanded="false" aria-controls="exclusion-panel">Filter Providers / Models</button>
      <button id="reset-filters" type="button" class="btn-sm">Reset</button>
    </div>
    <div class="control-group">
      <span class="group-label">Display</span>
      <label>X Scale:
        <select id="scale-filter">
          <option value="log" selected>Log</option>
          <option value="linear">Linear</option>
        </select>
      </label>
      <label>Time:
        <select id="wait-metric">
          <option value="e2e_s" selected>E2E Response (s)</option>
          <option value="est_task_gen_s">Est. Task Gen* (s)</option>
          <option value="ttfat_s">TTFAT (s)</option>
          <option value="est_500_tok_s">Est. 500-tok (s)</option>
        </select>
      </label>
      <label>Color:
        <select id="color-mode">
          <option value="speed" selected>Speed (tok/s)</option>
          <option value="time">Time (selected)</option>
          <option value="creator">Creator + Family Lines</option>
        </select>
      </label>
      <label>Labels:
        <select id="label-mode">
          <option value="auto" selected>Families (auto)</option>
          <option value="pareto">All Pareto</option>
          <option value="off">Off</option>
        </select>
      </label>
      <label title="Always show reasoning-effort model lines"><input id="show-family-lines" type="checkbox" /> Model lines</label>
      <label title="Dim non-Pareto models and focus frontier"><input id="pareto-only" type="checkbox" /> Pareto only</label>
    </div>
  </section>
  <section id="active-filters-bar" class="active-filters-bar" hidden></section>
  <section id="exclusion-panel" class="exclusion-panel" hidden>
    <div class="exclusion-row">
      <strong>Providers:</strong>
      <input id="provider-search" type="search" placeholder="Filter providers..." />
      <button id="providers-all" type="button" class="btn-sm">All</button>
      <button id="providers-none" type="button" class="btn-sm">None</button>
      <span id="creator-override-note" class="inline-note" hidden></span>
      <div id="provider-checkboxes" class="provider-grid"></div>
    </div>
    <div class="exclusion-row">
      <div class="exclusion-subgroup">
        <label>Hide models:
          <input id="exclude-models" type="search" placeholder="Hide models (comma-separated)..." />
        </label>
        <span id="last-clicked-action"></span>
      </div>
      <div class="exclusion-subgroup exclusion-subgroup--presets">
        <input id="save-preset-name" type="text" placeholder="Custom preset name..." />
        <button id="save-preset-btn" type="button" class="btn-sm">Save Preset</button>
        <button id="delete-preset-btn" type="button" class="btn-sm" disabled>Delete Custom</button>
      </div>
    </div>
  </section>
  <main>
    <section id="card-cost" class="card">
      <div id="note-cost" class="card-note"></div>
      <div id="inspector-cost" class="hover-inspector">Hover a point for details.</div>
      <div id="chart-cost" class="chart"></div>
    </section>
    <section id="card-cost-time" class="card">
      <div id="note-cost-time" class="card-note"></div>
      <div id="inspector-cost-time" class="hover-inspector">Hover a point for details.</div>
      <div id="chart-cost-time" class="chart"></div>
    </section>
    <section id="card-wait" class="card">
      <div id="note-wait" class="card-note">Free-tier proxy for task wall time: Time to First Answer Token (TTFAT) vs. Intelligence vs. Output Speed.</div>
      <div id="inspector-wait" class="hover-inspector">Hover a point for details.</div>
      <div id="chart-wait" class="chart"></div>
    </section>
    <section id="card-blended" class="card">
      <div id="note-blended" class="card-note"></div>
      <div id="inspector-blended" class="hover-inspector">Hover a point for details.</div>
      <div id="chart-blended" class="chart"></div>
    </section>
    <section id="card-capabilities" class="card">
      <div class="card-note">Top 25 models by average capability score across Artificial Analysis's 6 Capability Indexes.</div>
      <div id="chart-capabilities" class="chart" style="height:620px;"></div>
    </section>
    <section id="card-timeline" class="card">
      <div class="card-note">Release date vs. Intelligence Index with cumulative Intelligence frontier.</div>
      <div id="inspector-timeline" class="hover-inspector">Hover a point for details.</div>
      <div id="chart-timeline" class="chart"></div>
    </section>
    <section id="card-latency-cache" class="card">
      <div id="note-latency-cache" class="card-note">Top: Thinking wait (TTFT to TTFAT, up to 15 slowest with TTFT data). Bottom: Prompt-cache discount % (top 15 with input &gt; $0).</div>
      <div id="chart-latency-cache" class="chart" style="height:820px;"></div>
    </section>
    <section id="table-card" class="card">
      <div class="table-header">
        <div>
          <strong>Filtered Model Comparison Table</strong>
          <span id="table-count" class="meta"></span>
        </div>
        <button id="export-csv-btn" type="button" class="btn-sm">Export CSV</button>
      </div>
      <div class="table-scroll">
        <table id="model-table">
          <thead>
            <tr>
              <th scope="col" data-sort="name" tabindex="0" aria-sort="none">Model</th>
              <th scope="col" data-sort="creator" tabindex="0" aria-sort="none">Creator</th>
              <th scope="col" data-sort="release_date" tabindex="0" aria-sort="none">Release</th>
              <th scope="col" data-sort="intelligence_index" class="num" tabindex="0" aria-sort="descending">II ↓</th>
              <th scope="col" data-sort="cost_per_task" class="num" tabindex="0" aria-sort="none">Cost/Task</th>
              <th scope="col" data-sort="blended_price_3_to_1" class="num" tabindex="0" aria-sort="none">Blended $/1M</th>
              <th scope="col" data-sort="output_tps" class="num" tabindex="0" aria-sort="none">Speed</th>
              <th scope="col" data-sort="ttfat_s" class="num" tabindex="0" aria-sort="none">TTFAT</th>
              <th scope="col" data-sort="e2e_s" data-col="e2e_s" class="num" tabindex="0" aria-sort="none">E2E</th>
              <th scope="col" data-sort="out_equiv_tokens_k" class="num" tabindex="0" aria-sort="none">Out-Equiv Tok</th>
              <th scope="col" data-sort="est_task_gen_s" class="num" tabindex="0" aria-sort="none">Est. Gen*</th>
              <th scope="col" data-sort="cache_discount_pct" class="num" tabindex="0" aria-sort="none">Cache %</th>
              <th scope="col">Action</th>
            </tr>
          </thead>
          <tbody id="model-table-body"></tbody>
        </table>
      </div>
      <div id="table-footer" class="table-footer" hidden>
        <button id="table-show-all-btn" type="button" class="btn-sm"></button>
      </div>
    </section>
  </main>
  <footer>
    Data sourced from <a href="https://artificialanalysis.ai/" target="_blank" rel="noopener noreferrer">Artificial Analysis</a>
    (Free tier API v2 · Intelligence Index v{title_ver} · <span title="{synced_str}">Synced {synced_display}</span>).
  </footer>
  <script id="aa-data" type="application/json">{safe_json}</script>
  <script>
    const PAYLOAD = JSON.parse(document.getElementById("aa-data").textContent);
    const PLASMA_DARK = [[0, "#0d0887"], [0.25, "#7e03a8"], [0.5, "#cc4778"], [0.75, "#f89540"], [1, "#f0f921"]];
    const PLASMA_LIGHT = [[0, "#2e1065"], [0.33, "#9d174d"], [0.66, "#ea580c"], [1, "#ca8a04"]];
    const LOG_TICK_CANDIDATES = [0.001, 0.002, 0.003, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2, 3, 5, 10, 20, 30, 50, 100, 200, 300, 500, 1000, 2000];
    const TIME_LOG_TICK_CANDIDATES = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400, 28800, 57600];
    const WAIT_METRICS = {{
      e2e_s: {{ label: "E2E Response Time (s)", short: "E2E (s)", title: "E2E Response Time", note: "Measured single-response wall time: median end-to-end response time (s) from Artificial Analysis." }},
      est_task_gen_s: {{ label: "Est. Task Gen Time* (s)", short: "Est. Task Gen*", title: "Est. Task Gen Time*", note: "Token-volume proxy: (cost_per_task / price_1m_output) ÷ output_tps. Output-equivalent upper bound (mixes input/cache cost; excludes $0 models)." }},
      ttfat_s: {{ label: "Mean Time to First Answer Token (s)", short: "TTFAT (s)", title: "Wait Time (TTFAT)", note: "Free-tier proxy for task wall time: Time to First Answer Token (TTFAT) vs. Intelligence." }},
      est_500_tok_s: {{ label: "Est. 500-Token Response Time (s)", short: "Est. 500-tok (s)", title: "Est. 500-Token Time", note: "Client-side 500-token estimate per AA convention: TTFAT + 500 / output_tps (requires both TTFAT and output_tps)." }},
    }};

    function themeTokens(theme) {{
      if (theme === "light") {{
        return {{
          isLight: true,
          plasma: PLASMA_LIGHT,
          paperBg: "#ffffff",
          plotBg: "#ffffff",
          text: "#0f172a",
          muted: "#475569",
          accent: "#0284c7",
          grid: "rgba(15,23,42,0.10)",
          markerStroke: "rgba(15, 23, 42, 0.28)",
          paretoLine: "#334155",
          paretoCreator: "#111827",
          paretoLabel: "#9a3412",
          zeroMarker: "#0891b2",
          zeroStroke: "#ffffff",
          noSpeed: "#64748b",
          sweetSpotRgb: "22, 163, 74",
          sweetSpotAlpha: 0.14,
          sweetSpotText: "rgba(21, 128, 61, 0.85)",
          barTtft: "#0284c7",
          barThinking: "#b45309",
          barCache: "#059669",
          capColorscale: "YlGnBu",
        }};
      }}
      return {{
        isLight: false,
        plasma: PLASMA_DARK,
        paperBg: "rgba(0,0,0,0)",
        plotBg: "#0f172a",
        text: "#e2e8f0",
        muted: "#94a3b8",
        accent: "#38bdf8",
        grid: "rgba(148,163,184,0.16)",
        markerStroke: "rgba(226, 232, 240, 0.45)",
        paretoLine: "#cbd5e1",
        paretoCreator: "#cbd5e1",
        paretoLabel: "#fdba74",
        zeroMarker: "#22d3ee",
        zeroStroke: "#0f172a",
        noSpeed: "#94a3b8",
        sweetSpotRgb: "34, 197, 94",
        sweetSpotAlpha: 0.16,
        sweetSpotText: "rgba(134, 239, 172, 0.8)",
        barTtft: "#38bdf8",
        barThinking: "#f59e0b",
        barCache: "#34d399",
        capColorscale: "YlGnBu",
      }};
    }}

    function buildSweetSpotImages(tokens, corner = "top-left") {{
      const rgb = tokens.sweetSpotRgb;
      const a = tokens.sweetSpotAlpha;
      const isBottomLeft = corner === "bottom-left";
      const cy = isBottomLeft ? "1" : "0";
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300" preserveAspectRatio="none">` +
        `<defs><radialGradient id="g" cx="0" cy="${{cy}}" r="1" gradientUnits="objectBoundingBox">` +
        `<stop offset="0" stop-color="rgb(${{rgb}})" stop-opacity="${{a}}"/>` +
        `<stop offset="1" stop-color="rgb(${{rgb}})" stop-opacity="0"/></radialGradient></defs>` +
        `<rect width="400" height="300" fill="url(#g)"/></svg>`;
      return [{{
        source: "data:image/svg+xml;utf8," + encodeURIComponent(svg),
        xref: "paper",
        yref: "paper",
        x: 0,
        y: isBottomLeft ? 0 : 1,
        sizex: 0.72,
        sizey: 0.65,
        xanchor: "left",
        yanchor: isBottomLeft ? "bottom" : "top",
        sizing: "stretch",
        layer: "below",
      }}];
    }}

    function formatDuration(sec) {{
      if (sec === null || sec === undefined) return "n/a";
      const n = Number(sec);
      if (!Number.isFinite(n)) return "n/a";
      if (n < 120) return `${{n.toFixed(Math.abs(n) < 1 ? 2 : 1)}}s`;
      if (n < 7200) return `${{(n / 60).toFixed(1)}}m`;
      return `${{(n / 3600).toFixed(1)}}h`;
    }}

    function formatTokensK(k) {{
      if (k === null || k === undefined) return "n/a";
      const n = Number(k);
      if (!Number.isFinite(n)) return "n/a";
      if (n >= 1000) return `${{(n / 1000).toFixed(2)}}M`;
      return `${{Math.round(n)}}k`;
    }}

    function formatInspectorData(d, isPinned = false) {{
      if (!d) return "";
      const parts = [
        `<b>${{escHtml(d.name)}}</b> (${{escHtml(d.creator || "n/a")}})`,
        `Released: ${{escHtml(d.release_date || "n/a")}}`,
        `II: ${{fmt(d.intelligence_index)}}`,
        `Cost/Task: $${{fmt(d.cost_per_task)}}`,
        `Blended 3:1: $${{fmt(d.blended_price_3_to_1)}}/1M`,
        `Speed: ${{fmt(d.output_tps, " tok/s")}}`,
        `E2E: ${{formatDuration(d.e2e_s)}}`,
        `TTFAT: ${{fmt(d.ttfat_s, "s")}} (TTFT ${{fmt(d.ttft_s, "s")}})`,
        `Out-Equiv Tok: ${{formatTokensK(d.out_equiv_tokens_k)}}`,
      ];
      if (d.est_task_gen_s !== null && d.est_task_gen_s !== undefined) {{
        parts.push(`Est. Gen*: ${{formatDuration(d.est_task_gen_s)}}`);
      }}
      return parts.join(" · ") + (isPinned ? "<br><i>Pinned · Esc to unpin</i>" : "<br><i>Click to pin actions · Click to hide / filter</i>");
    }}

    const pinnedByChart = new Map();

    function setInspector(divId, datum, pinHandlers) {{
      const el = document.getElementById(divId.replace("chart-", "inspector-"));
      if (!el) return;
      const activeDatum = datum || pinnedByChart.get(divId) || null;
      const isPinned = Boolean(!datum && pinnedByChart.has(divId)) || Boolean(pinHandlers);
      const stateKey = activeDatum ? `${{activeDatum.id || activeDatum.name}}|${{isPinned ? 1 : 0}}` : "EMPTY";
      if (!pinHandlers && el.__aaLastInspectorKey === stateKey) return;
      el.__aaLastInspectorKey = stateKey;
      if ("className" in el) {{
        el.className = isPinned ? "hover-inspector is-pinned" : "hover-inspector";
      }}
      if (!activeDatum) {{
        el.innerHTML = '<div class="inspector-text">Hover a point for details. <span>· Click any dot to pin &amp; filter</span></div>';
        return;
      }}
      el.innerHTML = `<div class="inspector-text">${{formatInspectorData(activeDatum, isPinned)}}</div>`;
      const handlers = pinHandlers || (isPinned ? el.__aaPinHandlers : null);
      if (isPinned && handlers && typeof document.createElement === "function" && typeof el.appendChild === "function") {{
        el.__aaPinHandlers = handlers;
        const bar = document.createElement("div");
        bar.className = "inspector-actions";
        const addBtn = (label, fn, title) => {{
          const b = document.createElement("button");
          b.type = "button";
          b.className = "inspector-btn";
          b.textContent = label;
          if (title) b.title = title;
          if (b.addEventListener) b.addEventListener("click", fn);
          if (bar.appendChild) bar.appendChild(b);
        }};
        addBtn("Hide model", () => handlers.onHide(activeDatum), `Hide ${{activeDatum.name}}`);
        if (activeDatum.creator) addBtn(`Only ${{activeDatum.creator}}`, () => handlers.onOnlyCreator(activeDatum));
        addBtn("Search family", () => handlers.onSearchFamily(activeDatum));
        addBtn("Unpin", () => handlers.onUnpin());
        el.appendChild(bar);
      }}
    }}

    function formatSyncTime(iso) {{
      if (!iso) return "unknown";
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso);
      const pad = n => String(n).padStart(2, "0");
      return `${{d.getUTCFullYear()}}-${{pad(d.getUTCMonth() + 1)}}-${{pad(d.getUTCDate())}} ${{pad(d.getUTCHours())}}:${{pad(d.getUTCMinutes())}} UTC`;
    }}

    let plotRevision = 0;

    function plotChart(divId, traces, layout, config = {{ responsive: true }}) {{
      const lay = {{ ...layout, datarevision: ++plotRevision }};
      if (typeof Plotly !== "undefined" && typeof Plotly.react === "function") {{
        return Plotly.react(divId, traces, lay, config);
      }}
      if (typeof Plotly !== "undefined" && typeof Plotly.newPlot === "function") {{
        return Plotly.newPlot(divId, traces, lay, config);
      }}
      const el = document.getElementById(divId);
      if (el && "innerHTML" in el && !(el.dataset && el.dataset.cdnError)) {{
        el.innerHTML = '<div class="cdn-error">Chart library failed to load from cdn.plot.ly. Check network/ad-blocker and reload.</div>';
        if (el.dataset) el.dataset.cdnError = "1";
      }}
    }}

    function debounceIfBrowser(fn, delayMs = 150) {{
      let timer = null;
      return (...args) => {{
        if (typeof window === "undefined" || typeof setTimeout !== "function") {{
          return fn(...args);
        }}
        if (timer !== null && typeof clearTimeout === "function") clearTimeout(timer);
        timer = setTimeout(() => {{
          timer = null;
          fn(...args);
        }}, delayMs);
      }};
    }}

    function legendTopMargin(itemCount, containerW, hasLegend) {{
      if (!hasLegend) return 84;
      const cols = Math.max(1, Math.floor((containerW - 92) / 115));
      const rows = Math.max(1, Math.ceil(itemCount / cols));
      return Math.max(98, 76 + rows * 20);
    }}

    function baseLayout(tokens) {{
      return {{
        paper_bgcolor: tokens.paperBg,
        plot_bgcolor: tokens.plotBg,
        font: {{ color: tokens.text }},
        margin: {{ l: 64, r: 28, t: 84, b: 56 }},
        hovermode: "closest",
        hoverdistance: 14,
        modebar: {{ bgcolor: "transparent", color: tokens.muted, activecolor: tokens.accent }},
      }};
    }}

    function buildLogTicks(minX, maxX, isCost) {{
      if (!Number.isFinite(minX) || !Number.isFinite(maxX) || minX <= 0 || maxX <= 0) {{
        return {{ tickvals: [], ticktext: [] }};
      }}
      const useTimeTicks = !isCost && maxX > 500;
      const candidates = useTimeTicks ? TIME_LOG_TICK_CANDIDATES : LOG_TICK_CANDIDATES;
      const lo = minX * 0.85;
      const hi = maxX * 1.15;
      const tickvals = [];
      let lastLog = -Infinity;
      for (const v of candidates) {{
        if (v < lo || v > hi) continue;
        const lv = Math.log10(v);
        if (lv - lastLog >= 0.26) {{
          tickvals.push(v);
          lastLog = lv;
        }}
      }}
      if (tickvals.length === 0) {{
        const minExp = Math.floor(Math.log10(minX));
        const maxExp = Math.ceil(Math.log10(maxX));
        for (let e = minExp; e <= maxExp; e++) {{
          const v = Number((10 ** e).toPrecision(12));
          if (v >= lo && v <= hi) tickvals.push(v);
        }}
      }}
      if (tickvals.length === 0) {{
        const nearest = candidates.reduce((best, v) =>
          Math.abs(Math.log10(v) - Math.log10(minX)) < Math.abs(Math.log10(best) - Math.log10(minX)) ? v : best
        );
        tickvals.push(nearest);
      }}
      const ticktext = tickvals.map(v => {{
        if (isCost) return `$${{v}}`;
        if (useTimeTicks && v >= 600) {{
          return v >= 3600 ? `${{v / 3600}}h` : `${{v / 60}}m`;
        }}
        return `${{v}}s`;
      }});
      return {{ tickvals, ticktext }};
    }}

    function shortLabel(name) {{
      return String(name ?? "").replace(/,\\s*Default Fallback(?=\\))/g, "");
    }}

    const EFFORT_RE = /\\s*\\((Minimal|Low|Medium|High|Xhigh|Max|Reasoning|Non-reasoning)(?:,\\s*(?:Minimal|Low|Medium|High|Xhigh|Max|Default Fallback|Based on [^)]+))*\\)\\s*$/i;
    const EFFORT_RANKS = {{ minimal: 0, low: 1, medium: 2, high: 3, xhigh: 4, max: 5, reasoning: 3 }};
    const EFFORT_SHORT_TAGS = {{ minimal: "Min", low: "L", medium: "M", high: "H", xhigh: "Xh", max: "Max", reasoning: "R" }};

    function parseEffortVariant(name) {{
      const s = String(name ?? "").trim();
      const m = s.match(EFFORT_RE);
      if (!m) {{
        return {{ family: s, tag: null, rank: -1, isReasoning: false }};
      }}
      const tag = m[1];
      const key = tag.toLowerCase();
      const family = s.slice(0, m.index).trim();
      if (key === "non-reasoning") {{
        return {{ family, tag, rank: -1, isReasoning: false }};
      }}
      return {{ family, tag, rank: EFFORT_RANKS[key], isReasoning: true }};
    }}

    const AA_FRONTIER_COMPANIES = ["OpenAI", "Anthropic", "Google", "Meta", "Kimi", "Alibaba", "SpaceXAI", "DeepSeek", "Z AI"];
    const CREATOR_PALETTE_DARK = {{
      Anthropic: "#e07a5f",
      OpenAI: "#f8fafc",
      Google: "#22c55e",
      Meta: "#38bdf8",
      Kimi: "#14b8a6",
      Alibaba: "#f97316",
      SpaceXAI: "#a78bfa",
      DeepSeek: "#6366f1",
      "Z AI": "#ec4899",
      Mistral: "#facc15",
      Other: "#94a3b8",
    }};
    const CREATOR_PALETTE_LIGHT = {{
      Anthropic: "#b94a38",
      OpenAI: "#111827",
      Google: "#16a34a",
      Meta: "#0284c7",
      Kimi: "#0d9488",
      Alibaba: "#f59e0b",
      SpaceXAI: "#7c3aed",
      DeepSeek: "#4338ca",
      "Z AI": "#db2777",
      Mistral: "#ca8a04",
      Other: "#64748b",
    }};
    const FALLBACK_CREATOR_COLORS = ["#0ea5e9", "#f43f5e", "#14b8a6", "#8b5cf6", "#f59e0b", "#84cc16", "#e11d48", "#0284c7"];

    function selectTopCreators(rows, maxCount = 9) {{
      const counts = new Map();
      for (const r of rows) counts.set(r.creator, (counts.get(r.creator) || 0) + 1);
      const picked = AA_FRONTIER_COMPANIES.filter(c => counts.has(c)).slice(0, maxCount);
      const rest = [...counts.entries()]
        .filter(([c]) => !picked.includes(c))
        .sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]))
        .map(x => x[0]);
      for (const c of rest) {{
        if (picked.length >= maxCount) break;
        picked.push(c);
      }}
      return picked;
    }}

    function creatorColorMap(topCreators, tokens) {{
      const base = tokens.isLight ? CREATOR_PALETTE_LIGHT : CREATOR_PALETTE_DARK;
      const map = new Map();
      let fbIdx = 0;
      for (const c of topCreators) {{
        if (base[c]) {{
          map.set(c, base[c]);
        }} else {{
          map.set(c, FALLBACK_CREATOR_COLORS[fbIdx % FALLBACK_CREATOR_COLORS.length]);
          fbIdx += 1;
        }}
      }}
      map.set("Other", base.Other);
      return map;
    }}

    function normCoord(val, min, max, isLog) {{
      if (isLog) {{
        if (val <= 0 || min <= 0 || max <= 0) return 0;
        const lMin = Math.log10(min);
        const lMax = Math.log10(max);
        return lMax === lMin ? 0.5 : (Math.log10(val) - lMin) / (lMax - lMin);
      }}
      return max === min ? 0.5 : (val - min) / (max - min);
    }}

    function edgeTextPos(nx, idx) {{
      if (nx > 0.78) return "top left";
      if (nx < 0.12) return "top right";
      return idx % 2 === 0 ? "top center" : "bottom center";
    }}

    function offsetCoord(val, dNorm, min, max, isLog) {{
      if (isLog) {{
        const lSpan = (min > 0 && max > 0 && max !== min) ? (Math.log10(max) - Math.log10(min)) : 1;
        return val * (10 ** (dNorm * lSpan));
      }}
      const span = max !== min ? (max - min) : 1;
      return val + dNorm * span;
    }}

    const LABEL_DIRS = [
      {{ pos: "top center", dx: 0, dy: 0.032, ax: 0, ay: 1 }},
      {{ pos: "bottom center", dx: 0, dy: -0.032, ax: 0, ay: -1 }},
      {{ pos: "top right", dx: 0.015, dy: 0.026, ax: 1, ay: 1 }},
      {{ pos: "top left", dx: -0.015, dy: 0.026, ax: -1, ay: 1 }},
      {{ pos: "bottom right", dx: 0.015, dy: -0.026, ax: 1, ay: -1 }},
      {{ pos: "bottom left", dx: -0.015, dy: -0.026, ax: -1, ay: -1 }},
      {{ pos: "middle right", dx: 0.022, dy: 0, ax: 1, ay: 0 }},
      {{ pos: "middle left", dx: -0.022, dy: 0, ax: -1, ay: 0 }},
    ];

    function placeLabels(candidates, xKey, yKey, scale, bounds, allPoints, frontierIds = null) {{
      const isLog = scale === "log";
      const getX = bounds.plotX || (r => r[xKey]);
      const pts = [];
      for (const p of (allPoints || candidates)) {{
        const px = getX(p);
        const py = p[yKey];
        if (px === null || px === undefined || py === null || py === undefined) continue;
        if (isLog && px <= 0) continue;
        pts.push({{
          nx: normCoord(px, bounds.xMin, bounds.xMax, isLog),
          ny: normCoord(py, bounds.yMin, bounds.yMax, false),
        }});
      }}
      const placed = [];
      const placedBoxes = [];
      for (const r of candidates) {{
        const xv = getX(r);
        const yv = r[yKey];
        if (xv === null || xv === undefined || yv === null || yv === undefined) continue;
        if (isLog && xv <= 0) continue;
        const nx = normCoord(xv, bounds.xMin, bounds.xMax, isLog);
        const ny = normCoord(yv, bounds.yMin, bounds.yMax, false);
        const label = shortLabel(r.name);
        const w = Math.min(0.28, 0.045 + label.length * 0.0075);
        const h = 0.044;

        let order;
        if (nx > 0.78) {{
          order = [3, 5, 7, 0, 1, 2, 4, 6];
        }} else if (nx < 0.12) {{
          order = [2, 4, 6, 0, 1, 3, 5, 7];
        }} else if (frontierIds && frontierIds.has(r.id)) {{
          order = [3, 0, 7, 2, 1, 5, 4, 6];
        }} else if (placed.length % 2 === 0) {{
          order = [0, 1, 2, 3, 4, 5, 6, 7];
        }} else {{
          order = [1, 0, 4, 5, 2, 3, 6, 7];
        }}

        let chosen = null;
        for (const dirIdx of order) {{
          const d = LABEL_DIRS[dirIdx];
          const x0 = d.ax === 1 ? nx + d.dx : d.ax === -1 ? nx + d.dx - w : nx + d.dx - w / 2;
          const x1 = x0 + w;
          const y0 = d.ay === 1 ? ny + d.dy : d.ay === -1 ? ny + d.dy - h : ny + d.dy - h / 2;
          const y1 = y0 + h;
          if (x0 < -0.08 || x1 > 1.08 || y0 < -0.10 || y1 > 1.12) continue;
          const hitsBox = placedBoxes.some(b => !(x1 < b.x0 - 0.008 || x0 > b.x1 + 0.008 || y1 < b.y0 - 0.006 || y0 > b.y1 + 0.006));
          if (hitsBox) continue;
          const hitsDot = pts.some(pt => pt.nx >= x0 - 0.016 && pt.nx <= x1 + 0.016 && pt.ny >= y0 - 0.024 && pt.ny <= y1 + 0.024);
          if (hitsDot) continue;
          chosen = {{ d, box: {{ x0, x1, y0, y1 }} }};
          break;
        }}
        if (!chosen) continue;

        placedBoxes.push(chosen.box);
        placed.push({{
          row: r,
          x: offsetCoord(xv, chosen.d.dx, bounds.xMin, bounds.xMax, isLog),
          y: offsetCoord(yv, chosen.d.dy, bounds.yMin, bounds.yMax, false),
          nx,
          ny,
          label,
          textposition: chosen.d.pos,
        }});
      }}
      return placed;
    }}

    function segIntersectsSeg(ax, ay, bx, by, cx, cy, dx, dy) {{
      const ccw = (p1x, p1y, p2x, p2y, p3x, p3y) => (p3y - p1y) * (p2x - p1x) > (p2y - p1y) * (p3x - p1x);
      return (ccw(ax, ay, cx, cy, dx, dy) !== ccw(bx, by, cx, cy, dx, dy)) &&
             (ccw(ax, ay, bx, by, cx, cy) !== ccw(ax, ay, bx, by, dx, dy));
    }}

    function segIntersectsBox(ax, ay, bx, by, box, pad = 2) {{
      const x0 = box.x0 - pad, x1 = box.x1 + pad, y0 = box.y0 - pad, y1 = box.y1 + pad;
      if (Math.max(ax, bx) < x0 || Math.min(ax, bx) > x1 || Math.max(ay, by) < y0 || Math.min(ay, by) > y1) return false;
      if ((ax >= x0 && ax <= x1 && ay >= y0 && ay <= y1) || (bx >= x0 && bx <= x1 && by >= y0 && by <= y1)) return true;
      return segIntersectsSeg(ax, ay, bx, by, x0, y0, x1, y0) ||
             segIntersectsSeg(ax, ay, bx, by, x1, y0, x1, y1) ||
             segIntersectsSeg(ax, ay, bx, by, x1, y1, x0, y1) ||
             segIntersectsSeg(ax, ay, bx, by, x0, y1, x0, y0);
    }}

    function buildFamilyLabelCandidates(candidateRows, frontierIdSet, search, matches, plotX) {{
      const groups = new Map();
      for (const r of (candidateRows || [])) {{
        const pv = r._pv || parseEffortVariant(r.name);
        const fKey = r._familyKey || JSON.stringify([r.creator, pv.family]);
        if (!groups.has(fKey)) {{
          groups.set(fKey, {{
            familyKey: fKey,
            creator: r.creator,
            familyLabel: shortLabel(pv.family || r.name),
            rows: [],
          }});
        }}
        groups.get(fKey).rows.push(r);
      }}
      const items = [];
      for (const g of groups.values()) {{
        const descII = [...g.rows].sort((a, b) =>
          (b.intelligence_index - a.intelligence_index) ||
          (((b._pv && b._pv.rank) ?? -1) - ((a._pv && a._pv.rank) ?? -1)) ||
          ((plotX(b) ?? 0) - (plotX(a) ?? 0))
        );
        const ascII = [...g.rows].sort((a, b) =>
          (a.intelligence_index - b.intelligence_index) ||
          ((plotX(a) ?? 0) - (plotX(b) ?? 0))
        );
        const frontierRows = descII.filter(r => frontierIdSet && frontierIdSet.has(r.id));
        const anchors = [];
        const seenAnchor = new Set();
        const pushAnchor = r => {{
          if (!r) return;
          const key = r.id || r.name;
          if (!seenAnchor.has(key)) {{
            seenAnchor.add(key);
            anchors.push(r);
          }}
        }};
        pushAnchor(descII[0]);
        pushAnchor(ascII[0]);
        if (frontierRows.length > 0) pushAnchor(frontierRows[0]);
        if (ascII.length >= 3) pushAnchor(ascII[Math.floor(ascII.length / 2)]);
        items.push({{
          familyKey: g.familyKey,
          creator: g.creator,
          label: g.familyLabel,
          anchors,
          maxII: descII[0].intelligence_index,
          touchesFrontier: frontierRows.length > 0,
          matchesSearch: Boolean(search) && g.rows.some(r => matches(r)),
        }});
      }}
      const roundRobinByCreator = list => {{
        const byCreator = new Map();
        for (const it of [...list].sort((a, b) => b.maxII - a.maxII)) {{
          if (!byCreator.has(it.creator)) byCreator.set(it.creator, []);
          byCreator.get(it.creator).push(it);
        }}
        const queues = [...byCreator.values()];
        const out = [];
        let idx = 0;
        let active = true;
        while (active) {{
          active = false;
          for (const q of queues) {{
            if (idx < q.length) {{
              out.push(q[idx]);
              active = true;
            }}
          }}
          idx += 1;
        }}
        return out;
      }};
      const searchList = items.filter(it => it.matchesSearch).sort((a, b) => b.maxII - a.maxII);
      const frontierList = roundRobinByCreator(items.filter(it => !it.matchesSearch && it.touchesFrontier));
      const restList = roundRobinByCreator(items.filter(it => !it.matchesSearch && !it.touchesFrontier));
      return [...searchList, ...frontierList, ...restList];
    }}

    const FAMILY_LABEL_RINGS = [24, 46, 68];
    const FAMILY_LABEL_ANGLES = [
      -Math.PI / 2,
      -3 * Math.PI / 4,
      Math.PI,
      -Math.PI / 4,
      3 * Math.PI / 4,
      Math.PI / 2,
      0,
      Math.PI / 4,
      -5 * Math.PI / 6,
      -Math.PI / 6,
      5 * Math.PI / 6,
      Math.PI / 6,
    ];

    function placeFamilyLabels(familyGroups, xKey, yKey, scale, bounds, allPoints, opts = {{}}) {{
      const isLog = scale === "log";
      const yLog = Boolean(opts.yLog);
      const getX = bounds.plotX || (r => r[xKey]);
      const plotW = opts.plotW || 1120;
      const plotH = opts.plotH || 400;
      const maxLabels = opts.maxLabels || 30;
      const toNormX = v => {{
        if (bounds.xRange && bounds.xRange[1] !== bounds.xRange[0]) {{
          const xv = isLog ? Math.log10(v) : v;
          return (xv - bounds.xRange[0]) / (bounds.xRange[1] - bounds.xRange[0]);
        }}
        return normCoord(v, bounds.xMin, bounds.xMax, isLog);
      }};
      const toNormY = v => {{
        if (bounds.yRange && bounds.yRange[1] !== bounds.yRange[0]) {{
          const yv = yLog ? Math.log10(v) : v;
          return (yv - bounds.yRange[0]) / (bounds.yRange[1] - bounds.yRange[0]);
        }}
        return normCoord(v, bounds.yMin, bounds.yMax, yLog);
      }};
      const pts = [];
      for (const p of (allPoints || [])) {{
        const pxVal = getX(p);
        const pyVal = p[yKey];
        if (pxVal === null || pxVal === undefined || pyVal === null || pyVal === undefined) continue;
        if (isLog && pxVal <= 0) continue;
        if (yLog && pyVal <= 0) continue;
        pts.push({{
          px: toNormX(pxVal) * plotW,
          py: (1 - toNormY(pyVal)) * plotH,
        }});
      }}
      const placed = [];
      const placedBoxes = [];
      const placedSegs = [];
      for (const grp of (familyGroups || [])) {{
        if (placed.length >= maxLabels) break;
        const label = grp.label;
        const w = Math.min(210, 22 + label.length * 6.8);
        const h = 24;
        let best = null;
        for (let anchorIdx = 0; anchorIdx < grp.anchors.length; anchorIdx++) {{
          const r = grp.anchors[anchorIdx];
          const xv = getX(r);
          const yv = r[yKey];
          if (xv === null || xv === undefined || yv === null || yv === undefined) continue;
          if (isLog && xv <= 0) continue;
          if (yLog && yv <= 0) continue;
          const nx = toNormX(xv);
          const ny = toNormY(yv);
          const dotPx = nx * plotW;
          const dotPy = (1 - ny) * plotH;
          const angles = nx > 0.78
            ? [Math.PI, -3 * Math.PI / 4, 3 * Math.PI / 4, -5 * Math.PI / 6, 5 * Math.PI / 6, -Math.PI / 2, Math.PI / 2, -Math.PI / 4, Math.PI / 4, -Math.PI / 6, Math.PI / 6, 0]
            : nx < 0.14
              ? [0, -Math.PI / 4, Math.PI / 4, -Math.PI / 6, Math.PI / 6, -Math.PI / 2, Math.PI / 2, -3 * Math.PI / 4, 3 * Math.PI / 4, -5 * Math.PI / 6, 5 * Math.PI / 6, Math.PI]
              : FAMILY_LABEL_ANGLES;
          for (let ringIdx = 0; ringIdx < FAMILY_LABEL_RINGS.length; ringIdx++) {{
            const rad = FAMILY_LABEL_RINGS[ringIdx];
            for (const ang of angles) {{
              const ax = Math.cos(ang) * rad;
              const ay = Math.sin(ang) * rad;
              const xanchor = ax > 6 ? "left" : (ax < -6 ? "right" : "center");
              const yanchor = ay > 6 ? "top" : (ay < -6 ? "bottom" : "middle");
              const tipX = dotPx + ax;
              const tipY = dotPy + ay;
              const x0 = xanchor === "left" ? tipX : (xanchor === "right" ? tipX - w : tipX - w / 2);
              const y0 = yanchor === "top" ? tipY : (yanchor === "bottom" ? tipY - h : tipY - h / 2);
              const x1 = x0 + w;
              const y1 = y0 + h;
              if (x0 < -6 || x1 > plotW + 6 || y0 < -4 || y1 > plotH + 4) continue;
              const box = {{ x0, x1, y0, y1 }};
              const hitsBox = placedBoxes.some(b => !(x1 < b.x0 - 6 || x0 > b.x1 + 6 || y1 < b.y0 - 6 || y0 > b.y1 + 6));
              if (hitsBox) continue;
              const hitsSegBox = placedBoxes.some(b => segIntersectsBox(dotPx, dotPy, tipX, tipY, b, 2)) ||
                                 placedSegs.some(s => segIntersectsBox(s.x0, s.y0, s.x1, s.y1, box, 2));
              if (hitsSegBox) continue;
              const crossesSeg = placedSegs.some(s => segIntersectsSeg(dotPx, dotPy, tipX, tipY, s.x0, s.y0, s.x1, s.y1));
              if (crossesSeg) continue;
              let dotHits = 0;
              for (const pt of pts) {{
                if (Math.abs(pt.px - dotPx) < 1 && Math.abs(pt.py - dotPy) < 1) continue;
                if (pt.px >= x0 - 6 && pt.px <= x1 + 6 && pt.py >= y0 - 6 && pt.py <= y1 + 6) dotHits += 1;
              }}
              const score = ringIdx * 18 + anchorIdx * 12 + dotHits * 45 + (ringIdx === 0 && dotHits > 0 ? 120 : 0);
              if (!best || score < best.score) {{
                best = {{
                  score,
                  row: r,
                  familyKey: grp.familyKey,
                  creator: grp.creator,
                  label,
                  anchorX: xv,
                  anchorY: yv,
                  ax,
                  ay,
                  xanchor,
                  yanchor,
                  touchesFrontier: grp.touchesFrontier,
                  box,
                  seg: {{ x0: dotPx, y0: dotPy, x1: tipX, y1: tipY }},
                }};
              }}
            }}
          }}
        }}
        if (!best) continue;
        placedBoxes.push(best.box);
        placedSegs.push(best.seg);
        placed.push(best);
      }}
      return placed;
    }}

    function titleObj(text) {{
      return {{ text, x: 0, y: 0.96, xanchor: "left", yanchor: "top" }};
    }}

    function paretoFrontier(points, xKey, yKey) {{
      const valid = points
        .filter(p => p[xKey] !== null && p[xKey] !== undefined && p[yKey] !== null && p[yKey] !== undefined && p[xKey] >= 0)
        .sort((a, b) => (a[xKey] - b[xKey]) || (b[yKey] - a[yKey]));
      const out = [];
      let bestY = -Infinity;
      for (const p of valid) {{
        if (p[yKey] > bestY) {{ out.push(p); bestY = p[yKey]; }}
      }}
      return out;
    }}

    function paretoFrontierMinMin(points, xKey, yKey) {{
      const valid = points
        .filter(p => p[xKey] !== null && p[xKey] !== undefined && p[yKey] !== null && p[yKey] !== undefined && p[xKey] >= 0 && p[yKey] >= 0)
        .sort((a, b) => (a[xKey] - b[xKey]) || (a[yKey] - b[yKey]));
      const out = [];
      let bestY = Infinity;
      for (const p of valid) {{
        if (p[yKey] < bestY) {{ out.push(p); bestY = p[yKey]; }}
      }}
      return out;
    }}

    function paretoFrontier3D(points, xKey, yKey, zKey) {{
      const valid = points.filter(p =>
        p[xKey] !== null && p[xKey] !== undefined && p[xKey] >= 0 &&
        p[yKey] !== null && p[yKey] !== undefined && p[yKey] >= 0 &&
        p[zKey] !== null && p[zKey] !== undefined
      );
      return valid.filter(a => !valid.some(b =>
        b !== a &&
        b[xKey] <= a[xKey] &&
        b[yKey] <= a[yKey] &&
        b[zKey] >= a[zKey] &&
        (b[xKey] < a[xKey] || b[yKey] < a[yKey] || b[zKey] > a[zKey])
      ));
    }}

    function escHtml(s) {{
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }}

    function uniqueLabelMap(rows) {{
      const displayNames = rows.map(r => shortLabel(r.name));
      const nameCounts = new Map();
      for (const d of displayNames) nameCounts.set(d, (nameCounts.get(d) || 0) + 1);
      const baseLabels = rows.map((r, i) => (nameCounts.get(displayNames[i]) > 1 ? `${{displayNames[i]}} (${{r.creator}})` : displayNames[i]));
      const baseCounts = new Map();
      for (const lbl of baseLabels) baseCounts.set(lbl, (baseCounts.get(lbl) || 0) + 1);
      const out = new Map();
      rows.forEach((r, i) => {{
        const lbl = baseCounts.get(baseLabels[i]) > 1 ? `${{baseLabels[i]}} [${{r.id}}]` : baseLabels[i];
        out.set(r, lbl);
      }});
      return out;
    }}

    function fmt(v, unit = "") {{
      return v === null || v === undefined ? "n/a" : `${{Number(v).toFixed(Math.abs(v) < 1 ? 4 : 2)}}${{unit}}`;
    }}

    function fmtClean(v, unit = "") {{
      if (v === null || v === undefined) return "n/a";
      const n = Number(v);
      if (!Number.isFinite(n)) return "n/a";
      if (Number.isInteger(n)) return `${{n}}${{unit}}`;
      return `${{n.toFixed(Math.abs(n) < 1 ? 4 : 2)}}${{unit}}`;
    }}

    function hoverText(r) {{
      const genPart = (r.est_task_gen_s !== null && r.est_task_gen_s !== undefined) ? `<br>Est. Gen*: ${{formatDuration(r.est_task_gen_s)}}` : "";
      return `<b>${{escHtml(r.name)}}</b> (${{escHtml(r.creator)}})<br>Released: ${{escHtml(r.release_date || "n/a")}}<br>Intelligence: ${{fmt(r.intelligence_index)}}<br>Cost/Task: $${{fmt(r.cost_per_task)}}<br>Blended 3:1: $${{fmt(r.blended_price_3_to_1)}}/1M<br>Speed: ${{fmt(r.output_tps, " tok/s")}}<br>E2E: ${{formatDuration(r.e2e_s)}}<br>TTFAT: ${{fmt(r.ttfat_s, "s")}} (TTFT ${{fmt(r.ttft_s, "s")}})<br>Out-Equiv Tok: ${{formatTokensK(r.out_equiv_tokens_k)}}${{genPart}}`;
    }}

    function preprocessRows(rows) {{
      for (const r of (rows || [])) {{
        const pv = parseEffortVariant(r.name);
        r._pv = pv;
        r._familyKey = JSON.stringify([r.creator, pv.family]);
        r._nameLc = String(r.name || "").toLowerCase();
        r._creatorLc = String(r.creator || "").toLowerCase();
        r._shortLabel = shortLabel(r.name);
        r.e2e_s = r.e2e_s ?? null;
        if (r.out_equiv_tokens_k === undefined) {{
          r.out_equiv_tokens_k = (r.cost_per_task !== null && r.cost_per_task !== undefined && r.cost_per_task > 0 && r.price_1m_output !== null && r.price_1m_output !== undefined && r.price_1m_output > 0)
            ? Number(((r.cost_per_task / r.price_1m_output) * 1000).toFixed(2))
            : null;
        }}
        if (r.est_task_gen_s === undefined) {{
          r.est_task_gen_s = (r.out_equiv_tokens_k !== null && r.output_tps !== null && r.output_tps !== undefined && r.output_tps > 0)
            ? Number(((r.out_equiv_tokens_k * 1000) / r.output_tps).toFixed(2))
            : null;
        }}
        r.est_500_tok_s = (r.ttfat_s !== null && r.ttfat_s !== undefined && r.output_tps !== null && r.output_tps > 0)
          ? (r.ttfat_s + 500 / r.output_tps)
          : null;
        r._hoverText = hoverText(r);
      }}
      return rows;
    }}

    const TOP_FRONTIER_LABS = new Set(["OpenAI", "Anthropic", "Google", "DeepSeek", "Alibaba", "SpaceXAI", "Meta", "Z AI", "Mistral", "Kimi"]);
    const BIG3_LABS = new Set(["OpenAI", "Anthropic", "Google"]);
    const PRESET_LABELS = {{
      top_labs: "Top Frontier Labs",
      big3: "Big 3 US Labs",
      challengers: "Challenger Labs",
      reasoning_only: "Reasoning Frontier",
      paid_frontier: "Paid Frontier",
    }};

    function isCreatorAllowedByPreset(creator, preset) {{
      if (preset === "big3") return BIG3_LABS.has(creator);
      if (preset === "top_labs") return TOP_FRONTIER_LABS.has(creator);
      if (preset === "challengers") return !BIG3_LABS.has(creator);
      return true;
    }}
    const CUSTOM_PRESETS_KEY = "aa_free_tier_custom_presets_v1";
    const THEME_STORAGE_KEY = "aa_free_tier_theme_v1";

    function loadSavedTheme() {{
      try {{
        if (typeof localStorage === "undefined" || !localStorage) return null;
        const t = localStorage.getItem(THEME_STORAGE_KEY);
        return (t === "dark" || t === "light") ? t : null;
      }} catch (_e) {{
        return null;
      }}
    }}

    function saveTheme(theme) {{
      try {{
        if (typeof localStorage === "undefined" || !localStorage) return;
        localStorage.setItem(THEME_STORAGE_KEY, theme);
      }} catch (_e) {{}}
    }}

    function serializeFilterState(st = {{}}) {{
      const pairs = [];
      const add = (k, v) => pairs.push(`${{encodeURIComponent(k)}}=${{encodeURIComponent(String(v))}}`);
      if (st.creator && st.creator !== "__ALL__") add("creator", st.creator);
      if (st.minDate) add("minDate", st.minDate);
      if (Number(st.minII) > 0) add("minII", Number(st.minII));
      if (st.search && String(st.search).trim()) add("search", String(st.search).trim());
      if (st.scale && st.scale !== "log") add("scale", st.scale);
      if (st.zero === false) add("zero", "0");
      if (st.wait && st.wait !== "e2e_s") add("wait", st.wait);
      if (st.color && st.color !== "speed") add("color", st.color);
      if (st.labels && st.labels !== "auto") add("labels", st.labels);
      if (st.lines === true) add("lines", "1");
      if (st.pareto === true) add("pareto", "1");
      if (st.preset && st.preset !== "__NONE__") add("preset", st.preset);
      if (st.theme === "light") add("theme", "light");
      if (st.exclude && String(st.exclude).trim()) add("exclude", String(st.exclude).trim());
      if (Array.isArray(st.exclProv) && st.exclProv.length > 0) add("exclProv", st.exclProv.join(","));
      return pairs.length ? `#${{pairs.join("&")}}` : "";
    }}

    function parseFilterStateHash(hashStr) {{
      const raw = String(hashStr || "").replace(/^#/, "").trim();
      const out = {{}};
      if (!raw) return out;
      for (const part of raw.split("&")) {{
        if (!part) continue;
        const eq = part.indexOf("=");
        const k = decodeURIComponent((eq >= 0 ? part.slice(0, eq) : part).replace(/\\+/g, " "));
        const v = eq >= 0 ? decodeURIComponent(part.slice(eq + 1).replace(/\\+/g, " ")) : "";
        if (k === "zero" || k === "lines" || k === "pareto") {{
          out[k] = v === "1" || v === "true";
        }} else if (k === "exclProv") {{
          out[k] = v ? v.split(",").filter(Boolean) : [];
        }} else {{
          out[k] = v;
        }}
      }}
      return out;
    }}

    function removeExcludeTerm(rawVal, termToRemove) {{
      const target = String(termToRemove || "").toLowerCase();
      let removed = false;
      const kept = [];
      for (const t of parseExcludeTerms(rawVal)) {{
        if (!removed && t === target) {{
          removed = true;
          continue;
        }}
        kept.push(t.includes(",") ? `"${{t}}"` : t);
      }}
      return kept.join(", ");
    }}

    function loadCustomPresets() {{
      try {{
        if (typeof localStorage === "undefined" || !localStorage) return {{}};
        const raw = localStorage.getItem(CUSTOM_PRESETS_KEY);
        if (!raw) return {{}};
        const parsed = JSON.parse(raw);
        return (parsed && typeof parsed === "object" && !Array.isArray(parsed)) ? parsed : {{}};
      }} catch (_e) {{
        return {{}};
      }}
    }}

    function saveCustomPresets(presets) {{
      try {{
        if (typeof localStorage === "undefined" || !localStorage) return false;
        localStorage.setItem(CUSTOM_PRESETS_KEY, JSON.stringify(presets || {{}}));
        return true;
      }} catch (_e) {{
        return false;
      }}
    }}

    function parseExcludeTerms(val) {{
      if (Array.isArray(val)) {{
        return val.map(s => String(s || "").trim().toLowerCase()).filter(Boolean);
      }}
      const s = String(val || "");
      const terms = [];
      let cur = "";
      let inQuotes = false;
      for (let i = 0; i < s.length; i++) {{
        const ch = s[i];
        if (ch === '"') {{
          inQuotes = !inQuotes;
        }} else if (ch === "," && !inQuotes) {{
          const t = cur.trim().toLowerCase();
          if (t) terms.push(t);
          cur = "";
        }} else {{
          cur += ch;
        }}
      }}
      const last = cur.trim().toLowerCase();
      if (last) terms.push(last);
      return terms;
    }}

    function applyFiltersAndExclusions(rows, state = {{}}) {{
      const creator = state.creator || "__ALL__";
      const minDate = state.minDate || "";
      const minII = Number(state.minII) || 0;
      const preset = state.preset || "__NONE__";
      const excludedSet = new Set(state.excludedProviders || []);
      const terms = parseExcludeTerms(state.excludeTerms ?? state.excludeModels ?? "");
      let customDef = null;
      if (preset.startsWith("custom:") && state.customPresets) {{
        customDef = state.customPresets[preset.slice(7)] || null;
      }}
      const customExcluded = customDef ? new Set(customDef.excludedProviders || []) : null;
      const customTerms = customDef ? parseExcludeTerms(customDef.excludeTerms ?? customDef.excludeModels ?? "") : [];

      return rows.filter(r => {{
        if (creator !== "__ALL__" && r.creator !== creator) return false;
        if (minDate && (!r.release_date || r.release_date < minDate)) return false;
        if (minII > 0 && (r.intelligence_index === null || r.intelligence_index < minII)) return false;
        if (excludedSet.has(r.creator)) return false;
        if (customExcluded && customExcluded.has(r.creator)) return false;

        if (preset === "top_labs" && !TOP_FRONTIER_LABS.has(r.creator)) return false;
        if (preset === "big3" && !BIG3_LABS.has(r.creator)) return false;
        if (preset === "challengers" && BIG3_LABS.has(r.creator)) return false;
        if (preset === "reasoning_only") {{
          const pv = r._pv || parseEffortVariant(r.name);
          if (!pv.isReasoning || pv.rank <= 1) return false;
        }}
        if (preset === "paid_frontier") {{
          const pv = r._pv || parseEffortVariant(r.name);
          if (r.cost_per_task === 0 || r.blended_price_3_to_1 === 0 || !pv.isReasoning) return false;
        }}

        const allTerms = customTerms.length ? [...terms, ...customTerms] : terms;
        if (allTerms.length > 0) {{
          const nameLc = r._nameLc ?? String(r.name || "").toLowerCase();
          const creatorLc = r._creatorLc ?? String(r.creator || "").toLowerCase();
          if (allTerms.some(t => nameLc.includes(t) || creatorLc.includes(t))) return false;
        }}
        return true;
      }});
    }}

    function computeFamilyHoverUpdate(hoverState, hoveredDatum) {{
      const scatterTraces = (hoverState && hoverState.scatterTraces) || [];
      const traceIndices = scatterTraces.map(st => st.traceIdx);
      if (!hoveredDatum || !hoveredDatum.familyKey) {{
        return {{
          traceIndices,
          opacities: scatterTraces.map(st => st.baseOpacity),
          lineX: [],
          lineY: [],
          lineTags: [],
          lineVisible: false,
        }};
      }}
      const targetKey = hoveredDatum.familyKey;
      const opacities = [];
      const reasoningPts = [];
      for (const st of scatterTraces) {{
        opacities.push(st.points.map(pt => (pt.familyKey === targetKey ? 1.0 : 0.12)));
        for (const pt of st.points) {{
          if (pt.familyKey === targetKey && pt.isReasoning === true) {{
            reasoningPts.push(pt);
          }}
        }}
      }}
      reasoningPts.sort((a, b) => (a.rank - b.rank) || ((a.x ?? 0) - (b.x ?? 0)));
      const lineX = reasoningPts.map(p => p.x);
      const lineY = reasoningPts.map(p => p.y);
      const lineTags = reasoningPts.map(p => p.tag || "");
      return {{
        traceIndices,
        opacities,
        lineX,
        lineY,
        lineTags,
        lineVisible: lineX.length >= 2,
      }};
    }}

    function applyFamilyHoverVisual(gd, hoverState, datum) {{
      const scatterLayer = gd && typeof gd.querySelector === "function" ? gd.querySelector(".scatterlayer") : null;
      if (!scatterLayer || !hoverState) return false;
      const traceMap = new Map((hoverState.scatterTraces || []).map(st => [st.traceIdx, st]));
      const targetKey = datum && datum.familyKey ? datum.familyKey : null;
      const traceEls = scatterLayer.querySelectorAll ? scatterLayer.querySelectorAll("g.trace") : [];
      for (const g of traceEls) {{
        const d0 = g.__data__ && g.__data__[0];
        const traceObj = d0 && d0.trace;
        const tIdx = traceObj && typeof traceObj.index === "number" ? traceObj.index : -1;
        const st = traceMap.get(tIdx);
        if (!st) {{
          if (traceObj && traceObj.mode === "lines" && traceObj.name !== "Pareto Frontier") {{
            const lineEls = g.querySelectorAll ? g.querySelectorAll("path.js-line") : [];
            for (const lineEl of lineEls) {{
              if (lineEl.style) lineEl.style.opacity = targetKey ? "0.08" : "";
            }}
          }}
          continue;
        }}
        const pts = g.querySelectorAll ? g.querySelectorAll("path.point") : [];
        for (const ptEl of pts) {{
          if (!ptEl.style) continue;
          if (!targetKey) {{
            ptEl.style.opacity = "";
          }} else {{
            const pIdx = ptEl.__data__ && typeof ptEl.__data__.i === "number" ? ptEl.__data__.i : -1;
            const pt = st.points[pIdx];
            ptEl.style.opacity = (pt && pt.familyKey === targetKey) ? "1" : "0.12";
          }}
        }}
      }}
      if (typeof gd.querySelectorAll === "function") {{
        const labelFamilies = hoverState.labelFamilies || [];
        let annEls = gd.querySelectorAll(".infolayer g.annotation, .infolayer .annotation");
        if (!annEls || annEls.length === 0) {{
          annEls = gd.querySelectorAll(".infolayer .annotation-text-g, .infolayer .annotation-arrow-g");
        }}
        for (const annEl of annEls) {{
          if (!annEl || !annEl.style) continue;
          let idxAttr = annEl.getAttribute ? annEl.getAttribute("data-index") : null;
          if ((idxAttr === null || idxAttr === undefined || idxAttr === "") && annEl.parentNode && annEl.parentNode.getAttribute) {{
            idxAttr = annEl.parentNode.getAttribute("data-index");
          }}
          const famAttr = annEl.getAttribute ? annEl.getAttribute("data-family") : null;
          const fam = famAttr || (idxAttr !== null && idxAttr !== undefined && idxAttr !== "" ? labelFamilies[Number(idxAttr)] : undefined);
          if (fam === undefined) continue;
          annEl.style.opacity = !targetKey ? "" : (fam === targetKey ? "1" : "0.14");
        }}
      }}
      let overlay = scatterLayer.querySelector ? scatterLayer.querySelector(".aa-hover-family-layer") : null;
      const svgNs = "http://www.w3.org/2000/svg";
      if (!overlay && typeof document !== "undefined" && typeof document.createElementNS === "function") {{
        overlay = document.createElementNS(svgNs, "g");
        if (overlay.setAttribute) {{
          overlay.setAttribute("class", "aa-hover-family-layer");
          overlay.setAttribute("pointer-events", "none");
        }}
        if (scatterLayer.appendChild) scatterLayer.appendChild(overlay);
      }}
      if (overlay) {{
        if (typeof overlay.replaceChildren === "function") {{
          overlay.replaceChildren();
        }} else if (overlay.firstChild && typeof overlay.removeChild === "function") {{
          while (overlay.firstChild) overlay.removeChild(overlay.firstChild);
        }}
        if (targetKey && gd._fullLayout && gd._fullLayout.xaxis && gd._fullLayout.yaxis && typeof document !== "undefined" && typeof document.createElementNS === "function") {{
          const upd = computeFamilyHoverUpdate(hoverState, datum);
          if (upd.lineVisible) {{
            const xa = gd._fullLayout.xaxis;
            const ya = gd._fullLayout.yaxis;
            const toPx = (ax, v) => {{
              if (typeof ax.d2p === "function") return ax.d2p(v);
              if (typeof ax.c2p === "function") return ax.c2p(ax.type === "log" ? Math.log10(v) : v);
              return NaN;
            }};
            const coords = [];
            for (let i = 0; i < upd.lineX.length; i++) {{
              const px = toPx(xa, upd.lineX[i]);
              const py = toPx(ya, upd.lineY[i]);
              if (Number.isFinite(px) && Number.isFinite(py)) {{
                coords.push([px, py, (upd.lineTags && upd.lineTags[i]) || ""]);
              }}
            }}
            if (coords.length >= 2) {{
              const strokeColor = hoverState.hoverLineColor || "#f8fafc";
              const haloColor = hoverState.haloColor || "#0f172a";
              if (overlay.setAttribute) {{
                overlay.setAttribute("style", `filter: drop-shadow(0 0 2px ${{haloColor}}) drop-shadow(0 0 2px ${{haloColor}});`);
              }}
              const path = document.createElementNS(svgNs, "path");
              path.setAttribute("d", coords.map(([x, y], idx) => `${{idx === 0 ? "M" : "L"}} ${{x.toFixed(1)}} ${{y.toFixed(1)}}`).join(" "));
              path.setAttribute("fill", "none");
              path.setAttribute("stroke", strokeColor);
              path.setAttribute("stroke-width", "2.5");
              path.setAttribute("stroke-linecap", "round");
              path.setAttribute("stroke-linejoin", "round");
              overlay.appendChild(path);
              for (const [cx, cy, tag] of coords) {{
                const circle = document.createElementNS(svgNs, "circle");
                circle.setAttribute("cx", cx.toFixed(1));
                circle.setAttribute("cy", cy.toFixed(1));
                circle.setAttribute("r", "6.5");
                circle.setAttribute("fill", "none");
                circle.setAttribute("stroke", strokeColor);
                circle.setAttribute("stroke-width", "2");
                overlay.appendChild(circle);
                if (tag) {{
                  const txt = document.createElementNS(svgNs, "text");
                  txt.setAttribute("x", (cx + 8).toFixed(1));
                  txt.setAttribute("y", (cy < 18 ? cy + 14 : cy - 8).toFixed(1));
                  txt.setAttribute("fill", strokeColor);
                  txt.setAttribute("stroke", haloColor);
                  txt.setAttribute("stroke-width", "2.5");
                  txt.setAttribute("paint-order", "stroke");
                  txt.setAttribute("font-size", "10.5");
                  txt.setAttribute("font-weight", "700");
                  txt.textContent = tag;
                  overlay.appendChild(txt);
                }}
              }}
            }}
          }}
        }}
      }}
      return true;
    }}

    function attachFamilyHover(divId, hoverState, onModelClick) {{
      const gd = document.getElementById(divId);
      if (!gd || typeof gd.on !== "function") return;
      gd.__aaHoverState = hoverState;
      gd.__aaOnModelClick = onModelClick;
      gd.__aaActiveFamilyKey = null;
      if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {{
        clearTimeout(gd.__aaUnhoverTimer);
        gd.__aaUnhoverTimer = null;
      }}
      if (gd.__aaRafId && typeof cancelAnimationFrame === "function") {{
        cancelAnimationFrame(gd.__aaRafId);
        gd.__aaRafId = null;
      }}
      if (typeof gd.removeAllListeners === "function") {{
        gd.removeAllListeners("plotly_hover");
        gd.removeAllListeners("plotly_unhover");
        gd.removeAllListeners("plotly_click");
        gd.removeAllListeners("plotly_relayout");
      }}
      if (gd.__aaMouseLeave && typeof gd.removeEventListener === "function") {{
        gd.removeEventListener("mouseleave", gd.__aaMouseLeave);
      }}
      const scheduleVisualHover = datum => {{
        if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {{
          clearTimeout(gd.__aaUnhoverTimer);
          gd.__aaUnhoverTimer = null;
        }}
        const nextKey = datum && datum.familyKey ? datum.familyKey : null;
        if (nextKey === gd.__aaActiveFamilyKey) return;
        const applyVisual = () => {{
          gd.__aaRafId = null;
          gd.__aaActiveFamilyKey = nextKey;
          applyFamilyHoverVisual(gd, gd.__aaHoverState, datum);
        }};
        if (typeof requestAnimationFrame === "function") {{
          if (gd.__aaRafId && typeof cancelAnimationFrame === "function") cancelAnimationFrame(gd.__aaRafId);
          gd.__aaRafId = requestAnimationFrame(applyVisual);
        }} else {{
          applyVisual();
        }}
      }};
      const restorePinnedOrClearImmediate = () => {{
        if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {{
          clearTimeout(gd.__aaUnhoverTimer);
          gd.__aaUnhoverTimer = null;
        }}
        if (gd.__aaRafId && typeof cancelAnimationFrame === "function") {{
          cancelAnimationFrame(gd.__aaRafId);
          gd.__aaRafId = null;
        }}
        const pinned = pinnedByChart.get(divId) || null;
        gd.__aaActiveFamilyKey = pinned && pinned.familyKey ? pinned.familyKey : null;
        applyFamilyHoverVisual(gd, gd.__aaHoverState, pinned);
      }};
      gd.on("plotly_hover", ev => {{
        const pt = ev && ev.points && ev.points[0];
        const datum = pt && pt.customdata;
        if (datum) setInspector(divId, datum);
        if (!datum || !datum.familyKey || !gd.__aaHoverState) return;
        scheduleVisualHover(datum);
      }});
      gd.on("plotly_unhover", () => {{
        setInspector(divId, null);
        if (!gd.__aaHoverState) return;
        const fallback = pinnedByChart.get(divId) || null;
        if (typeof window !== "undefined" && typeof setTimeout === "function") {{
          if (gd.__aaUnhoverTimer) clearTimeout(gd.__aaUnhoverTimer);
          gd.__aaUnhoverTimer = setTimeout(() => {{
            gd.__aaUnhoverTimer = null;
            scheduleVisualHover(pinnedByChart.get(divId) || null);
          }}, 50);
        }} else {{
          scheduleVisualHover(fallback);
        }}
      }});
      gd.on("plotly_relayout", restorePinnedOrClearImmediate);
      gd.__aaMouseLeave = () => {{
        restorePinnedOrClearImmediate();
        setInspector(divId, null);
      }};
      if (typeof gd.addEventListener === "function") {{
        gd.addEventListener("mouseleave", gd.__aaMouseLeave);
      }}
      gd.on("plotly_click", ev => {{
        const pt = ev && ev.points && ev.points[0];
        const datum = pt && pt.customdata;
        if (datum && typeof gd.__aaOnModelClick === "function") {{
          gd.__aaOnModelClick(datum, divId);
        }}
      }});
    }}

    function computeSpeedBounds(values) {{
      const sorted = (values || []).filter(v => typeof v === "number" && Number.isFinite(v)).sort((a, b) => a - b);
      if (sorted.length < 10) return null;
      const cmin = sorted[Math.floor(sorted.length * 0.05)];
      const cmax = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))];
      if (!Number.isFinite(cmin) || !Number.isFinite(cmax) || cmax <= cmin) return null;
      return {{ cmin, cmax }};
    }}

    function renderTradeoff(divId, noteId, rows, xKey, xLabel, title, scale, includeZero, isCostChart = true, opts = {{}}) {{
      const search = (opts.search || "").trim().toLowerCase();
      const labelMode = opts.labelMode || "auto";
      const colorMode = opts.colorMode || "speed";
      const paretoOnly = Boolean(opts.paretoOnly);
      const tokens = opts.tokens || themeTokens("dark");
      const customNote = opts.customNote || null;
      const matches = r => !search || (r._nameLc ?? r.name.toLowerCase()).includes(search) || (r._creatorLc ?? r.creator.toLowerCase()).includes(search);

      const withMetrics = rows.filter(r => r[xKey] !== null && r[xKey] !== undefined && r.intelligence_index !== null && r[xKey] >= 0);
      const posRows = withMetrics.filter(r => r[xKey] > 0);
      const zeroRows = isCostChart && includeZero ? withMetrics.filter(r => r[xKey] === 0) : [];
      const candidateRows = isCostChart ? (includeZero ? withMetrics : posRows) : (scale === "log" ? posRows : withMetrics);
      const frontier = paretoFrontier(candidateRows, xKey, "intelligence_index");
      const frontierIdSet = new Set(frontier.map(r => r.id));
      const pointOpacity = list => paretoOnly
        ? list.map(r => (frontierIdSet.has(r.id) && matches(r)) ? 1.0 : 0.10)
        : (search ? list.map(r => matches(r) ? 0.95 : 0.16) : 0.86);
      const logFloor = posRows.length > 0 ? Math.min(...posRows.map(r => r[xKey])) * 0.35 : 0.0001;
      const plotX = r => (scale === "log" && r[xKey] === 0) ? logFloor : r[xKey];
      const mainRows = isCostChart ? posRows : candidateRows;
      const speedRows = mainRows.filter(r => r.output_tps !== null && r.output_tps !== undefined);
      const noSpeedRows = mainRows.filter(r => r.output_tps === null || r.output_tps === undefined);

      const plottedXs = candidateRows.map(plotX).filter(v => v !== null && v !== undefined && (scale !== "log" || v > 0));
      const plottedYs = candidateRows.map(r => r.intelligence_index);
      const xMinPlot = plottedXs.length ? Math.min(...plottedXs) : 0.01;
      const xMaxPlot = plottedXs.length ? Math.max(...plottedXs) : 1;
      const yMinPlot = plottedYs.length ? Math.min(...plottedYs) : 0;
      const yMaxPlot = plottedYs.length ? Math.max(...plottedYs) : 100;
      const bounds = {{ xMin: xMinPlot, xMax: xMaxPlot, yMin: yMinPlot, yMax: yMaxPlot, plotX }};

      if (noteId) {{
        const noteEl = document.getElementById(noteId);
        if (paretoOnly) {{
          const zeroSuffix = (zeroRows.length > 0 && scale === "log") ? `; ${{zeroRows.length}} at $0 log floor` : "";
          const base = `Showing ${{frontier.length}} Pareto models (of ${{candidateRows.length}} scored${{zeroSuffix}}).`;
          noteEl.textContent = customNote ? `${{base}} ${{customNote}}` : base;
        }} else if (customNote) {{
          noteEl.textContent = customNote;
        }} else if (zeroRows.length > 0 && scale === "log") {{
          noteEl.textContent = `${{mainRows.length}} paid + ${{zeroRows.length}} $0 models (plotted at left-edge log floor); ${{frontier.length}} on Pareto frontier.`;
        }} else {{
          noteEl.textContent = `${{mainRows.length + zeroRows.length}} models plotted (${{frontier.length}} on Pareto frontier).`;
        }}
      }}

      const traces = [];
      const scatterTraces = [];
      const makeCustomData = r => {{
        const pv = r._pv || parseEffortVariant(r.name);
        return {{
          id: r.id,
          name: r.name,
          familyKey: r._familyKey || JSON.stringify([r.creator, pv.family]),
          isReasoning: pv.isReasoning,
          rank: pv.rank,
          creator: r.creator,
          release_date: r.release_date,
          intelligence_index: r.intelligence_index,
          cost_per_task: r.cost_per_task,
          blended_price_3_to_1: r.blended_price_3_to_1,
          output_tps: r.output_tps,
          ttfat_s: r.ttfat_s,
          ttft_s: r.ttft_s,
          e2e_s: r.e2e_s,
          out_equiv_tokens_k: r.out_equiv_tokens_k,
          est_task_gen_s: r.est_task_gen_s,
        }};
      }};
      const makePointMeta = r => {{
        const pv = r._pv || parseEffortVariant(r.name);
        return {{
          x: plotX(r),
          y: r.intelligence_index,
          familyKey: r._familyKey || JSON.stringify([r.creator, pv.family]),
          isReasoning: pv.isReasoning,
          rank: pv.rank,
          tag: pv.tag ? (EFFORT_SHORT_TAGS[pv.tag.toLowerCase()] || pv.tag) : null,
        }};
      }};
      const isParetoLabeled = labelMode === "pareto";
      const paretoColor = colorMode === "creator" ? tokens.paretoCreator : tokens.paretoLine;
      traces.push({{
        type: "scatter",
        mode: isParetoLabeled ? "lines+text" : "lines",
        name: "Pareto Frontier",
        legendrank: 100,
        x: frontier.map(plotX),
        y: frontier.map(r => r.intelligence_index),
        text: isParetoLabeled ? frontier.map(r => shortLabel(r.name)) : undefined,
        textposition: isParetoLabeled ? frontier.map((r, i) => edgeTextPos(normCoord(plotX(r), xMinPlot, xMaxPlot, scale === "log"), i)) : undefined,
        textfont: isParetoLabeled ? {{ size: 10, color: tokens.paretoLabel }} : undefined,
        hoverinfo: "skip",
        line: {{ color: paretoColor, width: 1.5, dash: "dot" }},
      }});
      const familyEndpoints = [];
      const showFamilyLines = Boolean(opts.showFamilyLines);
      const topCreators = selectTopCreators(candidateRows, 9);
      const familyColorMap = creatorColorMap(topCreators, tokens);
      if (showFamilyLines || colorMode === "creator") {{
        const familyGroups = new Map();
        for (const r of candidateRows) {{
          const pv = r._pv || parseEffortVariant(r.name);
          if (!pv.isReasoning) continue;
          const fKey = r._familyKey || JSON.stringify([r.creator, pv.family]);
          if (!familyGroups.has(fKey)) familyGroups.set(fKey, []);
          familyGroups.get(fKey).push({{ row: r, rank: pv.rank, family: pv.family }});
        }}
        const linesByCreator = new Map();
        for (const items of familyGroups.values()) {{
          if (items.length < 2) continue;
          items.sort((a, b) => (a.rank - b.rank) || ((plotX(a.row) ?? 0) - (plotX(b.row) ?? 0)) || a.row.name.localeCompare(b.row.name));
          const creator = items[0].row.creator;
          const grp = topCreators.includes(creator) ? creator : "Other";
          if (!linesByCreator.has(grp)) linesByCreator.set(grp, []);
          linesByCreator.get(grp).push({{ family: items[0].family, items }});
          familyEndpoints.push(items[items.length - 1].row);
        }}
        const orderedLineGroups = [...topCreators, "Other"];
        for (const grp of orderedLineGroups) {{
          const segs = linesByCreator.get(grp);
          if (!segs) continue;
          const xs = [];
          const ys = [];
          segs.forEach((seg, idx) => {{
            if (idx > 0) {{ xs.push(null); ys.push(null); }}
            for (const it of seg.items) {{
              xs.push(plotX(it.row));
              ys.push(it.row.intelligence_index);
            }}
          }});
          const hasFrontierPt = segs.some(seg => seg.items.some(it => frontierIdSet.has(it.row.id)));
          traces.push({{
            type: "scatter",
            mode: "lines",
            name: colorMode !== "creator" ? grp : (segs.length === 1 ? `${{grp}} · ${{segs[0].family}}` : `${{grp}} · Reasoning families`),
            legendgroup: grp,
            legendrank: grp === "Other" ? 30 : 20,
            x: xs,
            y: ys,
            line: {{ color: familyColorMap.get(grp), width: 1.5 }},
            opacity: paretoOnly ? 0.14 : (colorMode === "creator" ? 0.55 : 0.48),
            showlegend: colorMode !== "creator" && (!paretoOnly || hasFrontierPt),
            hoverinfo: "skip",
          }});
        }}
      }}
      if (colorMode === "creator") {{
        const colorMap = familyColorMap;
        const byGroup = new Map();
        for (const c of topCreators) byGroup.set(c, []);
        for (const r of candidateRows) {{
          const grp = byGroup.has(r.creator) ? r.creator : "Other";
          if (!byGroup.has(grp)) byGroup.set(grp, []);
          byGroup.get(grp).push(r);
        }}
        for (const grp of [...topCreators, "Other"]) {{
          const items = byGroup.get(grp);
          if (!items || items.length === 0) continue;
          const baseOp = pointOpacity(items);
          const hasFrontierPt = items.some(r => frontierIdSet.has(r.id));
          const traceIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: grp,
            legendgroup: grp,
            legendrank: grp === "Other" ? 30 : 20,
            showlegend: !paretoOnly || hasFrontierPt,
            x: items.map(plotX),
            y: items.map(r => r.intelligence_index),
            customdata: items.map(makeCustomData),
            text: items.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 10,
              color: colorMap.get(grp),
              opacity: baseOp,
              line: {{ width: 1, color: tokens.markerStroke }},
            }},
          }});
          scatterTraces.push({{ traceIdx, baseOpacity: baseOp, points: items.map(makePointMeta) }});
        }}
      }} else if (colorMode === "time") {{
        const waitMetric = opts.waitMetric || "e2e_s";
        const isLogCostColor = !isCostChart;
        const cKey = isLogCostColor ? "cost_per_task" : waitMetric;
        const cTitle = isLogCostColor ? "Cost/Task ($)" : ((WAIT_METRICS[waitMetric] && WAIT_METRICS[waitMetric].short) || waitMetric);
        const coloredRows = mainRows.filter(r => r[cKey] !== null && r[cKey] !== undefined && r[cKey] > 0);
        const missingColorRows = mainRows.filter(r => r[cKey] === null || r[cKey] === undefined || r[cKey] <= 0);
        const logVals = coloredRows.map(r => Math.log10(r[cKey]));
        const logBounds = computeSpeedBounds(logVals);
        const cMinLog = logBounds ? logBounds.cmin : (logVals.length ? Math.min(...logVals) : 0);
        const cMaxLog = logBounds ? logBounds.cmax : (logVals.length ? Math.max(...logVals) : 1);
        const cbTicks = (coloredRows.length > 0 && cMaxLog >= cMinLog)
          ? buildLogTicks(10 ** cMinLog, 10 ** cMaxLog, isLogCostColor)
          : {{ tickvals: [], ticktext: [] }};
        const cOp = pointOpacity(coloredRows);
        const cIdx = traces.length;
        traces.push({{
          type: "scatter",
          mode: "markers",
          name: "Models",
          legendrank: 10,
          x: coloredRows.map(r => r[xKey]),
          y: coloredRows.map(r => r.intelligence_index),
          customdata: coloredRows.map(makeCustomData),
          text: coloredRows.map(r => r._hoverText ?? hoverText(r)),
          hoverinfo: "none",
          marker: {{
            size: 10,
            opacity: cOp,
            color: logVals,
            colorscale: tokens.plasma,
            reversescale: true,
            ...(logBounds ? {{ cauto: false, cmin: logBounds.cmin, cmax: logBounds.cmax }} : {{}}),
            showscale: coloredRows.length > 0,
            colorbar: {{
              title: cTitle,
              thickness: 13,
              outlinewidth: 0,
              ...(cbTicks.tickvals.length > 0 ? {{ tickvals: cbTicks.tickvals.map(Math.log10), ticktext: cbTicks.ticktext }} : {{}}),
            }},
            line: {{ width: 1, color: tokens.markerStroke }},
          }},
        }});
        scatterTraces.push({{ traceIdx: cIdx, baseOpacity: cOp, points: coloredRows.map(makePointMeta) }});
        if (missingColorRows.length > 0) {{
          const msOp = pointOpacity(missingColorRows);
          const msIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: isLogCostColor ? "No cost data" : "No time data",
            showlegend: !paretoOnly || missingColorRows.some(r => frontierIdSet.has(r.id)),
            x: missingColorRows.map(r => r[xKey]),
            y: missingColorRows.map(r => r.intelligence_index),
            customdata: missingColorRows.map(makeCustomData),
            text: missingColorRows.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 10,
              symbol: "circle-open",
              color: tokens.noSpeed,
              opacity: msOp,
              line: {{ width: 1.5, color: tokens.noSpeed }},
            }},
          }});
          scatterTraces.push({{ traceIdx: msIdx, baseOpacity: msOp, points: missingColorRows.map(makePointMeta) }});
        }}
        if (zeroRows.length > 0) {{
          const zOp = pointOpacity(zeroRows);
          const zIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: scale === "log" ? "$0 Models (log floor)" : "$0 Models",
            showlegend: !paretoOnly || zeroRows.some(r => frontierIdSet.has(r.id)),
            x: zeroRows.map(plotX),
            y: zeroRows.map(r => r.intelligence_index),
            customdata: zeroRows.map(makeCustomData),
            text: zeroRows.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 11,
              symbol: "diamond",
              color: tokens.zeroMarker,
              opacity: zOp,
              line: {{ width: 1, color: tokens.zeroStroke }},
            }},
          }});
          scatterTraces.push({{ traceIdx: zIdx, baseOpacity: zOp, points: zeroRows.map(makePointMeta) }});
        }}
      }} else {{
        const speedOp = pointOpacity(speedRows);
        const speedBounds = computeSpeedBounds(speedRows.map(r => r.output_tps));
        const speedIdx = traces.length;
        traces.push({{
          type: "scatter",
          mode: "markers",
          name: "Models",
          legendrank: 10,
          x: speedRows.map(r => r[xKey]),
          y: speedRows.map(r => r.intelligence_index),
          customdata: speedRows.map(makeCustomData),
          text: speedRows.map(r => r._hoverText ?? hoverText(r)),
          hoverinfo: "none",
          marker: {{
            size: 10,
            opacity: speedOp,
            color: speedRows.map(r => r.output_tps),
            colorscale: tokens.plasma,
            ...(speedBounds ? {{ cauto: false, cmin: speedBounds.cmin, cmax: speedBounds.cmax }} : {{}}),
            showscale: speedRows.length > 0,
            colorbar: {{ title: speedBounds ? "tok/s (p5–p95)" : "tok/s", thickness: 13, outlinewidth: 0 }},
            line: {{ width: 1, color: tokens.markerStroke }},
          }},
        }});
        scatterTraces.push({{ traceIdx: speedIdx, baseOpacity: speedOp, points: speedRows.map(makePointMeta) }});
        if (noSpeedRows.length > 0) {{
          const nsOp = pointOpacity(noSpeedRows);
          const nsIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: "No speed data",
            showlegend: !paretoOnly || noSpeedRows.some(r => frontierIdSet.has(r.id)),
            x: noSpeedRows.map(r => r[xKey]),
            y: noSpeedRows.map(r => r.intelligence_index),
            customdata: noSpeedRows.map(makeCustomData),
            text: noSpeedRows.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 10,
              symbol: "circle-open",
              color: tokens.noSpeed,
              opacity: nsOp,
              line: {{ width: 1.5, color: tokens.noSpeed }},
            }},
          }});
          scatterTraces.push({{ traceIdx: nsIdx, baseOpacity: nsOp, points: noSpeedRows.map(makePointMeta) }});
        }}
        if (zeroRows.length > 0) {{
          const zOp = pointOpacity(zeroRows);
          const zIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: scale === "log" ? "$0 Models (log floor)" : "$0 Models",
            showlegend: !paretoOnly || zeroRows.some(r => frontierIdSet.has(r.id)),
            x: zeroRows.map(plotX),
            y: zeroRows.map(r => r.intelligence_index),
            customdata: zeroRows.map(makeCustomData),
            text: zeroRows.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 11,
              symbol: "diamond",
              color: tokens.zeroMarker,
              opacity: zOp,
              line: {{ width: 1, color: tokens.zeroStroke }},
            }},
          }});
          scatterTraces.push({{ traceIdx: zIdx, baseOpacity: zOp, points: zeroRows.map(makePointMeta) }});
        }}
      }}
      const xaxisCfg = {{ title: xLabel, type: scale, gridcolor: tokens.grid }};
      if (scale === "log" && plottedXs.length > 0) {{
        const posMinPlot = posRows.length > 0 ? Math.min(...posRows.map(r => r[xKey])) : xMinPlot;
        const ticks = buildLogTicks(zeroRows.length > 0 ? posMinPlot : xMinPlot, xMaxPlot, isCostChart);
        if (isCostChart && zeroRows.length > 0) {{
          if (ticks.tickvals.length === 0 || (Math.log10(ticks.tickvals[0]) - Math.log10(logFloor)) >= 0.22) {{
            ticks.tickvals.unshift(logFloor);
            ticks.ticktext.unshift("$0");
          }}
        }}
        if (ticks.tickvals.length > 0) {{
          xaxisCfg.tickmode = "array";
          xaxisCfg.tickvals = ticks.tickvals;
          xaxisCfg.ticktext = ticks.ticktext;
        }}
        xaxisCfg.range = [Math.log10(xMinPlot) - 0.08, Math.log10(xMaxPlot) + 0.14];
      }} else if (scale === "linear" && plottedXs.length > 0) {{
        const span = xMaxPlot - xMinPlot;
        xaxisCfg.range = span > 0 ? [xMinPlot - 0.05 * span, xMaxPlot * 1.15] : [xMinPlot - 0.1, xMaxPlot * 1.15 + 0.1];
      }}
      const yaxisCfg = {{ title: "Intelligence Index", gridcolor: tokens.grid }};
      if (plottedYs.length > 0) {{
        const ySpan = Math.max(1, yMaxPlot - yMinPlot);
        yaxisCfg.range = [yMinPlot - 0.06 * ySpan, yMaxPlot + 0.08 * ySpan];
      }}
      if (xaxisCfg.range) bounds.xRange = xaxisCfg.range;
      if (yaxisCfg.range) bounds.yRange = yaxisCfg.range;

      const legendItemCount = traces.filter(t => t.showlegend !== false).length;
      const gdEl = typeof document !== "undefined" && typeof document.getElementById === "function" ? document.getElementById(divId) : null;
      const containerW = (gdEl && gdEl.clientWidth > 200) ? gdEl.clientWidth : 1120;
      const containerH = (gdEl && gdEl.clientHeight > 200) ? gdEl.clientHeight : 540;
      const layoutBase = baseLayout(tokens);
      const marginT = legendTopMargin(legendItemCount, containerW, colorMode === "creator" || showFamilyLines);
      layoutBase.margin = {{ ...layoutBase.margin, t: marginT }};
      const estPlotW = Math.max(360, containerW - 64 - (colorMode !== "creator" ? 105 : 28));
      const estPlotH = Math.max(240, containerH - marginT - 56);

      const placedLabelFamilies = [];
      const annotations = [];
      if (labelMode === "auto") {{
        const familyGroups = buildFamilyLabelCandidates(candidateRows, frontierIdSet, search, matches, plotX);
        const placed = placeFamilyLabels(familyGroups, xKey, "intelligence_index", scale, bounds, candidateRows, {{
          plotW: estPlotW,
          plotH: estPlotH,
          maxLabels: familyGroups.length > 35 ? 28 : 30,
        }});
        for (const p of placed) {{
          const grp = topCreators.includes(p.creator) ? p.creator : "Other";
          const isOther = grp === "Other";
          const cColor = isOther
            ? (tokens.isLight ? "#94a3b8" : "#475569")
            : (familyColorMap.get(grp) || tokens.paretoLabel);
          annotations.push({{
            xref: "x",
            yref: "y",
            x: scale === "log" ? Math.log10(p.anchorX) : p.anchorX,
            y: p.anchorY,
            axref: "pixel",
            ayref: "pixel",
            ax: Math.round(p.ax),
            ay: Math.round(p.ay),
            xanchor: p.xanchor,
            yanchor: p.yanchor,
            text: escHtml(p.label),
            showarrow: true,
            arrowhead: 0,
            arrowwidth: 1.1,
            standoff: 5,
            arrowcolor: cColor,
            bgcolor: tokens.isLight ? "rgba(255,255,255,0.88)" : "rgba(15,23,42,0.86)",
            bordercolor: cColor,
            borderwidth: 1,
            borderpad: 2,
            font: {{ size: 11, color: isOther ? tokens.muted : tokens.text }},
            captureevents: false,
            name: p.familyKey,
          }});
          placedLabelFamilies.push(p.familyKey);
        }}
      }}
      const shapes = [];
      const hasZeroSep = isCostChart && scale === "log" && zeroRows.length > 0 && posRows.length > 0;
      if (hasZeroSep) {{
        const posMinLog = Math.log10(Math.min(...posRows.map(r => r[xKey])));
        const sepX = 10 ** ((Math.log10(logFloor) + posMinLog) / 2);
        shapes.push({{
          type: "line",
          xref: "x",
          yref: "paper",
          x0: sepX,
          x1: sepX,
          y0: 0,
          y1: 1,
          layer: "below",
          line: {{ color: tokens.border, width: 1, dash: "dot" }},
        }});
      }}
      const images = candidateRows.length >= 4 ? buildSweetSpotImages(tokens) : [];
      if (candidateRows.length >= 4) {{
        annotations.push({{
          xref: "paper",
          yref: "paper",
          x: 0.012,
          y: 0.975,
          xanchor: "left",
          yanchor: "top",
          text: "Sweet Spot",
          showarrow: false,
          bgcolor: hasZeroSep ? (tokens.isLight ? "rgba(236,253,245,0.9)" : "rgba(15,23,42,0.8)") : undefined,
          borderpad: hasZeroSep ? 2 : undefined,
          font: {{ size: 11, color: tokens.sweetSpotText }},
        }});
      }} else if (candidateRows.length === 0) {{
        xaxisCfg.showticklabels = false;
        xaxisCfg.showgrid = false;
        xaxisCfg.zeroline = false;
        yaxisCfg.showticklabels = false;
        yaxisCfg.showgrid = false;
        yaxisCfg.zeroline = false;
        annotations.push({{
          xref: "paper",
          yref: "paper",
          x: 0.5,
          y: 0.5,
          xanchor: "center",
          yanchor: "middle",
          text: "No models match current filters",
          showarrow: false,
          font: {{ size: 14, color: tokens.muted }},
        }});
      }}
      const hoverLineColor = tokens.isLight ? "#0f172a" : "#f8fafc";
      traces.push({{
        type: "scatter",
        mode: "lines+markers",
        name: "__hover_family_line",
        x: [],
        y: [],
        visible: false,
        showlegend: false,
        hoverinfo: "skip",
        line: {{ color: hoverLineColor, width: 2.5 }},
        marker: {{ size: 13, symbol: "circle-open", color: hoverLineColor, line: {{ width: 2, color: hoverLineColor }} }},
      }});
      const hoverState = {{ hoverLineTraceIdx: traces.length - 1, scatterTraces, hoverLineColor, haloColor: tokens.plotBg, labelFamilies: placedLabelFamilies }};
      plotChart(divId, traces, {{
        ...layoutBase,
        title: titleObj(title),
        xaxis: xaxisCfg,
        yaxis: yaxisCfg,
        shapes,
        images,
        annotations,
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
      }}, {{ responsive: true }});
      attachFamilyHover(divId, hoverState, opts.onModelClick);
    }}

    function renderCostTimeChart(divId, noteId, rows, timeKey, scale, includeZero, opts = {{}}) {{
      const search = (opts.search || "").trim().toLowerCase();
      const labelMode = opts.labelMode || "auto";
      const colorMode = opts.colorMode || "speed";
      const paretoOnly = Boolean(opts.paretoOnly);
      const tokens = opts.tokens || themeTokens("dark");
      const matches = r => !search || (r._nameLc ?? r.name.toLowerCase()).includes(search) || (r._creatorLc ?? r.creator.toLowerCase()).includes(search);

      const withMetrics = rows.filter(r =>
        r.cost_per_task !== null && r.cost_per_task !== undefined && r.cost_per_task >= 0 &&
        r[timeKey] !== null && r[timeKey] !== undefined && r[timeKey] > 0 &&
        r.intelligence_index !== null && r.intelligence_index !== undefined
      );
      const posRows = withMetrics.filter(r => r.cost_per_task > 0);
      const zeroRows = includeZero ? withMetrics.filter(r => r.cost_per_task === 0) : [];
      const candidateRows = includeZero ? withMetrics : posRows;

      const frontier2D = paretoFrontier(candidateRows, "cost_per_task", "intelligence_index");
      const frontier3D = paretoFrontier3D(candidateRows, "cost_per_task", timeKey, "intelligence_index");
      const frontier3DIdSet = new Set(frontier3D.map(r => r.id));
      const pointOpacity = list => paretoOnly
        ? list.map(r => (frontier3DIdSet.has(r.id) && matches(r)) ? 1.0 : 0.10)
        : (search ? list.map(r => matches(r) ? 0.95 : 0.16) : 0.86);

      const logFloor = posRows.length > 0 ? Math.min(...posRows.map(r => r.cost_per_task)) * 0.35 : 0.0001;
      const plotX = r => (scale === "log" && r.cost_per_task === 0) ? logFloor : r.cost_per_task;

      const plottedXs = candidateRows.map(plotX).filter(v => v !== null && v !== undefined && (scale !== "log" || v > 0));
      const plottedYs = candidateRows.map(r => r.intelligence_index);
      const xMinPlot = plottedXs.length ? Math.min(...plottedXs) : 0.01;
      const xMaxPlot = plottedXs.length ? Math.max(...plottedXs) : 1;
      const yMinPlot = plottedYs.length ? Math.min(...plottedYs) : 0;
      const yMaxPlot = plottedYs.length ? Math.max(...plottedYs) : 100;
      const bounds = {{ xMin: xMinPlot, xMax: xMaxPlot, yMin: yMinPlot, yMax: yMaxPlot, plotX }};

      const waitMeta = WAIT_METRICS[timeKey] || WAIT_METRICS.e2e_s;
      if (noteId) {{
        const noteEl = document.getElementById(noteId);
        if (noteEl) {{
          const caveat = timeKey === "est_task_gen_s" ? " · Output-equiv upper bound; excludes $0 models." : "";
          const mirrorNote = colorMode === "creator"
            ? "Note: mirrors Cost/Task above in Creator color mode — switch Color to Speed to compare. · "
            : (colorMode === "time" ? "Note: mirrors Cost/Task above in Time color mode — switch Color to Speed to compare. · " : "");
          if (paretoOnly) {{
            noteEl.textContent = `${{mirrorNote}}Showing ${{frontier3D.length}} 3D Pareto models (of ${{candidateRows.length}} scored; ${{frontier2D.length}} on 2D II×Cost frontier).${{caveat}}`;
          }} else {{
            const countDesc = (zeroRows.length > 0 && scale === "log")
              ? `${{posRows.length}} paid + ${{zeroRows.length}} $0 models (plotted at left-edge log floor)`
              : `${{candidateRows.length}} models plotted`;
            noteEl.textContent = `${{mirrorNote}}${{countDesc}}; ${{frontier2D.length}} on II×Cost frontier (${{frontier3D.length}} on 3D II×Cost×Time Pareto).${{caveat}}`;
          }}
        }}
      }}

      const traces = [];
      const scatterTraces = [];
      const makeCustomData = r => {{
        const pv = r._pv || parseEffortVariant(r.name);
        return {{
          id: r.id,
          name: r.name,
          familyKey: r._familyKey || JSON.stringify([r.creator, pv.family]),
          isReasoning: pv.isReasoning,
          rank: pv.rank,
          creator: r.creator,
          release_date: r.release_date,
          intelligence_index: r.intelligence_index,
          cost_per_task: r.cost_per_task,
          blended_price_3_to_1: r.blended_price_3_to_1,
          output_tps: r.output_tps,
          ttfat_s: r.ttfat_s,
          ttft_s: r.ttft_s,
          e2e_s: r.e2e_s,
          out_equiv_tokens_k: r.out_equiv_tokens_k,
          est_task_gen_s: r.est_task_gen_s,
        }};
      }};
      const makePointMeta = r => {{
        const pv = r._pv || parseEffortVariant(r.name);
        return {{
          x: plotX(r),
          y: r.intelligence_index,
          familyKey: r._familyKey || JSON.stringify([r.creator, pv.family]),
          isReasoning: pv.isReasoning,
          rank: pv.rank,
          tag: pv.tag ? (EFFORT_SHORT_TAGS[pv.tag.toLowerCase()] || pv.tag) : null,
        }};
      }};

      const isParetoLabeled = labelMode === "pareto";
      const paretoColor = colorMode === "creator" ? tokens.paretoCreator : tokens.paretoLine;
      traces.push({{
        type: "scatter",
        mode: isParetoLabeled ? "lines+text" : "lines",
        name: "Pareto Frontier",
        legendrank: 100,
        x: frontier2D.map(plotX),
        y: frontier2D.map(r => r.intelligence_index),
        text: isParetoLabeled ? frontier2D.map(r => shortLabel(r.name)) : undefined,
        textposition: isParetoLabeled ? frontier2D.map((r, i) => edgeTextPos(normCoord(plotX(r), xMinPlot, xMaxPlot, scale === "log"), i)) : undefined,
        textfont: isParetoLabeled ? {{ size: 10, color: tokens.paretoLabel }} : undefined,
        hoverinfo: "skip",
        line: {{ color: paretoColor, width: 1.5, dash: "dot" }},
      }});

      const showFamilyLines = Boolean(opts.showFamilyLines);
      const topCreators = selectTopCreators(candidateRows, 9);
      const familyColorMap = creatorColorMap(topCreators, tokens);
      if (showFamilyLines || colorMode === "creator") {{
        const familyGroups = new Map();
        for (const r of candidateRows) {{
          const pv = r._pv || parseEffortVariant(r.name);
          if (!pv.isReasoning) continue;
          const fKey = r._familyKey || JSON.stringify([r.creator, pv.family]);
          if (!familyGroups.has(fKey)) familyGroups.set(fKey, []);
          familyGroups.get(fKey).push({{ row: r, rank: pv.rank, family: pv.family }});
        }}
        const linesByCreator = new Map();
        for (const items of familyGroups.values()) {{
          if (items.length < 2) continue;
          items.sort((a, b) => (a.rank - b.rank) || ((plotX(a.row) ?? 0) - (plotX(b.row) ?? 0)) || a.row.name.localeCompare(b.row.name));
          const creator = items[0].row.creator;
          const grp = topCreators.includes(creator) ? creator : "Other";
          if (!linesByCreator.has(grp)) linesByCreator.set(grp, []);
          linesByCreator.get(grp).push({{ family: items[0].family, items }});
        }}
        for (const grp of [...topCreators, "Other"]) {{
          const segs = linesByCreator.get(grp);
          if (!segs) continue;
          const xs = [];
          const ys = [];
          segs.forEach((seg, idx) => {{
            if (idx > 0) {{ xs.push(null); ys.push(null); }}
            for (const it of seg.items) {{
              xs.push(plotX(it.row));
              ys.push(it.row.intelligence_index);
            }}
          }});
          const hasFrontierPt = segs.some(seg => seg.items.some(it => frontier3DIdSet.has(it.row.id)));
          traces.push({{
            type: "scatter",
            mode: "lines",
            name: colorMode !== "creator" ? grp : (segs.length === 1 ? `${{grp}} · ${{segs[0].family}}` : `${{grp}} · Reasoning families`),
            legendgroup: grp,
            legendrank: grp === "Other" ? 30 : 20,
            x: xs,
            y: ys,
            line: {{ color: familyColorMap.get(grp), width: 1.5 }},
            opacity: paretoOnly ? 0.14 : (colorMode === "creator" ? 0.55 : 0.48),
            showlegend: colorMode !== "creator" && (!paretoOnly || hasFrontierPt),
            hoverinfo: "skip",
          }});
        }}
      }}

      if (colorMode === "creator") {{
        const byGroup = new Map();
        for (const c of topCreators) byGroup.set(c, []);
        for (const r of candidateRows) {{
          const grp = byGroup.has(r.creator) ? r.creator : "Other";
          if (!byGroup.has(grp)) byGroup.set(grp, []);
          byGroup.get(grp).push(r);
        }}
        for (const grp of [...topCreators, "Other"]) {{
          const items = byGroup.get(grp);
          if (!items || items.length === 0) continue;
          const baseOp = pointOpacity(items);
          const hasFrontierPt = items.some(r => frontier3DIdSet.has(r.id));
          const traceIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: grp,
            legendgroup: grp,
            legendrank: grp === "Other" ? 30 : 20,
            showlegend: !paretoOnly || hasFrontierPt,
            x: items.map(plotX),
            y: items.map(r => r.intelligence_index),
            customdata: items.map(makeCustomData),
            text: items.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 10,
              color: familyColorMap.get(grp),
              opacity: baseOp,
              line: {{ width: 1, color: tokens.markerStroke }},
            }},
          }});
          scatterTraces.push({{ traceIdx, baseOpacity: baseOp, points: items.map(makePointMeta) }});
        }}
      }} else {{
        const logVals = posRows.map(r => Math.log10(r[timeKey]));
        const logBounds = computeSpeedBounds(logVals);
        const cMinLog = logBounds ? logBounds.cmin : (logVals.length ? Math.min(...logVals) : 0);
        const cMaxLog = logBounds ? logBounds.cmax : (logVals.length ? Math.max(...logVals) : 1);
        const cbTicks = (posRows.length > 0 && cMaxLog >= cMinLog)
          ? buildLogTicks(10 ** cMinLog, 10 ** cMaxLog, false)
          : {{ tickvals: [], ticktext: [] }};
        const paidOp = pointOpacity(posRows);
        const paidIdx = traces.length;
        traces.push({{
          type: "scatter",
          mode: "markers",
          name: "Models",
          legendrank: 10,
          x: posRows.map(r => r.cost_per_task),
          y: posRows.map(r => r.intelligence_index),
          customdata: posRows.map(makeCustomData),
          text: posRows.map(r => r._hoverText ?? hoverText(r)),
          hoverinfo: "none",
          marker: {{
            size: 10,
            opacity: paidOp,
            color: logVals,
            colorscale: tokens.plasma,
            reversescale: true,
            ...(logBounds ? {{ cauto: false, cmin: logBounds.cmin, cmax: logBounds.cmax }} : {{}}),
            showscale: posRows.length > 0,
            colorbar: {{
              title: waitMeta.short,
              thickness: 13,
              outlinewidth: 0,
              ...(cbTicks.tickvals.length > 0 ? {{ tickvals: cbTicks.tickvals.map(Math.log10), ticktext: cbTicks.ticktext }} : {{}}),
            }},
            line: {{ width: 1, color: tokens.markerStroke }},
          }},
        }});
        scatterTraces.push({{ traceIdx: paidIdx, baseOpacity: paidOp, points: posRows.map(makePointMeta) }});
        if (zeroRows.length > 0) {{
          const zOp = pointOpacity(zeroRows);
          const zIdx = traces.length;
          traces.push({{
            type: "scatter",
            mode: "markers",
            name: scale === "log" ? "$0 Models (log floor)" : "$0 Models",
            showlegend: !paretoOnly || zeroRows.some(r => frontier3DIdSet.has(r.id)),
            x: zeroRows.map(plotX),
            y: zeroRows.map(r => r.intelligence_index),
            customdata: zeroRows.map(makeCustomData),
            text: zeroRows.map(r => r._hoverText ?? hoverText(r)),
            hoverinfo: "none",
            marker: {{
              size: 11,
              symbol: "diamond",
              color: tokens.zeroMarker,
              opacity: zOp,
              line: {{ width: 1, color: tokens.zeroStroke }},
            }},
          }});
          scatterTraces.push({{ traceIdx: zIdx, baseOpacity: zOp, points: zeroRows.map(makePointMeta) }});
        }}
      }}

      const xaxisCfg = {{ title: "Cost per Task (USD)", type: scale, gridcolor: tokens.grid }};
      if (scale === "log" && plottedXs.length > 0) {{
        const posMinPlot = posRows.length > 0 ? Math.min(...posRows.map(r => r.cost_per_task)) : xMinPlot;
        const ticks = buildLogTicks(zeroRows.length > 0 ? posMinPlot : xMinPlot, xMaxPlot, true);
        if (zeroRows.length > 0) {{
          if (ticks.tickvals.length === 0 || (Math.log10(ticks.tickvals[0]) - Math.log10(logFloor)) >= 0.22) {{
            ticks.tickvals.unshift(logFloor);
            ticks.ticktext.unshift("$0");
          }}
        }}
        if (ticks.tickvals.length > 0) {{
          xaxisCfg.tickmode = "array";
          xaxisCfg.tickvals = ticks.tickvals;
          xaxisCfg.ticktext = ticks.ticktext;
        }}
        xaxisCfg.range = [Math.log10(xMinPlot) - 0.08, Math.log10(xMaxPlot) + 0.14];
      }} else if (scale === "linear" && plottedXs.length > 0) {{
        const span = xMaxPlot - xMinPlot;
        xaxisCfg.range = span > 0 ? [xMinPlot - 0.05 * span, xMaxPlot * 1.15] : [xMinPlot - 0.1, xMaxPlot * 1.15 + 0.1];
      }}

      const yaxisCfg = {{ title: "Intelligence Index", gridcolor: tokens.grid }};
      if (plottedYs.length > 0) {{
        const ySpan = Math.max(1, yMaxPlot - yMinPlot);
        yaxisCfg.range = [yMinPlot - 0.06 * ySpan, yMaxPlot + 0.08 * ySpan];
      }}
      if (xaxisCfg.range) bounds.xRange = xaxisCfg.range;
      if (yaxisCfg.range) bounds.yRange = yaxisCfg.range;

      const legendItemCount = traces.filter(t => t.showlegend !== false).length;
      const gdEl = typeof document !== "undefined" && typeof document.getElementById === "function" ? document.getElementById(divId) : null;
      const containerW = (gdEl && gdEl.clientWidth > 200) ? gdEl.clientWidth : 1120;
      const containerH = (gdEl && gdEl.clientHeight > 200) ? gdEl.clientHeight : 540;
      const layoutBase = baseLayout(tokens);
      const marginT = legendTopMargin(legendItemCount, containerW, colorMode === "creator" || showFamilyLines);
      layoutBase.margin = {{ ...layoutBase.margin, t: marginT }};
      const estPlotW = Math.max(360, containerW - 64 - (colorMode !== "creator" ? 105 : 28));
      const estPlotH = Math.max(240, containerH - marginT - 56);

      const placedLabelFamilies = [];
      const annotations = [];
      if (labelMode === "auto") {{
        const familyGroups = buildFamilyLabelCandidates(candidateRows, frontier3DIdSet, search, matches, plotX);
        const placed = placeFamilyLabels(familyGroups, "cost_per_task", "intelligence_index", scale, bounds, candidateRows, {{
          plotW: estPlotW,
          plotH: estPlotH,
          maxLabels: familyGroups.length > 35 ? 28 : 30,
        }});
        for (const p of placed) {{
          const grp = topCreators.includes(p.creator) ? p.creator : "Other";
          const isOther = grp === "Other";
          const cColor = isOther
            ? (tokens.isLight ? "#94a3b8" : "#475569")
            : (familyColorMap.get(grp) || tokens.paretoLabel);
          annotations.push({{
            xref: "x",
            yref: "y",
            x: scale === "log" ? Math.log10(p.anchorX) : p.anchorX,
            y: p.anchorY,
            axref: "pixel",
            ayref: "pixel",
            ax: Math.round(p.ax),
            ay: Math.round(p.ay),
            xanchor: p.xanchor,
            yanchor: p.yanchor,
            text: escHtml(p.label),
            showarrow: true,
            arrowhead: 0,
            arrowwidth: 1.1,
            standoff: 5,
            arrowcolor: cColor,
            bgcolor: tokens.isLight ? "rgba(255,255,255,0.88)" : "rgba(15,23,42,0.86)",
            bordercolor: cColor,
            borderwidth: 1,
            borderpad: 2,
            font: {{ size: 11, color: isOther ? tokens.muted : tokens.text }},
            captureevents: false,
            name: p.familyKey,
          }});
          placedLabelFamilies.push(p.familyKey);
        }}
      }}

      const ctShapes = [];
      const hasZeroSep = scale === "log" && zeroRows.length > 0 && posRows.length > 0;
      if (hasZeroSep) {{
        const posMinLog = Math.log10(Math.min(...posRows.map(r => r.cost_per_task)));
        const sepX = 10 ** ((Math.log10(logFloor) + posMinLog) / 2);
        ctShapes.push({{
          type: "line",
          xref: "x",
          yref: "paper",
          x0: sepX,
          x1: sepX,
          y0: 0,
          y1: 1,
          layer: "below",
          line: {{ color: tokens.border, width: 1, dash: "dot" }},
        }});
      }}
      const images = candidateRows.length >= 4 ? buildSweetSpotImages(tokens, "top-left") : [];
      if (candidateRows.length >= 4) {{
        annotations.push({{
          xref: "paper",
          yref: "paper",
          x: 0.012,
          y: 0.975,
          xanchor: "left",
          yanchor: "top",
          text: "Sweet Spot",
          showarrow: false,
          bgcolor: hasZeroSep ? (tokens.isLight ? "rgba(236,253,245,0.9)" : "rgba(15,23,42,0.8)") : undefined,
          borderpad: hasZeroSep ? 2 : undefined,
          font: {{ size: 11, color: tokens.sweetSpotText }},
        }});
      }} else if (candidateRows.length === 0) {{
        xaxisCfg.showticklabels = false;
        xaxisCfg.showgrid = false;
        xaxisCfg.zeroline = false;
        yaxisCfg.showticklabels = false;
        yaxisCfg.showgrid = false;
        yaxisCfg.zeroline = false;
        annotations.push({{
          xref: "paper",
          yref: "paper",
          x: 0.5,
          y: 0.5,
          xanchor: "center",
          yanchor: "middle",
          text: "No models match current filters",
          showarrow: false,
          font: {{ size: 14, color: tokens.muted }},
        }});
      }}

      const hoverLineColor = tokens.isLight ? "#0f172a" : "#f8fafc";
      traces.push({{
        type: "scatter",
        mode: "lines+markers",
        name: "__hover_family_line",
        x: [],
        y: [],
        visible: false,
        showlegend: false,
        hoverinfo: "skip",
        line: {{ color: hoverLineColor, width: 2.5 }},
        marker: {{ size: 13, symbol: "circle-open", color: hoverLineColor, line: {{ width: 2, color: hoverLineColor }} }},
      }});
      const hoverState = {{ hoverLineTraceIdx: traces.length - 1, scatterTraces, hoverLineColor, haloColor: tokens.plotBg, labelFamilies: placedLabelFamilies }};
      const chartTitle = `Intelligence Index vs. Cost per Task vs. ${{colorMode === "creator" ? "Creator" : waitMeta.title}}`;
      plotChart(divId, traces, {{
        ...layoutBase,
        title: titleObj(chartTitle),
        xaxis: xaxisCfg,
        yaxis: yaxisCfg,
        shapes: ctShapes,
        images,
        annotations,
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
      }}, {{ responsive: true }});
      attachFamilyHover(divId, hoverState, opts.onModelClick);
    }}

    function renderCapabilities(rows, tokens) {{
      const caps = PAYLOAD.capabilities;
      const scored = rows
        .map(r => {{
          const vals = caps.map(c => r[c.key]).filter(v => v !== null && v !== undefined);
          return {{ row: r, count: vals.length, avg: vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : -1 }};
        }})
        .filter(x => x.count > 0)
        .sort((a, b) => b.avg - a.avg)
        .slice(0, 25)
        .reverse();
      const capLabels = uniqueLabelMap(scored.map(s => s.row));
      const capAnnotations = scored.length === 0 ? [{{
        xref: "paper",
        yref: "paper",
        x: 0.5,
        y: 0.5,
        xanchor: "center",
        yanchor: "middle",
        text: "No models match current filters",
        showarrow: false,
        font: {{ size: 14, color: tokens.muted }},
      }}] : [];
      plotChart("chart-capabilities", [{{
        type: "heatmap",
        x: caps.map(c => c.label),
        y: scored.map(s => capLabels.get(s.row)),
        z: scored.map(s => caps.map(c => s.row[c.key])),
        colorscale: tokens.capColorscale,
        hoverongaps: false,
      }}], {{
        ...baseLayout(tokens),
        title: titleObj("6-Domain Capability Indexes (Top 25 Models)"),
        margin: {{ l: 24, r: 28, t: 84, b: 80 }},
        yaxis: {{ automargin: true }},
        annotations: capAnnotations,
      }}, {{ responsive: true }});
    }}

    function renderTimeline(rows, tokens, onModelClick, opts = {{}}) {{
      const search = (opts.search || "").trim().toLowerCase();
      const matches = r => !search || (r._nameLc ?? r.name.toLowerCase()).includes(search) || (r._creatorLc ?? r.creator.toLowerCase()).includes(search);
      const valid = rows
        .filter(r => r.release_date && r.intelligence_index !== null && r.intelligence_index !== undefined)
        .sort((a, b) => a.release_date.localeCompare(b.release_date) || (a.intelligence_index - b.intelligence_index) || a.name.localeCompare(b.name));
      const topCreators = selectTopCreators(valid, 9);
      const colorMap = creatorColorMap(topCreators, tokens);
      const byGroup = new Map();
      for (const r of valid) {{
        const grp = topCreators.includes(r.creator) ? r.creator : "Other";
        if (!byGroup.has(grp)) byGroup.set(grp, []);
        byGroup.get(grp).push(r);
      }}
      const showCreatorLegend = byGroup.size > 1;
      const traces = [...byGroup.entries()].map(([grp, items]) => ({{
        type: "scatter",
        mode: "markers",
        name: grp,
        showlegend: showCreatorLegend,
        x: items.map(r => r.release_date),
        y: items.map(r => r.intelligence_index),
        text: items.map(r => r._hoverText ?? hoverText(r)),
        customdata: items.map(r => ({{
          id: r.id, name: r.name, creator: r.creator, release_date: r.release_date,
          intelligence_index: r.intelligence_index, cost_per_task: r.cost_per_task,
          blended_price_3_to_1: r.blended_price_3_to_1, output_tps: r.output_tps,
          ttfat_s: r.ttfat_s, ttft_s: r.ttft_s, e2e_s: r.e2e_s,
          out_equiv_tokens_k: r.out_equiv_tokens_k, est_task_gen_s: r.est_task_gen_s,
        }})),
        hoverinfo: "none",
        marker: {{
          size: 9,
          color: colorMap.get(grp),
          opacity: search ? items.map(r => (matches(r) ? 0.95 : 0.16)) : 0.86,
          line: {{ width: 1, color: tokens.markerStroke }},
        }},
      }}));
      const maxByDate = new Map();
      for (const r of valid) {{
        const prev = maxByDate.get(r.release_date);
        if (prev === undefined || r.intelligence_index > prev) maxByDate.set(r.release_date, r.intelligence_index);
      }}
      const frontier = [];
      let maxII = -Infinity;
      for (const [date, ii] of maxByDate.entries()) {{
        if (ii > maxII) {{ maxII = ii; frontier.push({{ release_date: date, intelligence_index: ii }}); }}
      }}
      if (frontier.length > 0) {{
        const lastDate = valid[valid.length - 1].release_date;
        if (frontier[frontier.length - 1].release_date < lastDate) {{
          frontier.push({{ release_date: lastDate, intelligence_index: maxII }});
        }}
      }}
      traces.push({{
        type: "scatter",
        mode: "lines",
        name: "Cumulative Frontier",
        x: frontier.map(r => r.release_date),
        y: frontier.map(r => r.intelligence_index),
        line: {{ shape: "hv", color: tokens.paretoLine, width: 2 }},
        hoverinfo: "skip",
      }});
      const timelineLayout = baseLayout(tokens);
      timelineLayout.margin = {{ ...timelineLayout.margin, t: 96 }};
      const tlAnnotations = valid.length === 0 ? [{{
        xref: "paper",
        yref: "paper",
        x: 0.5,
        y: 0.5,
        xanchor: "center",
        yanchor: "middle",
        text: "No models match current filters",
        showarrow: false,
        font: {{ size: 14, color: tokens.muted }},
      }}] : [];
      const dateSpanDays = valid.length >= 2
        ? (Date.parse(valid[valid.length - 1].release_date) - Date.parse(valid[0].release_date)) / 86400000
        : 0;
      const tlTickFormat = dateSpanDays > 180 ? "%b %Y" : "%b %d, %Y";
      plotChart("chart-timeline", traces, {{
        ...timelineLayout,
        title: titleObj("Intelligence Frontier Over Time"),
        xaxis: {{ title: "Release Date", gridcolor: tokens.grid, tickformat: tlTickFormat }},
        yaxis: {{ title: "Intelligence Index", gridcolor: tokens.grid }},
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
        annotations: tlAnnotations,
      }}, {{ responsive: true }});
      const tgd = document.getElementById("chart-timeline");
      if (tgd && typeof tgd.on === "function") {{
        if (typeof tgd.removeAllListeners === "function") {{
          tgd.removeAllListeners("plotly_hover");
          tgd.removeAllListeners("plotly_unhover");
          tgd.removeAllListeners("plotly_click");
        }}
        tgd.on("plotly_hover", ev => {{
          const pt = ev && ev.points && ev.points[0];
          const datum = pt && pt.customdata;
          if (!datum || tgd.__aaLastHoverId === (datum.id || datum.name)) return;
          tgd.__aaLastHoverId = datum.id || datum.name;
          setInspector("chart-timeline", datum);
        }});
        tgd.on("plotly_unhover", () => {{
          tgd.__aaLastHoverId = null;
          setInspector("chart-timeline", null);
        }});
        tgd.on("plotly_click", ev => {{
          const pt = ev && ev.points && ev.points[0];
          const datum = pt && pt.customdata;
          if (datum && typeof onModelClick === "function") {{
            onModelClick(datum, "chart-timeline");
          }}
        }});
      }}
    }}

    function renderLatencyAndCache(rows, tokens) {{
      const waitTop = rows
        .filter(r => r.ttft_s !== null && r.ttft_s !== undefined && r.thinking_wait_s !== null && r.thinking_wait_s !== undefined && r.thinking_wait_s > 0)
        .sort((a, b) => (b.thinking_wait_s - a.thinking_wait_s) || (b.ttfat_s - a.ttfat_s))
        .slice(0, 15)
        .reverse();
      const cacheTop = rows
        .filter(r => r.cache_discount_pct !== null && r.cache_discount_pct !== undefined && r.price_1m_input > 0)
        .sort((a, b) => b.cache_discount_pct - a.cache_discount_pct)
        .slice(0, 15)
        .reverse();
      const waitLabels = uniqueLabelMap(waitTop);
      const cacheLabels = uniqueLabelMap(cacheTop);
      const traces = [
        {{
          type: "bar",
          orientation: "h",
          name: "TTFT (s)",
          x: waitTop.map(r => r.ttft_s),
          y: waitTop.map(r => waitLabels.get(r)),
          marker: {{ color: tokens.barTtft }},
          xaxis: "x",
          yaxis: "y",
        }},
        {{
          type: "bar",
          orientation: "h",
          name: "Thinking Wait (TTFAT - TTFT, s)",
          x: waitTop.map(r => r.thinking_wait_s),
          y: waitTop.map(r => waitLabels.get(r)),
          marker: {{ color: tokens.barThinking }},
          xaxis: "x",
          yaxis: "y",
        }},
        {{
          type: "bar",
          orientation: "h",
          name: "Cache Discount %",
          x: cacheTop.map(r => r.cache_discount_pct),
          y: cacheTop.map(r => cacheLabels.get(r)),
          marker: {{ color: tokens.barCache }},
          xaxis: "x2",
          yaxis: "y2",
        }},
      ];
      const lcAnnotations = (waitTop.length === 0 && cacheTop.length === 0) ? [{{
        xref: "paper",
        yref: "paper",
        x: 0.5,
        y: 0.5,
        xanchor: "center",
        yanchor: "middle",
        text: "No models match current filters",
        showarrow: false,
        font: {{ size: 14, color: tokens.muted }},
      }}] : [];
      const unsplitWaitCount = rows.filter(r =>
        r.ttfat_s !== null && r.ttfat_s !== undefined && r.ttfat_s > 0 &&
        (r.ttft_s === null || r.ttft_s === undefined || r.thinking_wait_s === null || r.thinking_wait_s === undefined || r.thinking_wait_s <= 0)
      ).length;
      const lcNoteEl = document.getElementById("note-latency-cache");
      if (lcNoteEl) {{
        const exclNote = unsplitWaitCount > 0
          ? ` (${{unsplitWaitCount}} model${{unsplitWaitCount === 1 ? "" : "s"}} with TTFAT omitted — TTFT missing or equals TTFAT)`
          : "";
        lcNoteEl.textContent = `Top: Thinking wait (TTFT to TTFAT, ${{waitTop.length}} shown${{exclNote}}). Bottom: Prompt-cache discount % (${{cacheTop.length}} shown with input > $0).`;
      }}
      const waitTitlePart = waitTop.length < 15 ? `Top ${{waitTop.length}} split` : "Top 15 Thinking Wait";
      plotChart("chart-latency-cache", traces, {{
        ...baseLayout(tokens),
        barmode: "stack",
        title: titleObj(`Thinking Wait Breakdown (${{waitTitlePart}}) & Prompt-Cache Discount %`),
        margin: {{ l: 24, r: 28, t: 88, b: 52 }},
        xaxis: {{ domain: [0, 1], anchor: "y", title: "Seconds", gridcolor: tokens.grid }},
        yaxis: {{ domain: [0.56, 1], anchor: "x", automargin: true }},
        xaxis2: {{ domain: [0, 1], anchor: "y2", title: "Cache Discount (%)", gridcolor: tokens.grid }},
        yaxis2: {{ domain: [0, 0.42], anchor: "x2", automargin: true }},
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
        annotations: lcAnnotations,
      }}, {{ responsive: true }});
    }}

    function sortModelRows(rows, sortKey = "intelligence_index", sortDir = "desc") {{
      const dir = sortDir === "asc" ? 1 : -1;
      const isNil = v => v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v)) || v === "";
      return [...(rows || [])].sort((a, b) => {{
        const av = a ? a[sortKey] : null;
        const bv = b ? b[sortKey] : null;
        const aNil = isNil(av);
        const bNil = isNil(bv);
        if (aNil && bNil) return String(a && a.name || "").localeCompare(String(b && b.name || ""));
        if (aNil) return 1;
        if (bNil) return -1;
        let cmp = 0;
        if (typeof av === "number" && typeof bv === "number") {{
          cmp = av - bv;
        }} else {{
          cmp = String(av).localeCompare(String(bv));
        }}
        if (cmp !== 0) return cmp * dir;
        return String(a.name || "").localeCompare(String(b.name || ""));
      }});
    }}

    function csvEscape(val) {{
      if (val === null || val === undefined) return "";
      const s = String(val);
      return /[",\\r\\n]/.test(s) ? `"${{s.replace(/"/g, '""')}}"` : s;
    }}

    function buildFilteredCsv(rows) {{
      const headers = [
        "Model", "Creator", "Release Date", "Intelligence Index",
        "Cost/Task (USD)", "Blended 3:1 ($/1M)", "Speed (tok/s)",
        "TTFAT (s)", "TTFT (s)", "Cache Discount (%)",
        "E2E (s)", "Out-Equiv Tok/Task (k)", "Est. Task Gen* (s)"
      ];
      const lines = [headers.map(csvEscape).join(",")];
      for (const r of (rows || [])) {{
        lines.push([
          r.name, r.creator, r.release_date, r.intelligence_index,
          r.cost_per_task, r.blended_price_3_to_1, r.output_tps,
          r.ttfat_s, r.ttft_s, r.cache_discount_pct,
          r.e2e_s, r.out_equiv_tokens_k, r.est_task_gen_s,
        ].map(csvEscape).join(","));
      }}
      return lines.join("\\r\\n");
    }}

    function init() {{
      const creatorSel = document.getElementById("creator-filter");
      const presetSel = document.getElementById("preset-filter");
      const excludeInput = document.getElementById("exclude-models");
      const toggleExclBtn = document.getElementById("toggle-exclusions");
      const exclPanel = document.getElementById("exclusion-panel");
      const provContainer = document.getElementById("provider-checkboxes");
      const provSearchInput = document.getElementById("provider-search");
      const creatorOverrideNote = document.getElementById("creator-override-note");
      const activeFiltersBar = document.getElementById("active-filters-bar");
      const modelCountBadge = document.getElementById("model-count-badge");
      const toggleControlsBtn = document.getElementById("toggle-controls");
      const controlsBar = document.getElementById("controls-bar");
      const themeSel = document.getElementById("theme-toggle");
      const lastClickedEl = document.getElementById("last-clicked-action");
      const savePresetName = document.getElementById("save-preset-name");
      const savePresetBtn = document.getElementById("save-preset-btn");
      const deletePresetBtn = document.getElementById("delete-preset-btn");
      const tableBody = document.getElementById("model-table-body");
      const tableCountEl = document.getElementById("table-count");
      const exportCsvBtn = document.getElementById("export-csv-btn");
      const modelTableEl = document.getElementById("model-table");
      let tableSortKey = "intelligence_index";
      const TABLE_PAGE_SIZE = 100;
      let tableSortDir = "desc";
      let tableShowAll = false;
      let lastFilteredRows = [];
      let cachedFiltered = [];
      const tableFooterEl = document.getElementById("table-footer");
      const tableShowAllBtn = document.getElementById("table-show-all-btn");
      preprocessRows(PAYLOAD.rows);
      const hasE2E = PAYLOAD.rows.some(r => r.e2e_s !== null && r.e2e_s !== undefined && r.e2e_s >= 0);
      const defaultWaitMetric = hasE2E ? "e2e_s" : "est_task_gen_s";
      const waitSel = document.getElementById("wait-metric");
      if (!hasE2E && waitSel && waitSel.options) {{
        for (const opt of waitSel.options) {{
          if (opt.value === "e2e_s") {{
            opt.textContent = "E2E Response (s) — no data";
            opt.disabled = true;
          }}
        }}
      }}
      if (!hasE2E && modelTableEl && typeof modelTableEl.querySelector === "function") {{
        const e2eTh = modelTableEl.querySelector('th[data-col="e2e_s"]');
        if (e2eTh) e2eTh.hidden = true;
      }}

      const savedTheme = loadSavedTheme();
      if (savedTheme && themeSel) themeSel.value = savedTheme;

      const creatorCounts = new Map();
      for (const r of PAYLOAD.rows) {{
        creatorCounts.set(r.creator, (creatorCounts.get(r.creator) || 0) + 1);
      }}
      const creators = [...creatorCounts.keys()].sort();
      if (provSearchInput) provSearchInput.placeholder = `Filter ${{creators.length}} providers...`;
      const providerChecks = new Map();
      const providerItems = [];
      for (const c of creators) {{
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        creatorSel.appendChild(opt);

        const lbl = document.createElement("label");
        lbl.className = "provider-pill";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.value = c;
        cb.checked = true;
        if (cb.addEventListener) cb.addEventListener("change", () => {{ clearCustomPresetIfSelected(); redraw(); }});
        let swatch = null;
        if (lbl.appendChild) {{
          const txt = ` ${{c}} (${{creatorCounts.get(c) || 0}})`;
          lbl.appendChild(cb);
          lbl.appendChild(document.createTextNode ? document.createTextNode(txt) : Object.assign(document.createElement("span"), {{ textContent: txt }}));
          if (CREATOR_PALETTE_DARK[c]) {{
            swatch = document.createElement("span");
            swatch.className = "provider-swatch";
            if (swatch.setAttribute) swatch.setAttribute("data-swatch-creator", c);
            if (swatch.style) swatch.style.backgroundColor = CREATOR_PALETTE_DARK[c];
            lbl.appendChild(swatch);
          }}
          if (provContainer && provContainer.appendChild) provContainer.appendChild(lbl);
        }}
        providerChecks.set(c, cb);
        providerItems.push({{ cb, lbl, swatch, creator: c, nameLc: c.toLowerCase() }});
      }}
      if (provSearchInput && provSearchInput.addEventListener) {{
        provSearchInput.addEventListener("input", () => {{
          const q = (provSearchInput.value || "").trim().toLowerCase();
          for (const item of providerItems) {{
            item.lbl.hidden = Boolean(q && !item.nameLc.includes(q));
          }}
        }});
      }}
      if (typeof window !== "undefined" && window.innerWidth > 0 && window.innerWidth <= 768 && controlsBar && toggleControlsBtn) {{
        controlsBar.hidden = true;
        if (toggleControlsBtn.setAttribute) toggleControlsBtn.setAttribute("aria-expanded", "false");
        toggleControlsBtn.textContent = "Show Filters";
      }}
      if (toggleControlsBtn && toggleControlsBtn.addEventListener && controlsBar) {{
        toggleControlsBtn.addEventListener("click", () => {{
          const nextHidden = !controlsBar.hidden;
          controlsBar.hidden = nextHidden;
          if (toggleControlsBtn.setAttribute) toggleControlsBtn.setAttribute("aria-expanded", String(!nextHidden));
          toggleControlsBtn.textContent = nextHidden ? "Show Filters" : "Hide Filters";
        }});
      }}

      let customPresets = loadCustomPresets();
      let activeCustomPreset = null;
      const clearCustomPresetIfSelected = () => {{
        if (presetSel && (presetSel.value || "").startsWith("custom:")) {{
          presetSel.value = "__NONE__";
        }}
        activeCustomPreset = null;
      }};
      const renderCustomPresetOptions = () => {{
        if (!presetSel) return;
        if (presetSel.querySelectorAll) {{
          for (const opt of presetSel.querySelectorAll('option[data-custom="1"]')) {{
            if (opt.remove) opt.remove();
          }}
        }}
        for (const name of Object.keys(customPresets).sort()) {{
          const opt = document.createElement("option");
          opt.value = `custom:${{name}}`;
          opt.textContent = `Custom: ${{name}}`;
          if (opt.setAttribute) opt.setAttribute("data-custom", "1");
          presetSel.appendChild(opt);
        }}
      }};
      renderCustomPresetOptions();

      const getExcludedProviders = () => {{
        const excluded = new Set();
        for (const [c, cb] of providerChecks.entries()) {{
          if (cb && cb.checked === false) excluded.add(c);
        }}
        return excluded;
      }};

      const setExcludedProviders = (excludedList) => {{
        const exSet = new Set(excludedList || []);
        for (const [c, cb] of providerChecks.entries()) {{
          if (cb) cb.checked = !exSet.has(c);
        }}
      }};

      const hideModelByName = (modelName) => {{
        const existing = parseExcludeTerms(excludeInput ? excludeInput.value : "");
        if (!existing.includes(modelName.toLowerCase()) && excludeInput) {{
          const formatted = modelName.includes(",") ? `"${{modelName}}"` : modelName;
          excludeInput.value = excludeInput.value.trim()
            ? `${{excludeInput.value.trim()}}, ${{formatted}}`
            : formatted;
        }}
        clearCustomPresetIfSelected();
        redraw();
        if (lastClickedEl && lastClickedEl.replaceChildren) lastClickedEl.replaceChildren();
      }};

      const onModelClick = (datum, divId) => {{
        if (!datum || !datum.name) return;
        const modelName = datum.name;
        if (divId) {{
          pinnedByChart.set(divId, datum);
          const gd = document.getElementById(divId);
          if (gd && gd.__aaHoverState) {{
            gd.__aaActiveFamilyKey = datum.familyKey || null;
            applyFamilyHoverVisual(gd, gd.__aaHoverState, datum);
          }}
          setInspector(divId, datum, {{
            onHide: d => hideModelByName(d.name),
            onOnlyCreator: d => {{
              if (d.creator && creatorSel) creatorSel.value = d.creator;
              redraw();
            }},
            onSearchFamily: d => {{
              const searchEl = document.getElementById("search-filter");
              if (searchEl) {{
                const pv = parseEffortVariant(d.name);
                searchEl.value = pv.family || d.name;
              }}
              redraw();
            }},
            onUnpin: () => {{
              pinnedByChart.delete(divId);
              setInspector(divId, null);
              const gdUnpin = document.getElementById(divId);
              if (gdUnpin && gdUnpin.__aaHoverState) {{
                gdUnpin.__aaActiveFamilyKey = null;
                applyFamilyHoverVisual(gdUnpin, gdUnpin.__aaHoverState, null);
              }}
            }},
          }});
        }}
        if (lastClickedEl && lastClickedEl.replaceChildren && document.createElement) {{
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn-sm";
          btn.textContent = `Hide ${{modelName}}`;
          if (btn.addEventListener) {{
            btn.addEventListener("click", () => hideModelByName(modelName));
          }}
          lastClickedEl.replaceChildren(btn);
        }}
      }};

      if (tableBody && tableBody.addEventListener) {{
        tableBody.addEventListener("click", ev => {{
          let el = ev && ev.target;
          if (el && typeof el.closest === "function") {{
            el = el.closest("button[data-action]");
          }} else {{
            while (el && !(el.getAttribute && el.getAttribute("data-action"))) {{
              el = el.parentNode;
            }}
          }}
          if (!el || !el.getAttribute) return;
          const action = el.getAttribute("data-action");
          const modelName = el.getAttribute("data-name") || "";
          if (action === "search") {{
            const sEl = document.getElementById("search-filter");
            if (sEl) sEl.value = modelName;
            redraw("search");
            const costCard = document.getElementById("card-cost");
            if (costCard && typeof costCard.scrollIntoView === "function") {{
              costCard.scrollIntoView({{ behavior: "smooth", block: "start" }});
            }}
          }} else if (action === "hide" && modelName) {{
            hideModelByName(modelName);
          }}
        }});
      }}
      if (tableShowAllBtn && tableShowAllBtn.addEventListener) {{
        tableShowAllBtn.addEventListener("click", () => {{
          tableShowAll = true;
          renderModelTable(lastFilteredRows, false);
        }});
      }}

      const renderModelTable = (rows, resetPage = true) => {{
        lastFilteredRows = rows;
        if (resetPage) tableShowAll = false;
        if (tableCountEl) tableCountEl.textContent = ` (${{rows.length}} models)`;
        if (!tableBody || typeof tableBody.replaceChildren !== "function" || typeof document.createElement !== "function") return;
        const probe = document.createElement("tr");
        if (!probe || typeof probe.appendChild !== "function") return;
        const sorted = sortModelRows(rows, tableSortKey, tableSortDir);
        const visible = tableShowAll ? sorted : sorted.slice(0, TABLE_PAGE_SIZE);
        if (tableFooterEl) {{
          tableFooterEl.hidden = sorted.length <= TABLE_PAGE_SIZE || tableShowAll;
        }}
        if (tableShowAllBtn && sorted.length > TABLE_PAGE_SIZE && !tableShowAll) {{
          tableShowAllBtn.textContent = `Show all ${{sorted.length}} models (showing ${{visible.length}})`;
        }}
        const fragRows = visible.map(r => {{
          const tr = document.createElement("tr");
          const tdName = document.createElement("td");
          const nameBtn = document.createElement("button");
          nameBtn.type = "button";
          nameBtn.className = "table-model-link";
          nameBtn.textContent = r.name || "Unknown";
          if (nameBtn.setAttribute) {{
            nameBtn.setAttribute("data-action", "search");
            nameBtn.setAttribute("data-name", r.name || "");
          }}
          tdName.appendChild(nameBtn);
          tr.appendChild(tdName);

          const cells = [
            {{ val: r.creator || "n/a", num: false }},
            {{ val: r.release_date || "n/a", num: false }},
            {{ val: fmtClean(r.intelligence_index), num: true }},
            {{ val: r.cost_per_task === null || r.cost_per_task === undefined ? "n/a" : `$${{fmt(r.cost_per_task)}}`, num: true }},
            {{ val: r.blended_price_3_to_1 === null || r.blended_price_3_to_1 === undefined ? "n/a" : `$${{fmt(r.blended_price_3_to_1)}}`, num: true }},
            {{ val: fmtClean(r.output_tps, " tok/s"), num: true }},
            {{ val: fmt(r.ttfat_s, "s"), num: true }},
            ...(hasE2E ? [{{ val: formatDuration(r.e2e_s), num: true }}] : []),
            {{ val: formatTokensK(r.out_equiv_tokens_k), num: true }},
            {{ val: formatDuration(r.est_task_gen_s), num: true }},
            {{ val: r.cache_discount_pct === null || r.cache_discount_pct === undefined ? "n/a" : `${{Number(r.cache_discount_pct).toFixed(1)}}%`, num: true }},
          ];
          for (const c of cells) {{
            const td = document.createElement("td");
            if (c.num) td.className = "num";
            td.textContent = c.val;
            tr.appendChild(td);
          }}
          const tdAct = document.createElement("td");
          const hideBtn = document.createElement("button");
          hideBtn.type = "button";
          hideBtn.className = "inspector-btn";
          hideBtn.textContent = "Hide";
          if (hideBtn.setAttribute) {{
            hideBtn.setAttribute("data-action", "hide");
            hideBtn.setAttribute("data-name", r.name || "");
            hideBtn.setAttribute("aria-label", `Hide ${{r.name || "model"}}`);
          }}
          tdAct.appendChild(hideBtn);
          tr.appendChild(tdAct);
          return tr;
        }});
        if (typeof document.createDocumentFragment === "function") {{
          const frag = document.createDocumentFragment();
          for (const tr of fragRows) frag.appendChild(tr);
          tableBody.replaceChildren(frag);
        }} else {{
          tableBody.replaceChildren(...fragRows);
        }}
      }};

      const updateSortHeaders = () => {{
        if (!modelTableEl || !modelTableEl.querySelectorAll) return;
        for (const th of modelTableEl.querySelectorAll("th[data-sort]")) {{
          const base = th.getAttribute("data-label") || th.textContent.replace(/ [↑↓]$/, "");
          th.setAttribute("data-label", base);
          const key = th.getAttribute("data-sort");
          const isCurrent = key === tableSortKey;
          th.textContent = isCurrent ? `${{base}} ${{tableSortDir === "asc" ? "↑" : "↓"}}` : base;
          if (th.setAttribute) {{
            th.setAttribute("aria-sort", isCurrent ? (tableSortDir === "asc" ? "ascending" : "descending") : "none");
          }}
        }}
      }};

      if (modelTableEl && modelTableEl.querySelectorAll) {{
        const toggleSort = th => {{
          const key = th.getAttribute("data-sort");
          if (!key) return;
          if (tableSortKey === key) {{
            tableSortDir = tableSortDir === "asc" ? "desc" : "asc";
          }} else {{
            tableSortKey = key;
            tableSortDir = (key === "name" || key === "creator" || key === "release_date") ? "asc" : "desc";
          }}
          updateSortHeaders();
          renderModelTable(lastFilteredRows);
        }};
        for (const th of modelTableEl.querySelectorAll("th[data-sort]")) {{
          if (th.addEventListener) {{
            th.addEventListener("click", () => toggleSort(th));
            th.addEventListener("keydown", ev => {{
              if (ev.key === "Enter" || ev.key === " ") {{
                if (ev.preventDefault) ev.preventDefault();
                toggleSort(th);
              }}
            }});
          }}
        }}
      }}

      if (exportCsvBtn && exportCsvBtn.addEventListener) {{
        exportCsvBtn.addEventListener("click", () => {{
          const csv = buildFilteredCsv(sortModelRows(lastFilteredRows, tableSortKey, tableSortDir));
          if (typeof Blob === "undefined" || typeof URL === "undefined" || !URL.createObjectURL) return;
          const blob = new Blob([csv], {{ type: "text/csv;charset=utf-8;" }});
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = "aa-free-tier-models.csv";
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          URL.revokeObjectURL(url);
        }});
      }}

      const redraw = (scope = "all") => {{
        const creator = creatorSel.value;
        const minDate = document.getElementById("date-filter").value;
        const scale = document.getElementById("scale-filter").value;
        const includeZero = document.getElementById("zero-filter").checked;
        const labelMode = document.getElementById("label-mode").value;
        const colorMode = document.getElementById("color-mode").value || "speed";
        const search = document.getElementById("search-filter").value;
        const waitMetric = document.getElementById("wait-metric").value;
        const minII = Number(document.getElementById("min-ii-filter").value) || 0;
        const theme = document.getElementById("theme-toggle").value || "dark";
        const preset = presetSel ? (presetSel.value || "__NONE__") : "__NONE__";
        const excludeTerms = excludeInput ? (excludeInput.value || "") : "";
        const excludedProviders = getExcludedProviders();

        if (document.documentElement && document.documentElement.setAttribute) {{
          document.documentElement.setAttribute("data-theme", theme);
        }}
        const tokens = themeTokens(theme);
        const activePalette = tokens.isLight ? CREATOR_PALETTE_LIGHT : CREATOR_PALETTE_DARK;
        for (const item of providerItems) {{
          if (item.swatch && item.swatch.style && activePalette[item.creator]) {{
            item.swatch.style.backgroundColor = activePalette[item.creator];
          }}
        }}
        if (scope === "all" || cachedFiltered.length === 0) {{
          cachedFiltered = applyFiltersAndExclusions(PAYLOAD.rows, {{
            creator,
            minDate,
            minII,
            preset,
            excludedProviders,
            excludeTerms,
            customPresets,
          }});
        }}
        const filtered = cachedFiltered;

        if (scope === "all" || scope === "cost" || scope === "search") {{
          const hiddenCount = PAYLOAD.rows.length - filtered.length;
          const hasExclusions = excludedProviders.size > 0 || parseExcludeTerms(excludeTerms).length > 0 || preset !== "__NONE__";
          if (toggleExclBtn) {{
            toggleExclBtn.textContent = hasExclusions && hiddenCount > 0
              ? `Filter Providers / Models (${{hiddenCount}} hidden)`
              : "Filter Providers / Models";
          }}

          const chart1Plottable = filtered.filter(r =>
            r.cost_per_task !== null &&
            r.intelligence_index !== null &&
            (includeZero ? r.cost_per_task >= 0 : r.cost_per_task > 0)
          ).length;
          const summaryEl = document.getElementById("summary-meta");
          summaryEl.textContent =
            `II v${{PAYLOAD.intelligence_index_version}} · ${{chart1Plottable}} plotted (Chart 1) · synced ${{formatSyncTime(PAYLOAD.synced_at)}}`;
          summaryEl.title = String(PAYLOAD.synced_at || "");
          if (modelCountBadge) {{
            modelCountBadge.textContent = `${{filtered.length}}/${{PAYLOAD.rows.length}} models · ${{chart1Plottable}} plotted`;
            modelCountBadge.title = `${{chart1Plottable}} of ${{filtered.length}} filtered models have Cost/Task + II data for Chart 1`;
          }}
          if (deletePresetBtn) {{
            deletePresetBtn.disabled = !(preset && preset.startsWith("custom:"));
          }}
          const hasCreatorPreset = preset === "big3" || preset === "top_labs" || preset === "challengers";
          for (const item of providerItems) {{
            const masked = hasCreatorPreset && !isCreatorAllowedByPreset(item.creator, preset);
            if (item.lbl && item.lbl.classList && item.lbl.classList.toggle) {{
              item.lbl.classList.toggle("is-preset-masked", masked);
            }}
          }}
          if (creatorOverrideNote) {{
            if (creator !== "__ALL__" && excludedProviders.has(creator)) {{
              creatorOverrideNote.textContent = `Note: "${{creator}}" is unchecked in Providers below.`;
              creatorOverrideNote.hidden = false;
            }} else if (hasCreatorPreset) {{
              creatorOverrideNote.textContent = `Preset "${{PRESET_LABELS[preset] || preset}}" active — only matching labs shown.`;
              creatorOverrideNote.hidden = false;
            }} else {{
              creatorOverrideNote.textContent = "";
              creatorOverrideNote.hidden = true;
            }}
          }}
        }}
        if ((scope === "all" || scope === "search") && activeFiltersBar && activeFiltersBar.replaceChildren && document.createElement) {{
          const chips = [];
          const addChip = (label, onRemove) => {{
            const chip = document.createElement("button");
            chip.type = "button";
            chip.className = "filter-chip";
            chip.textContent = `× ${{label}}`;
            if (chip.addEventListener) chip.addEventListener("click", onRemove);
            chips.push(chip);
          }};
          if (creator !== "__ALL__") addChip(`Creator: ${{creator}}`, () => {{ creatorSel.value = "__ALL__"; redraw("all"); }});
          if (minII > 0) addChip(`Min II: ${{minII}}+`, () => {{ document.getElementById("min-ii-filter").value = "0"; redraw("all"); }});
          if (minDate) addChip(`Released >= ${{minDate}}`, () => {{ document.getElementById("date-filter").value = ""; redraw("all"); }});
          if (search.trim()) addChip(`Search: ${{search.trim()}}`, () => {{ document.getElementById("search-filter").value = ""; redraw("search"); }});
          if (preset !== "__NONE__") {{
            const presetLabel = preset.startsWith("custom:") ? preset.slice(7) : (PRESET_LABELS[preset] || preset);
            addChip(`Preset: ${{presetLabel}}`, () => {{
              if (presetSel) presetSel.value = "__NONE__";
              if (activeCustomPreset) {{ setExcludedProviders([]); if (excludeInput) excludeInput.value = ""; activeCustomPreset = null; }}
              redraw("all");
            }});
          }}
          if (excludedProviders.size > 0) addChip(`Excluded providers (${{excludedProviders.size}})`, () => {{ clearCustomPresetIfSelected(); setExcludedProviders([]); redraw("all"); }});
          for (const term of parseExcludeTerms(excludeTerms)) {{
            addChip(`Hidden: ${{term}}`, () => {{
              clearCustomPresetIfSelected();
              if (excludeInput) excludeInput.value = removeExcludeTerm(excludeInput.value, term);
              redraw("all");
            }});
          }}
          activeFiltersBar.replaceChildren(...chips);
          activeFiltersBar.hidden = chips.length === 0;
        }}

        const showFamilyLines = document.getElementById("show-family-lines").checked;
        const paretoEl = document.getElementById("pareto-only");
        const paretoOnly = Boolean(paretoEl && paretoEl.type === "checkbox" && paretoEl.checked);
        const tradeOpts = {{ search, labelMode, colorMode, waitMetric, tokens, onModelClick, showFamilyLines, paretoOnly }};
        if (typeof history !== "undefined" && typeof history.replaceState === "function" && typeof location !== "undefined") {{
          const nextHash = serializeFilterState({{
            creator, minDate, minII, search, scale, zero: includeZero, wait: waitMetric,
            color: colorMode, labels: labelMode, lines: showFamilyLines, pareto: paretoOnly,
            preset, theme, exclude: excludeTerms, exclProv: [...excludedProviders],
          }});
          if (nextHash !== location.hash) {{
            history.replaceState(null, "", nextHash || `${{location.pathname}}${{location.search}}`);
          }}
        }}
        const waitMeta = WAIT_METRICS[waitMetric] || WAIT_METRICS.e2e_s;
        const colorSuffix = colorMode === "creator" ? "Creator" : (colorMode === "time" ? waitMeta.short : "Output Speed");
        const waitColorSuffix = colorMode === "time" ? "Cost/Task" : colorSuffix;
        if (scope === "all" || scope === "cost" || scope === "tradeoff" || scope === "search" || (scope === "wait" && colorMode === "time")) {{
          renderTradeoff("chart-cost", "note-cost", filtered, "cost_per_task", "Cost per Task (USD)", `Intelligence Index vs. Cost per Task vs. ${{colorSuffix}}`, scale, includeZero, true, tradeOpts);
          renderTradeoff("chart-blended", "note-blended", filtered, "blended_price_3_to_1", "Blended 3:1 Price ($ / 1M tokens)", `Intelligence Index vs. Blended 3:1 Price vs. ${{colorSuffix}}`, scale, includeZero, true, tradeOpts);
        }}
        if (scope === "all" || scope === "cost" || scope === "wait" || scope === "tradeoff" || scope === "search") {{
          renderCostTimeChart("chart-cost-time", "note-cost-time", filtered, waitMetric, scale, includeZero, tradeOpts);
        }}
        if (scope === "all" || scope === "wait" || scope === "tradeoff" || scope === "search") {{
          const waitTitle = `Intelligence Index vs. ${{waitMeta.title}} vs. ${{waitColorSuffix}}`;
          renderTradeoff("chart-wait", "note-wait", filtered, waitMetric, waitMeta.label, waitTitle, scale, includeZero, false, {{ ...tradeOpts, customNote: waitMeta.note }});
        }}
        if (scope === "all" || scope === "search") {{
          renderTimeline(filtered, tokens, onModelClick, {{ search }});
        }}
        if (scope === "all") {{
          renderCapabilities(filtered, tokens);
          renderLatencyAndCache(filtered, tokens);
          renderModelTable(filtered);
          pinnedByChart.clear();
          for (const id of ["chart-cost", "chart-cost-time", "chart-wait", "chart-blended", "chart-timeline"]) {{
            setInspector(id, null);
          }}
        }}
      }};

      const scopeByControl = {{
        "wait-metric": "wait",
        "zero-filter": "cost",
        "scale-filter": "tradeoff",
        "label-mode": "tradeoff",
        "color-mode": "tradeoff",
        "show-family-lines": "tradeoff",
        "pareto-only": "tradeoff",
      }};
      for (const id of ["creator-filter", "date-filter", "scale-filter", "zero-filter", "color-mode", "label-mode", "wait-metric", "min-ii-filter", "theme-toggle", "show-family-lines", "pareto-only"]) {{
        const ctrlEl = document.getElementById(id);
        if (ctrlEl && ctrlEl.addEventListener) {{
          ctrlEl.addEventListener("change", () => {{
            if (id === "theme-toggle" && themeSel) saveTheme(themeSel.value || "dark");
            redraw(scopeByControl[id] || "all");
          }});
        }}
      }}
      if (presetSel && presetSel.addEventListener) {{
        presetSel.addEventListener("change", () => {{
          const val = presetSel.value || "__NONE__";
          if (val.startsWith("custom:") && customPresets[val.slice(7)]) {{
            const def = customPresets[val.slice(7)];
            setExcludedProviders(def.excludedProviders || []);
            if (excludeInput) excludeInput.value = def.excludeTerms || "";
            activeCustomPreset = val;
          }} else if (activeCustomPreset) {{
            setExcludedProviders([]);
            if (excludeInput) excludeInput.value = "";
            activeCustomPreset = null;
          }}
          redraw();
        }});
      }}
      if (toggleExclBtn && toggleExclBtn.addEventListener) {{
        toggleExclBtn.addEventListener("click", () => {{
          if (exclPanel) {{
            exclPanel.hidden = !exclPanel.hidden;
            if (toggleExclBtn.setAttribute) toggleExclBtn.setAttribute("aria-expanded", String(!exclPanel.hidden));
          }}
        }});
      }}
      const provAllBtn = document.getElementById("providers-all");
      if (provAllBtn && provAllBtn.addEventListener) {{
        provAllBtn.addEventListener("click", () => {{ clearCustomPresetIfSelected(); setExcludedProviders([]); redraw(); }});
      }}
      const provNoneBtn = document.getElementById("providers-none");
      if (provNoneBtn && provNoneBtn.addEventListener) {{
        provNoneBtn.addEventListener("click", () => {{ clearCustomPresetIfSelected(); setExcludedProviders(creators); redraw(); }});
      }}
      if (excludeInput && excludeInput.addEventListener) {{
        excludeInput.addEventListener("input", debounceIfBrowser(() => {{ clearCustomPresetIfSelected(); redraw("all"); }}, 150));
      }}
      if (savePresetBtn && savePresetBtn.addEventListener) {{
        savePresetBtn.addEventListener("click", () => {{
          const name = (savePresetName ? savePresetName.value : "").trim();
          if (!name) return;
          customPresets[name] = {{
            excludedProviders: [...getExcludedProviders()],
            excludeTerms: excludeInput ? excludeInput.value : "",
          }};
          saveCustomPresets(customPresets);
          renderCustomPresetOptions();
          if (presetSel) presetSel.value = `custom:${{name}}`;
          activeCustomPreset = `custom:${{name}}`;
          if (savePresetName) savePresetName.value = "";
          redraw();
        }});
      }}
      if (deletePresetBtn && deletePresetBtn.addEventListener) {{
        deletePresetBtn.addEventListener("click", () => {{
          const val = presetSel ? presetSel.value : "";
          if (!val || !val.startsWith("custom:")) return;
          delete customPresets[val.slice(7)];
          saveCustomPresets(customPresets);
          renderCustomPresetOptions();
          if (presetSel) presetSel.value = "__NONE__";
          if (activeCustomPreset === val) {{
            setExcludedProviders([]);
            if (excludeInput) excludeInput.value = "";
            activeCustomPreset = null;
          }}
          redraw();
        }});
      }}
      document.getElementById("search-filter").addEventListener("input", debounceIfBrowser(() => redraw("search"), 150));
      if (typeof document.addEventListener === "function") {{
        document.addEventListener("keydown", ev => {{
          if (ev.key === "/") {{
            const tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : "";
            if (tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") {{
              if (ev.preventDefault) ev.preventDefault();
              const sEl = document.getElementById("search-filter");
              if (sEl && typeof sEl.focus === "function") sEl.focus();
            }}
          }} else if (ev.key === "Escape") {{
            pinnedByChart.clear();
            for (const id of ["chart-cost", "chart-cost-time", "chart-wait", "chart-blended", "chart-timeline"]) {{
              setInspector(id, null);
              const gdEsc = document.getElementById(id);
              if (gdEsc && gdEsc.__aaHoverState) {{
                gdEsc.__aaActiveFamilyKey = null;
                applyFamilyHoverVisual(gdEsc, gdEsc.__aaHoverState, null);
              }}
            }}
          }}
        }});
      }}
      document.getElementById("reset-filters").addEventListener("click", () => {{
        creatorSel.value = "__ALL__";
        document.getElementById("date-filter").value = "";
        document.getElementById("scale-filter").value = "log";
        document.getElementById("zero-filter").checked = true;
        document.getElementById("color-mode").value = "speed";
        document.getElementById("label-mode").value = "auto";
        document.getElementById("search-filter").value = "";
        document.getElementById("wait-metric").value = defaultWaitMetric;
        document.getElementById("min-ii-filter").value = "0";
        document.getElementById("theme-toggle").value = "dark";
        saveTheme("dark");
        document.getElementById("show-family-lines").checked = false;
        const pResetEl = document.getElementById("pareto-only");
        if (pResetEl) pResetEl.checked = false;
        if (presetSel) presetSel.value = "__NONE__";
        activeCustomPreset = null;
        if (excludeInput) excludeInput.value = "";
        if (provSearchInput) {{
          provSearchInput.value = "";
          for (const item of providerItems) item.lbl.hidden = false;
        }}
        if (savePresetName) savePresetName.value = "";
        setExcludedProviders([]);
        tableSortKey = "intelligence_index";
        tableSortDir = "desc";
        updateSortHeaders();
        if (lastClickedEl) lastClickedEl.textContent = "";
        redraw();
      }});
      if (typeof IntersectionObserver === "function" && typeof document.querySelectorAll === "function") {{
        const navLinks = [...document.querySelectorAll(".jump-nav a[href^='#']")];
        const linkById = new Map(navLinks.map(a => [a.getAttribute("href").slice(1), a]));
        const observer = new IntersectionObserver(entries => {{
          for (const entry of entries) {{
            if (!entry.isIntersecting) continue;
            const activeId = entry.target && entry.target.id;
            for (const [id, link] of linkById.entries()) {{
              const on = id === activeId;
              if (link.classList) link.classList.toggle("is-active", on);
              if (link.setAttribute) link.setAttribute("aria-current", on ? "true" : "false");
            }}
          }}
        }}, {{ rootMargin: "-20% 0px -65% 0px" }});
        for (const id of linkById.keys()) {{
          const sec = document.getElementById(id);
          if (sec) observer.observe(sec);
        }}
      }}
      const applyFilterStateFromHash = (hashStr, resetDefaults = false) => {{
        const hs = parseFilterStateHash(hashStr);
        if (resetDefaults) {{
          creatorSel.value = "__ALL__";
          document.getElementById("date-filter").value = "";
          document.getElementById("min-ii-filter").value = "0";
          document.getElementById("search-filter").value = "";
          document.getElementById("scale-filter").value = "log";
          document.getElementById("zero-filter").checked = true;
          document.getElementById("wait-metric").value = defaultWaitMetric;
          document.getElementById("color-mode").value = "speed";
          document.getElementById("label-mode").value = "auto";
          document.getElementById("show-family-lines").checked = false;
          const pDefEl = document.getElementById("pareto-only");
          if (pDefEl) pDefEl.checked = false;
          if (presetSel) presetSel.value = "__NONE__";
          activeCustomPreset = null;
          if (excludeInput) excludeInput.value = "";
          if (themeSel) themeSel.value = loadSavedTheme() || "dark";
          setExcludedProviders([]);
        }}
        if (hs.creator && creators.includes(hs.creator)) creatorSel.value = hs.creator;
        if (hs.minDate) document.getElementById("date-filter").value = hs.minDate;
        if (hs.minII) document.getElementById("min-ii-filter").value = hs.minII;
        if (hs.search) document.getElementById("search-filter").value = hs.search;
        if (hs.scale === "log" || hs.scale === "linear") document.getElementById("scale-filter").value = hs.scale;
        if (typeof hs.zero === "boolean") document.getElementById("zero-filter").checked = hs.zero;
        if (hs.wait === "e2e_s" || hs.wait === "est_task_gen_s" || hs.wait === "ttfat_s" || hs.wait === "est_500_tok_s") document.getElementById("wait-metric").value = hs.wait;
        if (hs.color === "speed" || hs.color === "time" || hs.color === "creator") document.getElementById("color-mode").value = hs.color;
        if (hs.labels === "auto" || hs.labels === "pareto" || hs.labels === "off") document.getElementById("label-mode").value = hs.labels;
        if (typeof hs.lines === "boolean") document.getElementById("show-family-lines").checked = hs.lines;
        const pInitEl = document.getElementById("pareto-only");
        if (pInitEl && typeof hs.pareto === "boolean") pInitEl.checked = hs.pareto;
        if (hs.preset && presetSel) presetSel.value = hs.preset;
        if ((hs.theme === "light" || hs.theme === "dark") && themeSel) themeSel.value = hs.theme;
        if (hs.exclude && excludeInput) excludeInput.value = hs.exclude;
        if (Array.isArray(hs.exclProv) && hs.exclProv.length > 0) setExcludedProviders(hs.exclProv);
        return hs.wait || null;
      }};
      let explicitWait = null;
      if (typeof location !== "undefined" && location.hash) {{
        explicitWait = applyFilterStateFromHash(location.hash, false);
      }}
      if (typeof window !== "undefined" && typeof window.addEventListener === "function") {{
        window.addEventListener("hashchange", () => {{
          applyFilterStateFromHash(typeof location !== "undefined" ? location.hash : "", true);
          redraw();
        }});
      }}
      if (!explicitWait && waitSel && waitSel.value === "e2e_s") waitSel.value = defaultWaitMetric;
      redraw();
    }}
    init();
  </script>
</body>
</html>
"""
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
    payload = json.loads(in_path.read_text(encoding="utf-8"))
    out_path = render_html(payload)
    print(f"Generated {out_path} ({len(payload.get('data') or [])} models)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
