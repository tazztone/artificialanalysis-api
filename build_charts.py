#!/usr/bin/env python3
"""Build interactive Plotly HTML charts from cached Artificial Analysis free-tier data."""

from __future__ import annotations

import html
import json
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


def render_html(payload: dict, out_path: Path = Path("dist/charts.html")) -> Path:
    """Render self-contained interactive Plotly HTML dashboard from cached payload."""
    rows = extract_chart_rows(payload.get("data", []))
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

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Artificial Analysis Free-Tier Charts (II v{title_ver})</title>
  <script src="{PLOTLY_CDN}"></script>
  <style>
    :root {{ --bg:#0f172a; --card:#1e293b; --text:#e2e8f0; --muted:#94a3b8; --border:#334155; --accent:#38bdf8; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; font-family: system-ui, -apple-system, sans-serif; background:var(--bg); color:var(--text); }}
    header {{ padding:16px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between; }}
    h1 {{ margin:0; font-size:1.15rem; }}
    .meta {{ font-size:0.85rem; color:var(--muted); }}
    .controls {{ position:sticky; top:0; z-index:10; background:rgba(15,23,42,0.95); backdrop-filter:blur(6px); padding:10px 24px; border-bottom:1px solid var(--border); display:flex; flex-wrap:wrap; gap:14px; align-items:center; font-size:0.85rem; }}
    .controls label {{ display:flex; align-items:center; gap:6px; }}
    select, input[type="date"], input[type="search"] {{ background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:4px 8px; }}
    main {{ padding:20px 24px; display:grid; grid-template-columns:1fr; gap:20px; max-width:1400px; margin:0 auto; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; }}
    .card-note {{ font-size:0.8rem; color:var(--muted); margin:4px 0 8px; }}
    .chart {{ width:100%; height:480px; }}
    footer {{ padding:16px 24px 28px; text-align:center; font-size:0.85rem; color:var(--muted); border-top:1px solid var(--border); }}
    a {{ color:var(--accent); }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Artificial Analysis — Free-Tier Model Explorer</h1>
      <div class="meta" id="summary-meta">II v{title_ver} · synced {synced_str}</div>
    </div>
  </header>
  <section class="controls">
    <label>Creator:
      <select id="creator-filter"><option value="__ALL__">All Creators</option></select>
    </label>
    <label>Released from:
      <input id="date-filter" type="date" />
    </label>
    <label>X Scale:
      <select id="scale-filter">
        <option value="log" selected>Log</option>
        <option value="linear">Linear</option>
      </select>
    </label>
    <label>Search:
      <input id="search-filter" type="search" placeholder="Model or creator..." />
    </label>
    <label>Wait metric:
      <select id="wait-metric">
        <option value="ttfat_s" selected>TTFAT (s)</option>
        <option value="est_500_tok_s">Est. 500-tok (s)</option>
      </select>
    </label>
    <label><input id="zero-filter" type="checkbox" checked /> Include $0 models (cost charts)</label>
    <label><input id="pareto-labels" type="checkbox" checked /> Pareto labels</label>
    <button id="reset-filters" type="button" style="background:#334155;color:#e2e8f0;border:0;border-radius:6px;padding:5px 10px;cursor:pointer;">Reset</button>
  </section>
  <main>
    <section class="card">
      <div id="note-cost" class="card-note"></div>
      <div id="chart-cost" class="chart"></div>
    </section>
    <section class="card">
      <div id="note-wait" class="card-note">Free-tier proxy for task wall time: Time to First Answer Token (TTFAT) vs. Intelligence vs. Output Speed.</div>
      <div id="chart-wait" class="chart"></div>
    </section>
    <section class="card">
      <div id="note-blended" class="card-note"></div>
      <div id="chart-blended" class="chart"></div>
    </section>
    <section class="card">
      <div class="card-note">Top 25 models by average capability score across Artificial Analysis's 6 Capability Indexes.</div>
      <div id="chart-capabilities" class="chart" style="height:620px;"></div>
    </section>
    <section class="card">
      <div class="card-note">Release date vs. Intelligence Index with cumulative Intelligence frontier.</div>
      <div id="chart-timeline" class="chart"></div>
    </section>
    <section class="card">
      <div class="card-note">Top: Thinking wait (TTFT to TTFAT, top 15 slowest wait). Bottom: Prompt-cache discount % (top 15 with input &gt; $0).</div>
      <div id="chart-latency-cache" class="chart" style="height:820px;"></div>
    </section>
  </main>
  <footer>
    Data sourced from <a href="https://artificialanalysis.ai/" target="_blank" rel="noopener noreferrer">Artificial Analysis</a>
    (Free tier API v2 · Intelligence Index v{title_ver} · Synced {synced_str}).
  </footer>
  <script id="aa-data" type="application/json">{safe_json}</script>
  <script>
    const PAYLOAD = JSON.parse(document.getElementById("aa-data").textContent);
    const GRID_COLOR = "rgba(148,163,184,0.16)";
    const BASE_LAYOUT = {{
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "#0f172a",
      font: {{ color: "#e2e8f0" }},
      margin: {{ l: 64, r: 28, t: 84, b: 56 }},
      hovermode: "closest",
    }};
    function titleObj(text) {{
      return {{ text, x: 0, y: 0.96, xanchor: "left", yanchor: "top" }};
    }}

    function paretoFrontier(points, xKey, yKey) {{
      const valid = points
        .filter(p => p[xKey] !== null && p[yKey] !== null && p[xKey] >= 0)
        .sort((a, b) => (a[xKey] - b[xKey]) || (b[yKey] - a[yKey]));
      const out = [];
      let bestY = -Infinity;
      for (const p of valid) {{
        if (p[yKey] > bestY) {{ out.push(p); bestY = p[yKey]; }}
      }}
      return out;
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
      const nameCounts = {{}};
      for (const r of rows) nameCounts[r.name] = (nameCounts[r.name] || 0) + 1;
      const baseLabels = rows.map(r => (nameCounts[r.name] > 1 ? `${{r.name}} (${{r.creator}})` : r.name));
      const baseCounts = {{}};
      for (const lbl of baseLabels) baseCounts[lbl] = (baseCounts[lbl] || 0) + 1;
      const out = new Map();
      rows.forEach((r, i) => {{
        const lbl = baseCounts[baseLabels[i]] > 1 ? `${{baseLabels[i]}} [${{r.id}}]` : baseLabels[i];
        out.set(r.id, lbl);
      }});
      return out;
    }}

    function fmt(v, unit = "") {{
      return v === null || v === undefined ? "n/a" : `${{Number(v).toFixed(Math.abs(v) < 1 ? 4 : 2)}}${{unit}}`;
    }}

    function hoverText(r) {{
      return `<b>${{escHtml(r.name)}}</b> (${{escHtml(r.creator)}})<br>Released: ${{escHtml(r.release_date || "n/a")}}<br>Intelligence: ${{fmt(r.intelligence_index)}}<br>Cost/Task: $${{fmt(r.cost_per_task)}}<br>Blended 3:1: $${{fmt(r.blended_price_3_to_1)}}/1M<br>Speed: ${{fmt(r.output_tps, " tok/s")}}<br>TTFAT: ${{fmt(r.ttfat_s, "s")}} (TTFT ${{fmt(r.ttft_s, "s")}})`;
    }}

    function renderTradeoff(divId, noteId, rows, xKey, xLabel, title, scale, includeZero, isCostChart = true, opts = {{}}) {{
      const search = (opts.search || "").trim().toLowerCase();
      const showParetoLabels = opts.paretoLabels !== false;
      const customNote = opts.customNote || null;
      const matches = r => !search || r.name.toLowerCase().includes(search) || r.creator.toLowerCase().includes(search);
      const pointOpacity = list => search ? list.map(r => matches(r) ? 0.95 : 0.16) : 0.86;

      const withMetrics = rows.filter(r => r[xKey] !== null && r[xKey] !== undefined && r.intelligence_index !== null && r[xKey] >= 0);
      const posRows = withMetrics.filter(r => r[xKey] > 0);
      const zeroRows = isCostChart && includeZero ? withMetrics.filter(r => r[xKey] === 0) : [];
      const candidateRows = isCostChart ? (includeZero ? withMetrics : posRows) : (scale === "log" ? posRows : withMetrics);
      const frontier = paretoFrontier(candidateRows, xKey, "intelligence_index");
      const logFloor = posRows.length > 0 ? Math.min(...posRows.map(r => r[xKey])) * 0.35 : 0.0001;
      const plotX = r => (scale === "log" && r[xKey] === 0) ? logFloor : r[xKey];
      const mainRows = isCostChart ? posRows : candidateRows;
      const speedRows = mainRows.filter(r => r.output_tps !== null && r.output_tps !== undefined);
      const noSpeedRows = mainRows.filter(r => r.output_tps === null || r.output_tps === undefined);

      if (noteId) {{
        const noteEl = document.getElementById(noteId);
        if (customNote) {{
          noteEl.textContent = customNote;
        }} else if (zeroRows.length > 0 && scale === "log") {{
          noteEl.textContent = `${{mainRows.length}} paid + ${{zeroRows.length}} $0 models (plotted at left-edge log floor); ${{frontier.length}} on Pareto frontier.`;
        }} else {{
          noteEl.textContent = `${{mainRows.length + zeroRows.length}} models plotted (${{frontier.length}} on Pareto frontier).`;
        }}
      }}

      const traces = [
        {{
          type: "scatter",
          mode: "markers",
          name: "Models",
          x: speedRows.map(r => r[xKey]),
          y: speedRows.map(r => r.intelligence_index),
          text: speedRows.map(hoverText),
          hovertemplate: "%{{text}}<extra></extra>",
          marker: {{
            size: 10,
            opacity: pointOpacity(speedRows),
            color: speedRows.map(r => r.output_tps),
            colorscale: "Plasma",
            showscale: true,
            colorbar: {{ title: "tok/s" }},
            line: {{ width: 1, color: "rgba(226, 232, 240, 0.45)" }},
          }},
        }},
      ];
      if (noSpeedRows.length > 0) {{
        traces.push({{
          type: "scatter",
          mode: "markers",
          name: "No speed data",
          x: noSpeedRows.map(r => r[xKey]),
          y: noSpeedRows.map(r => r.intelligence_index),
          text: noSpeedRows.map(hoverText),
          hovertemplate: "%{{text}}<extra></extra>",
          marker: {{
            size: 10,
            symbol: "circle-open",
            color: "#94a3b8",
            opacity: pointOpacity(noSpeedRows),
            line: {{ width: 1.5, color: "#94a3b8" }},
          }},
        }});
      }}
      if (zeroRows.length > 0) {{
        traces.push({{
          type: "scatter",
          mode: "markers",
          name: scale === "log" ? "$0 Models (log floor)" : "$0 Models",
          x: zeroRows.map(plotX),
          y: zeroRows.map(r => r.intelligence_index),
          text: zeroRows.map(hoverText),
          hovertemplate: "%{{text}}<extra></extra>",
          marker: {{
            size: 11,
            symbol: "diamond",
            color: "#22d3ee",
            opacity: pointOpacity(zeroRows),
            line: {{ width: 1, color: "#0f172a" }},
          }},
        }});
      }}
      traces.push({{
        type: "scatter",
        mode: showParetoLabels ? "lines+markers+text" : "lines+markers",
        name: "Pareto Frontier",
        x: frontier.map(plotX),
        y: frontier.map(r => r.intelligence_index),
        text: showParetoLabels ? frontier.map(r => r.name) : frontier.map(r => `<b>Pareto:</b> ${{escHtml(r.name)}}`),
        textposition: showParetoLabels ? frontier.map((_, i) => (i % 2 === 0 ? "top center" : "bottom center")) : undefined,
        textfont: showParetoLabels ? {{ size: 10, color: "#fdba74" }} : undefined,
        hovertext: frontier.map(r => `<b>Pareto:</b> ${{escHtml(r.name)}}`),
        hovertemplate: "%{{hovertext}}<extra></extra>",
        line: {{ color: "#f97316", width: 2, dash: "dash" }},
        marker: {{ size: 7, color: "#f97316" }},
      }});
      const xaxisCfg = {{ title: xLabel, type: scale, gridcolor: GRID_COLOR }};
      if (scale === "log") {{
        xaxisCfg.dtick = 1;
        if (isCostChart) xaxisCfg.tickprefix = "$";
        else xaxisCfg.ticksuffix = "s";
      }}
      Plotly.newPlot(divId, traces, {{
        ...BASE_LAYOUT,
        title: titleObj(title),
        xaxis: xaxisCfg,
        yaxis: {{ title: "Intelligence Index", gridcolor: GRID_COLOR }},
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
      }}, {{ responsive: true }});
    }}

    function renderCapabilities(rows) {{
      const caps = PAYLOAD.capabilities;
      const scored = rows
        .map(r => {{
          const vals = caps.map(c => r[c.key]).filter(v => v !== null);
          return {{ row: r, count: vals.length, avg: vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : -1 }};
        }})
        .filter(x => x.count > 0)
        .sort((a, b) => b.avg - a.avg)
        .slice(0, 25)
        .reverse();
      const capLabels = uniqueLabelMap(scored.map(s => s.row));
      Plotly.newPlot("chart-capabilities", [{{
        type: "heatmap",
        x: caps.map(c => c.label),
        y: scored.map(s => capLabels.get(s.row.id)),
        z: scored.map(s => caps.map(c => s.row[c.key])),
        colorscale: "YlGnBu",
        hoverongaps: false,
      }}], {{
        ...BASE_LAYOUT,
        title: titleObj("6-Domain Capability Indexes (Top 25 Models)"),
        margin: {{ l: 24, r: 28, t: 84, b: 80 }},
        yaxis: {{ automargin: true }},
      }}, {{ responsive: true }});
    }}

    function renderTimeline(rows) {{
      const valid = rows
        .filter(r => r.release_date && r.intelligence_index !== null)
        .sort((a, b) => a.release_date.localeCompare(b.release_date) || (a.intelligence_index - b.intelligence_index) || a.name.localeCompare(b.name));
      const counts = {{}};
      for (const r of valid) counts[r.creator] = (counts[r.creator] || 0) + 1;
      const topCreators = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 7).map(x => x[0]);
      const byGroup = {{}};
      for (const r of valid) {{
        const grp = topCreators.includes(r.creator) ? r.creator : "Other";
        (byGroup[grp] = byGroup[grp] || []).push(r);
      }}
      const traces = Object.entries(byGroup).map(([grp, items]) => ({{
        type: "scatter",
        mode: "markers",
        name: grp,
        x: items.map(r => r.release_date),
        y: items.map(r => r.intelligence_index),
        text: items.map(hoverText),
        hovertemplate: "%{{text}}<extra></extra>",
        marker: {{ size: 9 }},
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
        line: {{ shape: "hv", color: "#f97316", width: 2 }},
      }});
      Plotly.newPlot("chart-timeline", traces, {{
        ...BASE_LAYOUT,
        title: titleObj("Intelligence Frontier Over Time"),
        xaxis: {{ title: "Release Date", gridcolor: GRID_COLOR }},
        yaxis: {{ title: "Intelligence Index", gridcolor: GRID_COLOR }},
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
      }}, {{ responsive: true }});
    }}

    function renderLatencyAndCache(rows) {{
      const waitTop = rows
        .filter(r => r.ttft_s !== null && r.thinking_wait_s !== null && r.thinking_wait_s > 0)
        .sort((a, b) => (b.thinking_wait_s - a.thinking_wait_s) || (b.ttfat_s - a.ttfat_s))
        .slice(0, 15)
        .reverse();
      const cacheTop = rows
        .filter(r => r.cache_discount_pct !== null && r.price_1m_input > 0)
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
          y: waitTop.map(r => waitLabels.get(r.id)),
          marker: {{ color: "#38bdf8" }},
          xaxis: "x",
          yaxis: "y",
        }},
        {{
          type: "bar",
          orientation: "h",
          name: "Thinking Wait (TTFAT - TTFT, s)",
          x: waitTop.map(r => r.thinking_wait_s),
          y: waitTop.map(r => waitLabels.get(r.id)),
          marker: {{ color: "#f59e0b" }},
          xaxis: "x",
          yaxis: "y",
        }},
        {{
          type: "bar",
          orientation: "h",
          name: "Cache Discount %",
          x: cacheTop.map(r => r.cache_discount_pct),
          y: cacheTop.map(r => cacheLabels.get(r.id)),
          marker: {{ color: "#34d399" }},
          xaxis: "x2",
          yaxis: "y2",
        }},
      ];
      Plotly.newPlot("chart-latency-cache", traces, {{
        ...BASE_LAYOUT,
        barmode: "stack",
        title: titleObj("Thinking Wait Breakdown (Top 15 Thinking Wait) & Prompt-Cache Discount %"),
        margin: {{ l: 24, r: 28, t: 88, b: 52 }},
        xaxis: {{ domain: [0, 1], anchor: "y", title: "Seconds", gridcolor: GRID_COLOR }},
        yaxis: {{ domain: [0.56, 1], anchor: "x", automargin: true }},
        xaxis2: {{ domain: [0, 1], anchor: "y2", title: "Cache Discount (%)", gridcolor: GRID_COLOR }},
        yaxis2: {{ domain: [0, 0.42], anchor: "x2", automargin: true }},
        legend: {{ orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" }},
      }}, {{ responsive: true }});
    }}

    function init() {{
      const creatorSel = document.getElementById("creator-filter");
      const creators = [...new Set(PAYLOAD.rows.map(r => r.creator))].sort();
      for (const c of creators) {{
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        creatorSel.appendChild(opt);
      }}

      const redraw = () => {{
        const creator = creatorSel.value;
        const minDate = document.getElementById("date-filter").value;
        const scale = document.getElementById("scale-filter").value;
        const includeZero = document.getElementById("zero-filter").checked;
        const paretoLabels = document.getElementById("pareto-labels").checked;
        const search = document.getElementById("search-filter").value;
        const waitMetric = document.getElementById("wait-metric").value;
        const filtered = PAYLOAD.rows
          .filter(r => {{
            if (creator !== "__ALL__" && r.creator !== creator) return false;
            if (minDate && (!r.release_date || r.release_date < minDate)) return false;
            return true;
          }})
          .map(r => ({{
            ...r,
            est_500_tok_s: (r.ttfat_s !== null && r.output_tps !== null && r.output_tps > 0)
              ? (r.ttfat_s + 500 / r.output_tps)
              : null,
          }}));
        const chart1Plottable = filtered.filter(r =>
          r.cost_per_task !== null &&
          r.intelligence_index !== null &&
          (includeZero ? r.cost_per_task >= 0 : r.cost_per_task > 0)
        ).length;
        document.getElementById("summary-meta").textContent =
          `II v${{PAYLOAD.intelligence_index_version}} · ${{chart1Plottable}} plotted (Chart 1) · ${{filtered.length}}/${{PAYLOAD.rows.length}} models · synced ${{PAYLOAD.synced_at}}`;

        const tradeOpts = {{ search, paretoLabels }};
        renderTradeoff("chart-cost", "note-cost", filtered, "cost_per_task", "Cost per Task (USD)", "Intelligence Index vs. Cost per Task vs. Output Speed", scale, includeZero, true, tradeOpts);

        const isEst500 = waitMetric === "est_500_tok_s";
        const waitXLabel = isEst500 ? "Est. 500-Token Response Time (s)" : "Mean Time to First Answer Token (s)";
        const waitTitle = isEst500
          ? "Intelligence Index vs. Est. 500-Token Time vs. Output Speed"
          : "Intelligence Index vs. Wait Time (TTFAT) vs. Output Speed";
        const waitNote = isEst500
          ? "Client-side 500-token estimate per AA convention: TTFAT + 500 / output_tps (requires both TTFAT and output_tps)."
          : "Free-tier proxy for task wall time: Time to First Answer Token (TTFAT) vs. Intelligence vs. Output Speed.";
        renderTradeoff("chart-wait", "note-wait", filtered, waitMetric, waitXLabel, waitTitle, scale, includeZero, false, {{ ...tradeOpts, customNote: waitNote }});

        renderTradeoff("chart-blended", "note-blended", filtered, "blended_price_3_to_1", "Blended 3:1 Price ($ / 1M tokens)", "Intelligence Index vs. Blended 3:1 Price vs. Output Speed", scale, includeZero, true, tradeOpts);
        renderCapabilities(filtered);
        renderTimeline(filtered);
        renderLatencyAndCache(filtered);
      }};

      for (const id of ["creator-filter", "date-filter", "scale-filter", "zero-filter", "pareto-labels", "wait-metric"]) {{
        document.getElementById(id).addEventListener("change", redraw);
      }}
      document.getElementById("search-filter").addEventListener("input", redraw);
      document.getElementById("reset-filters").addEventListener("click", () => {{
        creatorSel.value = "__ALL__";
        document.getElementById("date-filter").value = "";
        document.getElementById("scale-filter").value = "log";
        document.getElementById("zero-filter").checked = true;
        document.getElementById("pareto-labels").checked = true;
        document.getElementById("search-filter").value = "";
        document.getElementById("wait-metric").value = "ttfat_s";
        redraw();
      }});
      redraw();
    }}
    init();
  </script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


def main() -> int:
    in_path = Path("data/language_models.json")
    if not in_path.exists():
        raise SystemExit(f"Missing {in_path}. Run `python3 sync.py` first.")
    payload = json.loads(in_path.read_text(encoding="utf-8"))
    out_path = render_html(payload)
    print(f"Generated {out_path} ({len(payload.get('data', []))} models)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
