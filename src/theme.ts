import {
  AA_FRONTIER_COMPANIES,
  CREATOR_PALETTE_DARK,
  CREATOR_PALETTE_LIGHT,
  FALLBACK_CREATOR_COLORS,
  PLASMA_DARK,
  PLASMA_LIGHT,
} from "./constants";
import type { ThemeMode, ThemeTokens } from "./types";

export function themeTokens(theme: ThemeMode | string): ThemeTokens {
  if (theme === "light") {
    return {
      isLight: true,
      plasma: PLASMA_LIGHT,
      paperBg: "#ffffff",
      plotBg: "#ffffff",
      text: "#0f172a",
      muted: "#475569",
      accent: "#0284c7",
      border: "#cbd5e1",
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
    };
  }
  return {
    isLight: false,
    plasma: PLASMA_DARK,
    paperBg: "rgba(0,0,0,0)",
    plotBg: "#0f172a",
    text: "#e2e8f0",
    muted: "#94a3b8",
    accent: "#38bdf8",
    border: "#334155",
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
  };
}

export function buildSweetSpotImages(
  tokens: ThemeTokens,
  corner: "top-left" | "bottom-left" = "top-left",
): Array<Record<string, unknown>> {
  const rgb = tokens.sweetSpotRgb;
  const a = tokens.sweetSpotAlpha;
  const isBottomLeft = corner === "bottom-left";
  const cy = isBottomLeft ? "1" : "0";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300" preserveAspectRatio="none">` +
    `<defs><radialGradient id="g" cx="0" cy="${cy}" r="1" gradientUnits="objectBoundingBox">` +
    `<stop offset="0" stop-color="rgb(${rgb})" stop-opacity="${a}"/>` +
    `<stop offset="1" stop-color="rgb(${rgb})" stop-opacity="0"/></radialGradient></defs>` +
    `<rect width="400" height="300" fill="url(#g)"/></svg>`;
  return [
    {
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
    },
  ];
}

export function selectTopCreators(rows: Array<{ creator: string }>, maxCount = 9): string[] {
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.creator, (counts.get(r.creator) || 0) + 1);
  const picked = AA_FRONTIER_COMPANIES.filter((c) => counts.has(c)).slice(0, maxCount);
  const rest = [...counts.entries()]
    .filter(([c]) => !picked.includes(c))
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map((x) => x[0]);
  for (const c of rest) {
    if (picked.length >= maxCount) break;
    picked.push(c);
  }
  return picked;
}

export function creatorColorMap(topCreators: string[], tokens: Pick<ThemeTokens, "isLight">): Map<string, string> {
  const base = tokens.isLight ? CREATOR_PALETTE_LIGHT : CREATOR_PALETTE_DARK;
  const map = new Map<string, string>();
  let fbIdx = 0;
  for (const c of topCreators) {
    if (base[c]) {
      map.set(c, base[c]);
    } else {
      map.set(c, FALLBACK_CREATOR_COLORS[fbIdx % FALLBACK_CREATOR_COLORS.length]);
      fbIdx += 1;
    }
  }
  map.set("Other", base.Other);
  return map;
}
