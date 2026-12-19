import type { PlotlyConfig, PlotlyLayout, PlotlyTrace, ThemeTokens } from "./types";

let plotRevision = 0;

export function resetPlotRevision(): void {
  plotRevision = 0;
}

export function legendTopMargin(itemCount: number, containerW: number, hasLegend: boolean): number {
  if (!hasLegend) return 84;
  const cols = Math.max(1, Math.floor((containerW - 92) / 115));
  const rows = Math.max(1, Math.ceil(itemCount / cols));
  return Math.max(98, 76 + rows * 20);
}

export function baseLayout(tokens: ThemeTokens): {
  paper_bgcolor: string;
  plot_bgcolor: string;
  font: { color: string };
  margin: { l: number; r: number; t: number; b: number };
  hovermode: "closest";
  hoverdistance: number;
  modebar: { bgcolor: string; color: string; activecolor: string };
} {
  return {
    paper_bgcolor: tokens.paperBg,
    plot_bgcolor: tokens.plotBg,
    font: { color: tokens.text },
    margin: { l: 64, r: 28, t: 84, b: 56 },
    hovermode: "closest",
    hoverdistance: 14,
    modebar: { bgcolor: "transparent", color: tokens.muted, activecolor: tokens.accent },
  };
}

export function plotChart(
  divId: string,
  traces: PlotlyTrace[],
  layout: PlotlyLayout,
  config: PlotlyConfig = { responsive: true },
): unknown {
  const lay = { ...layout, datarevision: ++plotRevision };
  const plotly = (globalThis as typeof globalThis & { Plotly?: Window["Plotly"] }).Plotly;
  if (plotly && typeof plotly.react === "function") {
    return plotly.react(divId, traces, lay, config);
  }
  if (plotly && typeof plotly.newPlot === "function") {
    return plotly.newPlot(divId, traces, lay, config);
  }
  const el = document.getElementById(divId);
  if (el && !el.dataset.cdnError) {
    el.innerHTML =
      '<div class="cdn-error">Chart library failed to load from cdn.plot.ly. Check network/ad-blocker and reload.</div>';
    el.dataset.cdnError = "1";
  }
  return undefined;
}

export function debounceIfBrowser<Args extends unknown[]>(
  fn: (...args: Args) => void,
  delayMs = 150,
): (...args: Args) => void {
  let timer: ReturnType<typeof setTimeout> | null = null;
  return (...args: Args) => {
    if (typeof window === "undefined" || typeof setTimeout !== "function") {
      fn(...args);
      return;
    }
    if (timer !== null && typeof clearTimeout === "function") clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, delayMs);
  };
}
