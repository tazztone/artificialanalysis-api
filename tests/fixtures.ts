import fs from "node:fs";
import path from "node:path";
import type { CapabilityMeta, DashboardPayload, ModelRow, PlotlyConfig, PlotlyLayout, PlotlyTrace } from "../src/types";

export const DEFAULT_CAPABILITIES: CapabilityMeta[] = [
  { key: "cap_finance", label: "Finance & Accounting" },
  { key: "cap_strategy", label: "Strategy & Ops" },
  { key: "cap_legal", label: "Legal" },
  { key: "cap_healthcare", label: "Healthcare & Medical" },
  { key: "cap_engineering", label: "Engineering" },
  { key: "cap_economics", label: "Economics" },
];

const RAW_HTML = fs.readFileSync(path.resolve(process.cwd(), "index.html"), "utf-8");
const BODY_MATCH = RAW_HTML.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
export const REAL_BODY_HTML = (BODY_MATCH ? BODY_MATCH[1] : "").replace(
  /<script[^>]*type="module"[^>]*><\/script>/gi,
  "",
);

export function mountRealDom(): void {
  document.documentElement.removeAttribute("data-theme");
  document.body.innerHTML = REAL_BODY_HTML;
}

export interface RecordedPlot {
  traces: PlotlyTrace[];
  layout: PlotlyLayout;
  config?: PlotlyConfig;
}

export function installPlotlySpy(useReact = true): Record<string, RecordedPlot> {
  const plots: Record<string, RecordedPlot> = {};
  const record = (divId: string, traces: PlotlyTrace[], layout: PlotlyLayout, config?: PlotlyConfig) => {
    plots[divId] = { traces, layout, config };
    const el = document.getElementById(divId) as HTMLElement & {
      listeners?: Record<string, Array<(ev: unknown) => void>>;
      on?: (ev: string, fn: (data: unknown) => void) => void;
      removeAllListeners?: (ev?: string) => void;
    };
    if (el) {
      if (!el.on) {
        el.listeners = {};
        el.on = (ev: string, fn: (data: unknown) => void) => {
          el.listeners = el.listeners || {};
          (el.listeners[ev] = el.listeners[ev] || []).push(fn);
        };
        el.removeAllListeners = (ev?: string) => {
          if (!el.listeners) return;
          if (ev) delete el.listeners[ev];
          else el.listeners = {};
        };
      }
    }
  };
  (globalThis as typeof globalThis & { Plotly?: unknown }).Plotly = useReact
    ? { react: record, restyle: () => {} }
    : { newPlot: record, restyle: () => {} };
  return plots;
}

export function clearPlotlySpy(): void {
  delete (globalThis as typeof globalThis & { Plotly?: unknown }).Plotly;
}

export function makeModel(overrides: Partial<ModelRow> & { id: string; name: string }): ModelRow {
  const cost = overrides.cost_per_task !== undefined ? overrides.cost_per_task : 1.0;
  const pOut = overrides.price_1m_output !== undefined ? overrides.price_1m_output : 2.0;
  const tps = overrides.output_tps !== undefined ? overrides.output_tps : 60.0;
  const ttfat = overrides.ttfat_s !== undefined ? overrides.ttfat_s : 2.0;
  const ttft = overrides.ttft_s !== undefined ? overrides.ttft_s : 0.5;
  const outEquivK =
    overrides.out_equiv_tokens_k !== undefined
      ? overrides.out_equiv_tokens_k
      : cost !== null && cost > 0 && pOut !== null && pOut > 0
        ? Number(((cost / pOut) * 1000).toFixed(2))
        : null;
  const estGen =
    overrides.est_task_gen_s !== undefined
      ? overrides.est_task_gen_s
      : outEquivK !== null && tps !== null && tps > 0
        ? Number(((outEquivK * 1000) / tps).toFixed(2))
        : null;
  return {
    slug: overrides.id,
    creator: "Acme",
    release_date: "2026-09-15",
    intelligence_index: 35.0,
    cost_per_task: cost,
    suite_total_cost: cost !== null ? cost * 100 : null,
    price_1m_input: 1.0,
    price_1m_output: pOut,
    price_1m_cache_hit: null,
    blended_price_3_to_1: 1.25,
    cache_discount_pct: null,
    output_tps: tps,
    ttft_s: ttft,
    ttfat_s: ttfat,
    thinking_wait_s: ttfat !== null && ttft !== null ? Number((ttfat - ttft).toFixed(4)) : null,
    e2e_s: ttfat !== null ? Number((ttfat + 5).toFixed(2)) : null,
    out_equiv_tokens_k: outEquivK,
    est_task_gen_s: estGen,
    cap_finance: null,
    cap_strategy: null,
    cap_legal: null,
    cap_healthcare: null,
    cap_engineering: null,
    cap_economics: null,
    ...overrides,
  };
}

export function sampleRows(): ModelRow[] {
  return [
    makeModel({
      id: "zero-model",
      name: "Zero Cost Model",
      slug: "zero-cost-model",
      creator: "Unknown",
      release_date: null,
      intelligence_index: 20.0,
      cost_per_task: 0,
      suite_total_cost: 0,
      price_1m_input: 0,
      price_1m_output: 0,
      price_1m_cache_hit: 0,
      blended_price_3_to_1: 0,
      cache_discount_pct: null,
      output_tps: null,
      ttft_s: null,
      ttfat_s: null,
      thinking_wait_s: null,
      e2e_s: null,
    }),
    makeModel({
      id: "paid-model",
      name: "Paid Model",
      slug: "paid-model",
      creator: "Acme",
      release_date: "2026-09-28",
      intelligence_index: 35.0,
      cost_per_task: 1.25,
      suite_total_cost: 500.0,
      price_1m_input: 2.0,
      price_1m_output: 10.0,
      price_1m_cache_hit: 0.5,
      blended_price_3_to_1: 4.0,
      cache_discount_pct: 75.0,
      output_tps: 90.0,
      ttft_s: 1.5,
      ttfat_s: 6.5,
      thinking_wait_s: 5.0,
      e2e_s: 12.5,
      cap_finance: 40.0,
      cap_strategy: 42.0,
      cap_legal: 38.0,
      cap_healthcare: 36.0,
      cap_engineering: 44.0,
      cap_economics: 39.0,
    }),
  ];
}

export function makePayload(rows: ModelRow[]): DashboardPayload {
  return {
    synced_at: "2026-11-24T15:00:00+00:00",
    tier: "free",
    intelligence_index_version: 5,
    rows: rows.map((r) => ({ ...r, e2e_s: r.e2e_s ?? null, est_500_tok_s: null })),
    capabilities: DEFAULT_CAPABILITIES,
  };
}
