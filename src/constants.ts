import type { ColorStop, WaitMetricInfo, WaitMetricKey } from "./types";

export const PLASMA_DARK: ColorStop[] = [
  [0, "#0d0887"],
  [0.25, "#7e03a8"],
  [0.5, "#cc4778"],
  [0.75, "#f89540"],
  [1, "#f0f921"],
];

export const PLASMA_LIGHT: ColorStop[] = [
  [0, "#2e1065"],
  [0.33, "#9d174d"],
  [0.66, "#ea580c"],
  [1, "#ca8a04"],
];

export const LOG_TICK_CANDIDATES = [
  0.001, 0.002, 0.003, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5,
  1, 2, 3, 5, 10, 20, 30, 50, 100, 200, 300, 500, 1000, 2000,
];

export const TIME_LOG_TICK_CANDIDATES = [
  0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60, 120,
  300, 600, 1200, 1800, 3600, 7200, 14400, 28800, 57600,
];

export const WAIT_METRICS: Record<WaitMetricKey, WaitMetricInfo> = {
  e2e_s: {
    label: "E2E Response Time (s)",
    short: "E2E (s)",
    title: "E2E Response Time",
    note: "Measured single-response wall time: median end-to-end response time (s) from Artificial Analysis.",
  },
  est_task_gen_s: {
    label: "Est. Task Gen Time* (s)",
    short: "Est. Task Gen*",
    title: "Est. Task Gen Time*",
    note: "Token-volume proxy: (cost_per_task / price_1m_output) ÷ output_tps. Output-equivalent upper bound (mixes input/cache cost; excludes $0 models).",
  },
  ttfat_s: {
    label: "Mean Time to First Answer Token (s)",
    short: "TTFAT (s)",
    title: "Wait Time (TTFAT)",
    note: "Free-tier proxy for task wall time: Time to First Answer Token (TTFAT) vs. Intelligence.",
  },
  est_500_tok_s: {
    label: "Est. 500-Token Response Time (s)",
    short: "Est. 500-tok (s)",
    title: "Est. 500-Token Time",
    note: "Client-side 500-token estimate per AA convention: TTFAT + 500 / output_tps (requires both TTFAT and output_tps).",
  },
};

export const EFFORT_RE =
  /\s*\((Minimal|Low|Medium|High|Xhigh|Max|Reasoning|Non-reasoning)(?:,\s*(?:Minimal|Low|Medium|High|Xhigh|Max|Default Fallback|Based on [^)]+))*\)\s*$/i;

export const EFFORT_RANKS: Record<string, number> = {
  minimal: 0,
  low: 1,
  medium: 2,
  high: 3,
  xhigh: 4,
  max: 5,
  reasoning: 3,
};

export const EFFORT_SHORT_TAGS: Record<string, string> = {
  minimal: "Min",
  low: "L",
  medium: "M",
  high: "H",
  xhigh: "Xh",
  max: "Max",
  reasoning: "R",
};

export const AA_FRONTIER_COMPANIES = [
  "OpenAI",
  "Anthropic",
  "Google",
  "Meta",
  "Kimi",
  "Alibaba",
  "SpaceXAI",
  "DeepSeek",
  "Z AI",
];

export const CREATOR_PALETTE_DARK: Record<string, string> = {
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
};

export const CREATOR_PALETTE_LIGHT: Record<string, string> = {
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
};

export const FALLBACK_CREATOR_COLORS = [
  "#0ea5e9",
  "#f43f5e",
  "#14b8a6",
  "#8b5cf6",
  "#f59e0b",
  "#84cc16",
  "#e11d48",
  "#0284c7",
];

export const TOP_FRONTIER_LABS = new Set([
  "OpenAI",
  "Anthropic",
  "Google",
  "DeepSeek",
  "Alibaba",
  "SpaceXAI",
  "Meta",
  "Z AI",
  "Mistral",
  "Kimi",
]);

export const BIG3_LABS = new Set(["OpenAI", "Anthropic", "Google"]);

export const PRESET_LABELS: Record<string, string> = {
  top_labs: "Top Frontier Labs",
  big3: "Big 3 US Labs",
  challengers: "Challenger Labs",
  reasoning_only: "Reasoning Frontier",
  paid_frontier: "Paid Frontier",
};

export const CUSTOM_PRESETS_KEY = "aa_free_tier_custom_presets_v1";
export const THEME_STORAGE_KEY = "aa_free_tier_theme_v1";
export const TABLE_PAGE_SIZE = 100;

export const LABEL_DIRS = [
  { pos: "top center", dx: 0, dy: 0.032, ax: 0, ay: 1 },
  { pos: "bottom center", dx: 0, dy: -0.032, ax: 0, ay: -1 },
  { pos: "top right", dx: 0.015, dy: 0.026, ax: 1, ay: 1 },
  { pos: "top left", dx: -0.015, dy: 0.026, ax: -1, ay: 1 },
  { pos: "bottom right", dx: 0.015, dy: -0.026, ax: 1, ay: -1 },
  { pos: "bottom left", dx: -0.015, dy: -0.026, ax: -1, ay: -1 },
  { pos: "middle right", dx: 0.022, dy: 0, ax: 1, ay: 0 },
  { pos: "middle left", dx: -0.022, dy: 0, ax: -1, ay: 0 },
] as const;

export const FAMILY_LABEL_RINGS = [24, 46, 68] as const;
export const FAMILY_LABEL_ANGLES = [
  -Math.PI / 2,
  (-3 * Math.PI) / 4,
  Math.PI,
  -Math.PI / 4,
  (3 * Math.PI) / 4,
  Math.PI / 2,
  0,
  Math.PI / 4,
  (-5 * Math.PI) / 6,
  -Math.PI / 6,
  (5 * Math.PI) / 6,
  Math.PI / 6,
] as const;
