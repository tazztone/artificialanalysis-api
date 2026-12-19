export type ThemeMode = "dark" | "light";
export type ScaleMode = "log" | "linear";
export type WaitMetricKey = "e2e_s" | "est_task_gen_s" | "ttfat_s" | "est_500_tok_s";
export type ColorMode = "speed" | "time" | "creator";
export type LabelMode = "auto" | "pareto" | "off";
export type SortDir = "asc" | "desc";
export type RedrawScope = "all" | "cost" | "wait" | "tradeoff" | "search";

export interface EffortVariant {
  family: string;
  tag: string | null;
  rank: number;
  isReasoning: boolean;
}

export interface CapabilityMeta {
  key: string;
  label: string;
}

export interface ModelRow {
  id: string | null;
  name: string;
  slug: string | null;
  creator: string;
  release_date: string | null;
  intelligence_index: number | null;
  cost_per_task: number | null;
  suite_total_cost: number | null;
  price_1m_input: number | null;
  price_1m_output: number | null;
  price_1m_cache_hit: number | null;
  blended_price_3_to_1: number | null;
  cache_discount_pct: number | null;
  output_tps: number | null;
  ttft_s: number | null;
  ttfat_s: number | null;
  thinking_wait_s: number | null;
  e2e_s: number | null;
  out_equiv_tokens_k: number | null;
  est_task_gen_s: number | null;
  est_500_tok_s?: number | null;
  cap_finance?: number | null;
  cap_strategy?: number | null;
  cap_legal?: number | null;
  cap_healthcare?: number | null;
  cap_engineering?: number | null;
  cap_economics?: number | null;
  [key: string]: unknown;
}

export interface PreprocessedRow extends ModelRow {
  _pv?: EffortVariant;
  _familyKey?: string;
  _nameLc?: string;
  _creatorLc?: string;
  _shortLabel?: string;
  _hoverText?: string;
  est_500_tok_s: number | null;
  e2e_s: number | null;
}

export interface DashboardPayload {
  synced_at: string;
  tier: string;
  intelligence_index_version: string | number;
  rows: PreprocessedRow[];
  capabilities: CapabilityMeta[];
}

export type ColorStop = [number, string];

export interface ThemeTokens {
  isLight: boolean;
  plasma: ColorStop[];
  paperBg: string;
  plotBg: string;
  text: string;
  muted: string;
  accent: string;
  border: string;
  grid: string;
  markerStroke: string;
  paretoLine: string;
  paretoCreator: string;
  paretoLabel: string;
  zeroMarker: string;
  zeroStroke: string;
  noSpeed: string;
  sweetSpotRgb: string;
  sweetSpotAlpha: number;
  sweetSpotText: string;
  barTtft: string;
  barThinking: string;
  barCache: string;
  capColorscale: string;
}

export interface CustomPreset {
  excludedProviders?: string[];
  excludeTerms?: string;
  excludeModels?: string;
}

export type CustomPresetMap = Record<string, CustomPreset>;

export interface FilterState {
  creator?: string;
  minDate?: string;
  minII?: number | string;
  search?: string;
  scale?: ScaleMode;
  zero?: boolean;
  wait?: WaitMetricKey | string;
  color?: ColorMode | string;
  labels?: LabelMode | string;
  lines?: boolean;
  pareto?: boolean;
  preset?: string;
  theme?: ThemeMode | string;
  exclude?: string;
  exclProv?: string[];
  excludedProviders?: Iterable<string>;
  excludeTerms?: string | string[];
  excludeModels?: string | string[];
  customPresets?: CustomPresetMap;
}

export interface ParsedHashState {
  creator?: string;
  minDate?: string;
  minII?: string;
  search?: string;
  scale?: string;
  zero?: boolean;
  wait?: string;
  color?: string;
  labels?: string;
  lines?: boolean;
  pareto?: boolean;
  preset?: string;
  theme?: string;
  exclude?: string;
  exclProv?: string[];
  [key: string]: string | boolean | string[] | undefined;
}

export interface WaitMetricInfo {
  label: string;
  short: string;
  title: string;
  note: string;
}

export interface LogTicks {
  tickvals: number[];
  ticktext: string[];
}

export interface Bounds {
  xMin: number;
  xMax: number;
  yMin: number;
  yMax: number;
  plotX?: (r: PreprocessedRow) => number | null;
  xRange?: [number, number];
  yRange?: [number, number];
}

export interface LabelBox {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
}

export interface PlacedLabel {
  row: PreprocessedRow;
  x: number;
  y: number;
  nx: number;
  ny: number;
  label: string;
  textposition: string;
}

export interface FamilyLabelCandidate {
  familyKey: string;
  creator: string;
  label: string;
  anchors: PreprocessedRow[];
  maxII: number;
  touchesFrontier: boolean;
  matchesSearch: boolean;
}

export interface PlacedFamilyLabel {
  score: number;
  row: PreprocessedRow;
  familyKey: string;
  creator: string;
  label: string;
  anchorX: number;
  anchorY: number;
  ax: number;
  ay: number;
  xanchor: "left" | "right" | "center";
  yanchor: "top" | "bottom" | "middle";
  touchesFrontier: boolean;
  box: LabelBox;
  seg: { x0: number; y0: number; x1: number; y1: number };
}

export interface ChartDatum {
  id: string | null;
  name: string;
  familyKey?: string;
  isReasoning?: boolean;
  rank?: number;
  creator: string;
  release_date: string | null;
  intelligence_index: number | null;
  cost_per_task: number | null;
  blended_price_3_to_1: number | null;
  output_tps: number | null;
  ttfat_s: number | null;
  ttft_s: number | null;
  e2e_s: number | null;
  out_equiv_tokens_k: number | null;
  est_task_gen_s: number | null;
}

export interface PinHandlers {
  onHide: (datum: ChartDatum) => void;
  onOnlyCreator: (datum: ChartDatum) => void;
  onSearchFamily: (datum: ChartDatum) => void;
  onUnpin: () => void;
}

export interface PointMeta {
  x: number | null;
  y: number | null;
  familyKey: string;
  isReasoning: boolean;
  rank: number;
  tag: string | null;
}

export interface ScatterTraceHoverMeta {
  traceIdx: number;
  baseOpacity: number | number[];
  points: PointMeta[];
}

export interface HoverState {
  hoverLineTraceIdx: number;
  scatterTraces: ScatterTraceHoverMeta[];
  hoverLineColor: string;
  haloColor: string;
  labelFamilies: string[];
}

export interface FamilyHoverUpdate {
  traceIndices: number[];
  opacities: Array<number | number[]>;
  lineX: Array<number | null>;
  lineY: Array<number | null>;
  lineTags: string[];
  lineVisible: boolean;
}

export interface TradeoffOptions {
  search?: string;
  labelMode?: LabelMode | string;
  colorMode?: ColorMode | string;
  waitMetric?: WaitMetricKey | string;
  tokens?: ThemeTokens;
  onModelClick?: (datum: ChartDatum, divId: string) => void;
  showFamilyLines?: boolean;
  paretoOnly?: boolean;
  customNote?: string | null;
}

export type PlotlyTrace = Record<string, unknown>;
export type PlotlyLayout = Record<string, unknown>;
export type PlotlyConfig = Record<string, unknown>;

export interface PlotlyEventData {
  points?: Array<{ customdata?: ChartDatum }>;
}

export interface PlotlyGraphDiv extends HTMLElement {
  on?: (event: string, listener: (ev: PlotlyEventData) => void) => void;
  removeAllListeners?: (event?: string) => void;
  _fullLayout?: {
    xaxis?: {
      type?: string;
      d2p?: (v: unknown) => number;
      c2p?: (v: unknown) => number;
    };
    yaxis?: {
      type?: string;
      d2p?: (v: unknown) => number;
      c2p?: (v: unknown) => number;
    };
  };
  __aaHoverState?: HoverState;
  __aaOnModelClick?: (datum: ChartDatum, divId: string) => void;
  __aaActiveFamilyKey?: string | null;
  __aaUnhoverTimer?: ReturnType<typeof setTimeout> | null;
  __aaRafId?: number | null;
  __aaMouseLeave?: () => void;
  __aaLastHoverId?: string | null;
}

export interface PlotlyAPI {
  react?: (divId: string, traces: PlotlyTrace[], layout: PlotlyLayout, config?: PlotlyConfig) => unknown;
  newPlot?: (divId: string, traces: PlotlyTrace[], layout: PlotlyLayout, config?: PlotlyConfig) => unknown;
  restyle?: (...args: unknown[]) => unknown;
}

declare global {
  interface Window {
    Plotly?: PlotlyAPI;
  }
}
