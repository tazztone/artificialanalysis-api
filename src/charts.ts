import { EFFORT_SHORT_TAGS, WAIT_METRICS } from "./constants";
import {
  buildLogTicks,
  computeSpeedBounds,
  edgeTextPos,
  normCoord,
  paretoFrontier,
  paretoFrontier3D,
  paretoFrontierMinMin,
  parseEffortVariant,
} from "./data";
import { escHtml, fmtClean, formatDuration, hoverText, shortLabel, uniqueLabelMap } from "./format";
import { attachFamilyHover, setInspector } from "./hover";
import { buildFamilyLabelCandidates, placeFamilyLabels, titleObj } from "./labels";
import { baseLayout, legendTopMargin, plotChart } from "./plotly";
import { buildSweetSpotImages, creatorColorMap, selectTopCreators, themeTokens } from "./theme";
import type {
  Bounds,
  CapabilityMeta,
  ChartDatum,
  HoverState,
  PlotlyGraphDiv,
  PlotlyTrace,
  PointMeta,
  PreprocessedRow,
  ScaleMode,
  ScatterTraceHoverMeta,
  ThemeTokens,
  TradeoffOptions,
  WaitMetricKey,
} from "./types";

function makeCustomData(r: PreprocessedRow): ChartDatum {
  const pv = r._pv || parseEffortVariant(r.name);
  return {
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
  };
}

export function computeCapabilitiesHeight(rowCount: number): number {
  if (rowCount <= 0) return 220;
  return Math.max(280, Math.min(680, 145 + rowCount * 22));
}

export function computeLatencyCacheLayout(waitCount: number, cacheCount: number): {
  height: number;
  topDomain: [number, number];
  bottomDomain: [number, number];
} {
  if (waitCount <= 0 && cacheCount <= 0) {
    return { height: 220, topDomain: [0.56, 1], bottomDomain: [0, 0.42] };
  }
  const topPx = Math.max(120, waitCount * 24 + 54);
  const botPx = Math.max(120, cacheCount * 24 + 54);
  const gapPx = 88;
  const chromePx = 112;
  const rawTotal = topPx + botPx + gapPx + chromePx;
  const height = Math.max(340, Math.min(860, rawTotal));
  const plotPx = Math.max(200, height - chromePx);
  const totalInner = topPx + botPx + gapPx;
  const botFrac = (botPx / totalInner) * 0.94;
  const topFrac = (topPx / totalInner) * 0.94;
  const gapFrac = Math.max(0.06, 1 - botFrac - topFrac);
  const bottomEnd = Math.min(0.48, Math.max(0.2, botFrac * (plotPx / Math.max(plotPx, 1))));
  const topStart = Math.min(0.78, bottomEnd + gapFrac);
  return {
    height,
    bottomDomain: [0, Number(bottomEnd.toFixed(3))],
    topDomain: [Number(topStart.toFixed(3)), 1],
  };
}

function makeColorbarConfig(
  title: string,
  isCompact: boolean,
  extra: Record<string, unknown> = {},
): Record<string, unknown> {
  if (isCompact) {
    return {
      title: { text: title, side: "bottom" },
      orientation: "h",
      x: 0.5,
      xanchor: "center",
      y: -0.25,
      yanchor: "top",
      len: 0.88,
      thickness: 10,
      outlinewidth: 0,
      ...extra,
    };
  }
  return {
    title,
    thickness: 13,
    outlinewidth: 0,
    ...extra,
  };
}

function readNum(row: PreprocessedRow, key: string): number | null {
  const v = row[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function makePointMeta(
  r: PreprocessedRow,
  plotX: (row: PreprocessedRow) => number | null,
  yKey = "intelligence_index",
): PointMeta {
  const pv = r._pv || parseEffortVariant(r.name);
  return {
    x: plotX(r),
    y: readNum(r, yKey),
    familyKey: r._familyKey || JSON.stringify([r.creator, pv.family]),
    isReasoning: pv.isReasoning,
    rank: pv.rank,
    tag: pv.tag ? EFFORT_SHORT_TAGS[pv.tag.toLowerCase()] || pv.tag : null,
  };
}

function appendFamilyLines(
  traces: PlotlyTrace[],
  candidateRows: PreprocessedRow[],
  topCreators: string[],
  familyColorMap: Map<string, string>,
  plotX: (r: PreprocessedRow) => number | null,
  frontierIdSet: Set<string | null>,
  paretoOnly: boolean,
  colorMode: string,
  yKey = "intelligence_index",
): void {
  const familyGroups = new Map<string, Array<{ row: PreprocessedRow; rank: number; family: string }>>();
  for (const r of candidateRows) {
    const pv = r._pv || parseEffortVariant(r.name);
    if (!pv.isReasoning) continue;
    const fKey = r._familyKey || JSON.stringify([r.creator, pv.family]);
    if (!familyGroups.has(fKey)) familyGroups.set(fKey, []);
    familyGroups.get(fKey)!.push({ row: r, rank: pv.rank, family: pv.family });
  }
  const linesByCreator = new Map<
    string,
    Array<{ family: string; items: Array<{ row: PreprocessedRow; rank: number; family: string }> }>
  >();
  for (const items of familyGroups.values()) {
    if (items.length < 2) continue;
    items.sort(
      (a, b) =>
        a.rank - b.rank || (plotX(a.row) ?? 0) - (plotX(b.row) ?? 0) || a.row.name.localeCompare(b.row.name),
    );
    const creator = items[0].row.creator;
    const grp = topCreators.includes(creator) ? creator : "Other";
    if (!linesByCreator.has(grp)) linesByCreator.set(grp, []);
    linesByCreator.get(grp)!.push({ family: items[0].family, items });
  }
  for (const grp of [...topCreators, "Other"]) {
    const segs = linesByCreator.get(grp);
    if (!segs) continue;
    const xs: Array<number | null> = [];
    const ys: Array<number | null> = [];
    segs.forEach((seg, idx) => {
      if (idx > 0) {
        xs.push(null);
        ys.push(null);
      }
      for (const it of seg.items) {
        xs.push(plotX(it.row));
        ys.push(readNum(it.row, yKey));
      }
    });
    const hasFrontierPt = segs.some((seg) => seg.items.some((it) => frontierIdSet.has(it.row.id)));
    traces.push({
      type: "scatter",
      mode: "lines",
      name:
        colorMode !== "creator"
          ? grp
          : segs.length === 1
            ? `${grp} · ${segs[0].family}`
            : `${grp} · Reasoning families`,
      legendgroup: grp,
      legendrank: grp === "Other" ? 30 : 20,
      x: xs,
      y: ys,
      line: { color: familyColorMap.get(grp), width: 1.5 },
      opacity: paretoOnly ? 0.14 : colorMode === "creator" ? 0.55 : 0.48,
      showlegend: colorMode !== "creator" && (!paretoOnly || hasFrontierPt),
      hoverinfo: "skip",
    });
  }
}

function appendCreatorMarkers(
  traces: PlotlyTrace[],
  scatterTraces: ScatterTraceHoverMeta[],
  candidateRows: PreprocessedRow[],
  topCreators: string[],
  familyColorMap: Map<string, string>,
  plotX: (r: PreprocessedRow) => number | null,
  pointOpacity: (list: PreprocessedRow[]) => number | number[],
  frontierIdSet: Set<string | null>,
  paretoOnly: boolean,
  tokens: ThemeTokens,
  yKey = "intelligence_index",
): void {
  const byGroup = new Map<string, PreprocessedRow[]>();
  for (const c of topCreators) byGroup.set(c, []);
  for (const r of candidateRows) {
    const grp = byGroup.has(r.creator) ? r.creator : "Other";
    if (!byGroup.has(grp)) byGroup.set(grp, []);
    byGroup.get(grp)!.push(r);
  }
  for (const grp of [...topCreators, "Other"]) {
    const items = byGroup.get(grp);
    if (!items || items.length === 0) continue;
    const baseOp = pointOpacity(items);
    const hasFrontierPt = items.some((r) => frontierIdSet.has(r.id));
    const traceIdx = traces.length;
    traces.push({
      type: "scatter",
      mode: "markers",
      name: grp,
      legendgroup: grp,
      legendrank: grp === "Other" ? 30 : 20,
      showlegend: !paretoOnly || hasFrontierPt,
      x: items.map(plotX),
      y: items.map((r) => readNum(r, yKey)),
      customdata: items.map(makeCustomData),
      text: items.map((r) => r._hoverText ?? hoverText(r)),
      hoverinfo: "none",
      marker: {
        size: 10,
        color: familyColorMap.get(grp),
        opacity: baseOp,
        line: { width: 1, color: tokens.markerStroke },
      },
    });
    scatterTraces.push({
      traceIdx,
      baseOpacity: baseOp,
      points: items.map((r) => makePointMeta(r, plotX, yKey)),
    });
  }
}

function appendZeroTrace(
  traces: PlotlyTrace[],
  scatterTraces: ScatterTraceHoverMeta[],
  zeroRows: PreprocessedRow[],
  scale: string,
  plotX: (r: PreprocessedRow) => number | null,
  pointOpacity: (list: PreprocessedRow[]) => number | number[],
  frontierIdSet: Set<string | null>,
  paretoOnly: boolean,
  tokens: ThemeTokens,
  yKey = "intelligence_index",
): void {
  if (zeroRows.length === 0) return;
  const zOp = pointOpacity(zeroRows);
  const zIdx = traces.length;
  traces.push({
    type: "scatter",
    mode: "markers",
    name: scale === "log" ? "$0 Models (log floor)" : "$0 Models",
    showlegend: !paretoOnly || zeroRows.some((r) => frontierIdSet.has(r.id)),
    x: zeroRows.map(plotX),
    y: zeroRows.map((r) => readNum(r, yKey)),
    customdata: zeroRows.map(makeCustomData),
    text: zeroRows.map((r) => r._hoverText ?? hoverText(r)),
    hoverinfo: "none",
    marker: {
      size: 11,
      symbol: "diamond",
      color: tokens.zeroMarker,
      opacity: zOp,
      line: { width: 1, color: tokens.zeroStroke },
    },
  });
  scatterTraces.push({
    traceIdx: zIdx,
    baseOpacity: zOp,
    points: zeroRows.map((r) => makePointMeta(r, plotX, yKey)),
  });
}

function buildFamilyAnnotations(
  candidateRows: PreprocessedRow[],
  xKey: string,
  scale: string,
  bounds: Bounds,
  frontierIdSet: Set<string | null>,
  search: string,
  matches: (r: PreprocessedRow) => boolean,
  plotX: (r: PreprocessedRow) => number | null,
  topCreators: string[],
  familyColorMap: Map<string, string>,
  tokens: ThemeTokens,
  estPlotW: number,
  estPlotH: number,
  yKey = "intelligence_index",
  yLog = false,
): { annotations: Array<Record<string, unknown>>; placedLabelFamilies: string[] } {
  const placedLabelFamilies: string[] = [];
  const annotations: Array<Record<string, unknown>> = [];
  const familyGroups = buildFamilyLabelCandidates(candidateRows, frontierIdSet, search, matches, plotX, yKey);
  const placed = placeFamilyLabels(familyGroups, xKey, yKey, scale, bounds, candidateRows, {
    yLog,
    plotW: estPlotW,
    plotH: estPlotH,
    maxLabels: familyGroups.length > 35 ? 28 : 30,
  });
  for (const p of placed) {
    const grp = topCreators.includes(p.creator) ? p.creator : "Other";
    const isOther = grp === "Other";
    const cColor = isOther
      ? tokens.isLight
        ? "#94a3b8"
        : "#475569"
      : familyColorMap.get(grp) || tokens.paretoLabel;
    annotations.push({
      xref: "x",
      yref: "y",
      x: scale === "log" ? Math.log10(p.anchorX) : p.anchorX,
      y: yLog ? Math.log10(p.anchorY) : p.anchorY,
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
      font: { size: 11, color: isOther ? tokens.muted : tokens.text },
      captureevents: false,
      name: p.familyKey,
    });
    placedLabelFamilies.push(p.familyKey);
  }
  return { annotations, placedLabelFamilies };
}

function emptyStateAnnotation(tokens: ThemeTokens): Record<string, unknown> {
  return {
    xref: "paper",
    yref: "paper",
    x: 0.5,
    y: 0.5,
    xanchor: "center",
    yanchor: "middle",
    text: "No models match current filters",
    showarrow: false,
    font: { size: 14, color: tokens.muted },
  };
}

export function renderTradeoff(
  divId: string,
  noteId: string | null,
  rows: PreprocessedRow[],
  xKey: string,
  xLabel: string,
  title: string,
  scale: ScaleMode | string,
  includeZero: boolean,
  isCostChart = true,
  opts: TradeoffOptions = {},
): void {
  const search = (opts.search || "").trim().toLowerCase();
  const labelMode = opts.labelMode || "auto";
  const colorMode = opts.colorMode || "speed";
  const paretoOnly = Boolean(opts.paretoOnly);
  const tokens = opts.tokens || themeTokens("dark");
  const customNote = opts.customNote || null;
  const matches = (r: PreprocessedRow) =>
    !search ||
    (r._nameLc ?? r.name.toLowerCase()).includes(search) ||
    (r._creatorLc ?? r.creator.toLowerCase()).includes(search);

  const withMetrics = rows.filter((r) => {
    const xv = r[xKey];
    return typeof xv === "number" && r.intelligence_index !== null && xv >= 0;
  });
  const posRows = withMetrics.filter((r) => (r[xKey] as number) > 0);
  const zeroRows = isCostChart && includeZero ? withMetrics.filter((r) => (r[xKey] as number) === 0) : [];
  const candidateRows = isCostChart
    ? includeZero
      ? withMetrics
      : posRows
    : scale === "log"
      ? posRows
      : withMetrics;
  const frontier = paretoFrontier(candidateRows, xKey, "intelligence_index");
  const frontierIdSet = new Set(frontier.map((r) => r.id));
  const pointOpacity = (list: PreprocessedRow[]) =>
    paretoOnly
      ? list.map((r) => (frontierIdSet.has(r.id) && matches(r) ? 1.0 : 0.1))
      : search
        ? list.map((r) => (matches(r) ? 0.95 : 0.16))
        : 0.86;
  const logFloor = posRows.length > 0 ? Math.min(...posRows.map((r) => r[xKey] as number)) * 0.35 : 0.0001;
  const plotX = (r: PreprocessedRow) => {
    const xv = r[xKey] as number | null;
    return scale === "log" && xv === 0 ? logFloor : xv;
  };
  const mainRows = isCostChart ? posRows : candidateRows;
  const speedRows = mainRows.filter((r) => r.output_tps !== null && r.output_tps !== undefined);
  const noSpeedRows = mainRows.filter((r) => r.output_tps === null || r.output_tps === undefined);

  const plottedXs = candidateRows
    .map(plotX)
    .filter((v): v is number => v !== null && v !== undefined && (scale !== "log" || v > 0));
  const plottedYs = candidateRows.map((r) => r.intelligence_index as number);
  const xMinPlot = plottedXs.length ? Math.min(...plottedXs) : 0.01;
  const xMaxPlot = plottedXs.length ? Math.max(...plottedXs) : 1;
  const yMinPlot = plottedYs.length ? Math.min(...plottedYs) : 0;
  const yMaxPlot = plottedYs.length ? Math.max(...plottedYs) : 100;
  const bounds: Bounds = { xMin: xMinPlot, xMax: xMaxPlot, yMin: yMinPlot, yMax: yMaxPlot, plotX };

  if (noteId) {
    const noteEl = document.getElementById(noteId);
    if (noteEl) {
      if (paretoOnly) {
        const zeroSuffix =
          zeroRows.length > 0 && scale === "log" ? `; ${zeroRows.length} at $0 log floor` : "";
        const base = `Showing ${frontier.length} Pareto models (of ${candidateRows.length} scored${zeroSuffix}).`;
        noteEl.textContent = customNote ? `${base} ${customNote}` : base;
      } else if (customNote) {
        noteEl.textContent = customNote;
      } else if (zeroRows.length > 0 && scale === "log") {
        noteEl.textContent = `${mainRows.length} paid + ${zeroRows.length} $0 models (plotted at left-edge log floor); ${frontier.length} on Pareto frontier.`;
      } else {
        noteEl.textContent = `${mainRows.length + zeroRows.length} models plotted (${frontier.length} on Pareto frontier).`;
      }
    }
  }

  const traces: PlotlyTrace[] = [];
  const scatterTraces: ScatterTraceHoverMeta[] = [];
  const isParetoLabeled = labelMode === "pareto";
  const paretoColor = colorMode === "creator" ? tokens.paretoCreator : tokens.paretoLine;
  traces.push({
    type: "scatter",
    mode: isParetoLabeled ? "lines+text" : "lines",
    name: "Pareto Frontier",
    legendrank: 100,
    x: frontier.map(plotX),
    y: frontier.map((r) => r.intelligence_index),
    text: isParetoLabeled ? frontier.map((r) => shortLabel(r.name)) : undefined,
    textposition: isParetoLabeled
      ? frontier.map((r, i) =>
          edgeTextPos(normCoord(plotX(r) ?? 0, xMinPlot, xMaxPlot, scale === "log"), i),
        )
      : undefined,
    textfont: isParetoLabeled ? { size: 10, color: tokens.paretoLabel } : undefined,
    hoverinfo: "skip",
    line: { color: paretoColor, width: 1.5, dash: "dot" },
  });

  const showFamilyLines = Boolean(opts.showFamilyLines);
  const topCreators = selectTopCreators(candidateRows, 9);
  const famColorMap = creatorColorMap(topCreators, tokens);
  if (showFamilyLines || colorMode === "creator") {
    appendFamilyLines(traces, candidateRows, topCreators, famColorMap, plotX, frontierIdSet, paretoOnly, colorMode);
  }

  const gdEl = document.getElementById(divId);
  const containerW = gdEl && gdEl.clientWidth > 160 ? gdEl.clientWidth : 1120;
  const containerH = gdEl && gdEl.clientHeight > 160 ? gdEl.clientHeight : 540;
  const isCompact = containerW <= 640;

  if (colorMode === "creator") {
    appendCreatorMarkers(
      traces,
      scatterTraces,
      candidateRows,
      topCreators,
      famColorMap,
      plotX,
      pointOpacity,
      frontierIdSet,
      paretoOnly,
      tokens,
    );
  } else if (colorMode === "time") {
    const waitMetric = (opts.waitMetric || "e2e_s") as WaitMetricKey;
    const isLogCostColor = !isCostChart;
    const cKey = isLogCostColor ? "cost_per_task" : waitMetric;
    const cTitle = isLogCostColor
      ? "Cost/Task ($)"
      : (WAIT_METRICS[waitMetric] && WAIT_METRICS[waitMetric].short) || waitMetric;
    const coloredRows = mainRows.filter((r) => {
      const v = r[cKey];
      return typeof v === "number" && v > 0;
    });
    const missingColorRows = mainRows.filter((r) => {
      const v = r[cKey];
      return v === null || v === undefined || (typeof v === "number" && v <= 0);
    });
    const logVals = coloredRows.map((r) => Math.log10(r[cKey] as number));
    const logBounds = computeSpeedBounds(logVals);
    const cMinLog = logBounds ? logBounds.cmin : logVals.length ? Math.min(...logVals) : 0;
    const cMaxLog = logBounds ? logBounds.cmax : logVals.length ? Math.max(...logVals) : 1;
    const cbTicks =
      coloredRows.length > 0 && cMaxLog >= cMinLog
        ? buildLogTicks(10 ** cMinLog, 10 ** cMaxLog, isLogCostColor)
        : { tickvals: [], ticktext: [] };
    const cOp = pointOpacity(coloredRows);
    const cIdx = traces.length;
    traces.push({
      type: "scatter",
      mode: "markers",
      name: "Models",
      legendrank: 10,
      x: coloredRows.map(plotX),
      y: coloredRows.map((r) => r.intelligence_index),
      customdata: coloredRows.map(makeCustomData),
      text: coloredRows.map((r) => r._hoverText ?? hoverText(r)),
      hoverinfo: "none",
      marker: {
        size: isCompact ? 9 : 10,
        opacity: cOp,
        color: logVals,
        colorscale: tokens.plasma,
        reversescale: true,
        ...(logBounds ? { cauto: false, cmin: logBounds.cmin, cmax: logBounds.cmax } : {}),
        showscale: coloredRows.length > 0,
        colorbar: makeColorbarConfig(
          cTitle,
          isCompact,
          cbTicks.tickvals.length > 0
            ? { tickvals: cbTicks.tickvals.map(Math.log10), ticktext: cbTicks.ticktext }
            : {},
        ),
        line: { width: 1, color: tokens.markerStroke },
      },
    });
    scatterTraces.push({ traceIdx: cIdx, baseOpacity: cOp, points: coloredRows.map((r) => makePointMeta(r, plotX)) });
    if (missingColorRows.length > 0) {
      const msOp = pointOpacity(missingColorRows);
      const msIdx = traces.length;
      traces.push({
        type: "scatter",
        mode: "markers",
        name: isLogCostColor ? "No cost data" : "No time data",
        showlegend: !paretoOnly || missingColorRows.some((r) => frontierIdSet.has(r.id)),
        x: missingColorRows.map(plotX),
        y: missingColorRows.map((r) => r.intelligence_index),
        customdata: missingColorRows.map(makeCustomData),
        text: missingColorRows.map((r) => r._hoverText ?? hoverText(r)),
        hoverinfo: "none",
        marker: {
          size: isCompact ? 9 : 10,
          symbol: "circle-open",
          color: tokens.noSpeed,
          opacity: msOp,
          line: { width: 1.5, color: tokens.noSpeed },
        },
      });
      scatterTraces.push({
        traceIdx: msIdx,
        baseOpacity: msOp,
        points: missingColorRows.map((r) => makePointMeta(r, plotX)),
      });
    }
    appendZeroTrace(traces, scatterTraces, zeroRows, scale, plotX, pointOpacity, frontierIdSet, paretoOnly, tokens);
  } else {
    const speedOp = pointOpacity(speedRows);
    const speedBounds = computeSpeedBounds(speedRows.map((r) => r.output_tps));
    const speedIdx = traces.length;
    traces.push({
      type: "scatter",
      mode: "markers",
      name: "Models",
      legendrank: 10,
      x: speedRows.map(plotX),
      y: speedRows.map((r) => r.intelligence_index),
      customdata: speedRows.map(makeCustomData),
      text: speedRows.map((r) => r._hoverText ?? hoverText(r)),
      hoverinfo: "none",
      marker: {
        size: isCompact ? 9 : 10,
        opacity: speedOp,
        color: speedRows.map((r) => r.output_tps),
        colorscale: tokens.plasma,
        ...(speedBounds ? { cauto: false, cmin: speedBounds.cmin, cmax: speedBounds.cmax } : {}),
        showscale: speedRows.length > 0,
        colorbar: makeColorbarConfig(speedBounds ? "tok/s (p5–p95)" : "tok/s", isCompact),
        line: { width: 1, color: tokens.markerStroke },
      },
    });
    scatterTraces.push({ traceIdx: speedIdx, baseOpacity: speedOp, points: speedRows.map((r) => makePointMeta(r, plotX)) });
    if (noSpeedRows.length > 0) {
      const nsOp = pointOpacity(noSpeedRows);
      const nsIdx = traces.length;
      traces.push({
        type: "scatter",
        mode: "markers",
        name: "No speed data",
        showlegend: !paretoOnly || noSpeedRows.some((r) => frontierIdSet.has(r.id)),
        x: noSpeedRows.map(plotX),
        y: noSpeedRows.map((r) => r.intelligence_index),
        customdata: noSpeedRows.map(makeCustomData),
        text: noSpeedRows.map((r) => r._hoverText ?? hoverText(r)),
        hoverinfo: "none",
        marker: {
          size: isCompact ? 9 : 10,
          symbol: "circle-open",
          color: tokens.noSpeed,
          opacity: nsOp,
          line: { width: 1.5, color: tokens.noSpeed },
        },
      });
      scatterTraces.push({
        traceIdx: nsIdx,
        baseOpacity: nsOp,
        points: noSpeedRows.map((r) => makePointMeta(r, plotX)),
      });
    }
    appendZeroTrace(traces, scatterTraces, zeroRows, scale, plotX, pointOpacity, frontierIdSet, paretoOnly, tokens);
  }

  const xaxisCfg: Record<string, unknown> = { title: xLabel, type: scale, gridcolor: tokens.grid };
  if (scale === "log" && plottedXs.length > 0) {
    const posMinPlot = posRows.length > 0 ? Math.min(...posRows.map((r) => r[xKey] as number)) : xMinPlot;
    const ticks = buildLogTicks(zeroRows.length > 0 ? posMinPlot : xMinPlot, xMaxPlot, isCostChart);
    if (isCostChart && zeroRows.length > 0) {
      if (ticks.tickvals.length === 0 || Math.log10(ticks.tickvals[0]) - Math.log10(logFloor) >= 0.22) {
        ticks.tickvals.unshift(logFloor);
        ticks.ticktext.unshift("$0");
      }
    }
    if (ticks.tickvals.length > 0) {
      xaxisCfg.tickmode = "array";
      xaxisCfg.tickvals = ticks.tickvals;
      xaxisCfg.ticktext = ticks.ticktext;
    }
    xaxisCfg.range = [Math.log10(xMinPlot) - 0.08, Math.log10(xMaxPlot) + 0.14];
  } else if (scale === "linear" && plottedXs.length > 0) {
    const span = xMaxPlot - xMinPlot;
    xaxisCfg.range =
      span > 0 ? [xMinPlot - 0.05 * span, xMaxPlot * 1.15] : [xMinPlot - 0.1, xMaxPlot * 1.15 + 0.1];
  }
  const yaxisCfg: Record<string, unknown> = { title: "Intelligence Index", gridcolor: tokens.grid };
  if (plottedYs.length > 0) {
    const ySpan = Math.max(1, yMaxPlot - yMinPlot);
    yaxisCfg.range = [yMinPlot - 0.06 * ySpan, yMaxPlot + 0.08 * ySpan];
  }
  if (xaxisCfg.range) bounds.xRange = xaxisCfg.range as [number, number];
  if (yaxisCfg.range) bounds.yRange = yaxisCfg.range as [number, number];

  const legendItemCount = traces.filter((t) => t.showlegend !== false).length;
  const layoutBase = baseLayout(tokens);
  const marginT = legendTopMargin(legendItemCount, containerW, colorMode === "creator" || showFamilyLines);
  const marginB = isCompact && colorMode !== "creator" ? 112 : 56;
  const marginR = isCompact ? 16 : 28;
  const marginL = isCompact ? 50 : 64;
  layoutBase.margin = { l: marginL, r: marginR, t: marginT, b: marginB };
  layoutBase.hoverdistance = isCompact ? 22 : 14;
  const estPlotW = Math.max(200, containerW - marginL - (!isCompact && colorMode !== "creator" ? 105 : marginR));
  const estPlotH = Math.max(200, containerH - marginT - marginB);

  let annotations: Array<Record<string, unknown>> = [];
  let placedLabelFamilies: string[] = [];
  if (labelMode === "auto") {
    const built = buildFamilyAnnotations(
      candidateRows,
      xKey,
      scale,
      bounds,
      frontierIdSet,
      search,
      matches,
      plotX,
      topCreators,
      famColorMap,
      tokens,
      estPlotW,
      estPlotH,
    );
    annotations = built.annotations;
    placedLabelFamilies = built.placedLabelFamilies;
  }

  const shapes: Array<Record<string, unknown>> = [];
  const hasZeroSep = isCostChart && scale === "log" && zeroRows.length > 0 && posRows.length > 0;
  if (hasZeroSep) {
    const posMinLog = Math.log10(Math.min(...posRows.map((r) => r[xKey] as number)));
    const sepX = 10 ** ((Math.log10(logFloor) + posMinLog) / 2);
    shapes.push({
      type: "line",
      xref: "x",
      yref: "paper",
      x0: sepX,
      x1: sepX,
      y0: 0,
      y1: 1,
      layer: "below",
      line: { color: tokens.border, width: 1, dash: "dot" },
    });
  }
  const images = candidateRows.length >= 4 ? buildSweetSpotImages(tokens) : [];
  if (candidateRows.length >= 4) {
    annotations.push({
      xref: "paper",
      yref: "paper",
      x: 0.012,
      y: 0.975,
      xanchor: "left",
      yanchor: "top",
      text: "Sweet Spot",
      showarrow: false,
      bgcolor: hasZeroSep
        ? tokens.isLight
          ? "rgba(236,253,245,0.9)"
          : "rgba(15,23,42,0.8)"
        : undefined,
      borderpad: hasZeroSep ? 2 : undefined,
      font: { size: 11, color: tokens.sweetSpotText },
    });
  } else if (candidateRows.length === 0) {
    xaxisCfg.showticklabels = false;
    xaxisCfg.showgrid = false;
    xaxisCfg.zeroline = false;
    yaxisCfg.showticklabels = false;
    yaxisCfg.showgrid = false;
    yaxisCfg.zeroline = false;
    annotations.push(emptyStateAnnotation(tokens));
  }

  const hoverLineColor = tokens.isLight ? "#0f172a" : "#f8fafc";
  traces.push({
    type: "scatter",
    mode: "lines+markers",
    name: "__hover_family_line",
    x: [],
    y: [],
    visible: false,
    showlegend: false,
    hoverinfo: "skip",
    line: { color: hoverLineColor, width: 2.5 },
    marker: { size: 13, symbol: "circle-open", color: hoverLineColor, line: { width: 2, color: hoverLineColor } },
  });
  const hoverState: HoverState = {
    hoverLineTraceIdx: traces.length - 1,
    scatterTraces,
    hoverLineColor,
    haloColor: tokens.plotBg,
    labelFamilies: placedLabelFamilies,
  };
  plotChart(
    divId,
    traces,
    {
      ...layoutBase,
      title: titleObj(title),
      xaxis: xaxisCfg,
      yaxis: yaxisCfg,
      shapes,
      images,
      annotations,
      legend: { orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" },
    },
    { responsive: true },
  );
  attachFamilyHover(divId, hoverState, opts.onModelClick);
}

export function renderCostTimeChart(
  divId: string,
  noteId: string | null,
  rows: PreprocessedRow[],
  timeKey: WaitMetricKey | string,
  scale: ScaleMode | string,
  includeZero: boolean,
  opts: TradeoffOptions = {},
): void {
  const search = (opts.search || "").trim().toLowerCase();
  const labelMode = opts.labelMode || "auto";
  const colorMode = opts.colorMode || "speed";
  const paretoOnly = Boolean(opts.paretoOnly);
  const tokens = opts.tokens || themeTokens("dark");
  const isLog = scale === "log";
  const matches = (r: PreprocessedRow) =>
    !search ||
    (r._nameLc ?? r.name.toLowerCase()).includes(search) ||
    (r._creatorLc ?? r.creator.toLowerCase()).includes(search);

  const withMetrics = rows.filter((r) => {
    const tv = r[timeKey];
    return (
      r.cost_per_task !== null &&
      r.cost_per_task !== undefined &&
      r.cost_per_task >= 0 &&
      typeof tv === "number" &&
      tv > 0 &&
      r.intelligence_index !== null &&
      r.intelligence_index !== undefined
    );
  });
  const posRows = withMetrics.filter((r) => (r.cost_per_task as number) > 0);
  const zeroRows = includeZero ? withMetrics.filter((r) => r.cost_per_task === 0) : [];
  const candidateRows = includeZero ? withMetrics : posRows;

  const frontier2D = paretoFrontierMinMin(candidateRows, "cost_per_task", timeKey);
  const frontier2DIdSet = new Set(frontier2D.map((r) => r.id));
  const frontier3D = paretoFrontier3D(candidateRows, "cost_per_task", timeKey, "intelligence_index");
  const frontier3DIdSet = new Set(frontier3D.map((r) => r.id));
  const focusIdSet = paretoOnly ? frontier3DIdSet : frontier2DIdSet;
  const pointOpacity = (list: PreprocessedRow[]) =>
    paretoOnly
      ? list.map((r) => (frontier3DIdSet.has(r.id) && matches(r) ? 1.0 : 0.1))
      : search
        ? list.map((r) => (matches(r) ? 0.95 : 0.16))
        : 0.86;

  const logFloor =
    posRows.length > 0 ? Math.min(...posRows.map((r) => r.cost_per_task as number)) * 0.35 : 0.0001;
  const plotX = (r: PreprocessedRow) =>
    isLog && r.cost_per_task === 0 ? logFloor : r.cost_per_task;

  const plottedXs = candidateRows
    .map(plotX)
    .filter((v): v is number => v !== null && v !== undefined && (!isLog || v > 0));
  const plottedYs = candidateRows
    .map((r) => readNum(r, timeKey))
    .filter((v): v is number => v !== null && (!isLog || v > 0));
  const xMinPlot = plottedXs.length ? Math.min(...plottedXs) : 0.01;
  const xMaxPlot = plottedXs.length ? Math.max(...plottedXs) : 1;
  const yMinPlot = plottedYs.length ? Math.min(...plottedYs) : 0.1;
  const yMaxPlot = plottedYs.length ? Math.max(...plottedYs) : 100;
  const bounds: Bounds = { xMin: xMinPlot, xMax: xMaxPlot, yMin: yMinPlot, yMax: yMaxPlot, plotX };

  const waitMeta = WAIT_METRICS[timeKey as WaitMetricKey] || WAIT_METRICS.e2e_s;
  if (noteId) {
    const noteEl = document.getElementById(noteId);
    if (noteEl) {
      const caveat =
        timeKey === "est_task_gen_s" ? " · Output-equiv upper bound; excludes $0 models." : "";
      if (paretoOnly) {
        noteEl.textContent = `Showing ${frontier3D.length} 3D Pareto models (of ${candidateRows.length} scored; ${frontier2D.length} on 2D Cost×Time frontier).${caveat}`;
      } else {
        const countDesc =
          zeroRows.length > 0 && isLog
            ? `${posRows.length} paid + ${zeroRows.length} $0 models (plotted at left-edge log floor)`
            : `${candidateRows.length} models plotted`;
        noteEl.textContent = `${countDesc}; ${frontier2D.length} on Cost×Time frontier (${frontier3D.length} on 3D II×Cost×Time Pareto). Lower-left is cheaper & faster.${caveat}`;
      }
    }
  }

  const gdEl = document.getElementById(divId);
  const containerW = gdEl && gdEl.clientWidth > 160 ? gdEl.clientWidth : 1120;
  const containerH = gdEl && gdEl.clientHeight > 160 ? gdEl.clientHeight : 540;
  const isCompact = containerW <= 640;

  const traces: PlotlyTrace[] = [];
  const scatterTraces: ScatterTraceHoverMeta[] = [];
  const isParetoLabeled = labelMode === "pareto";
  const paretoColor = colorMode === "creator" ? tokens.paretoCreator : tokens.paretoLine;
  traces.push({
    type: "scatter",
    mode: isParetoLabeled ? "lines+text" : "lines",
    name: "Cost×Time Frontier",
    legendrank: 100,
    x: frontier2D.map(plotX),
    y: frontier2D.map((r) => readNum(r, timeKey)),
    text: isParetoLabeled ? frontier2D.map((r) => shortLabel(r.name)) : undefined,
    textposition: isParetoLabeled
      ? frontier2D.map((r, i) =>
          edgeTextPos(normCoord(plotX(r) ?? 0, xMinPlot, xMaxPlot, isLog), i),
        )
      : undefined,
    textfont: isParetoLabeled ? { size: 10, color: tokens.paretoLabel } : undefined,
    hoverinfo: "skip",
    line: { color: paretoColor, width: 1.5, dash: "dot" },
  });

  const showFamilyLines = Boolean(opts.showFamilyLines);
  const topCreators = selectTopCreators(candidateRows, 9);
  const famColorMap = creatorColorMap(topCreators, tokens);
  if (showFamilyLines || colorMode === "creator") {
    appendFamilyLines(
      traces,
      candidateRows,
      topCreators,
      famColorMap,
      plotX,
      focusIdSet,
      paretoOnly,
      colorMode,
      timeKey,
    );
  }

  if (colorMode === "creator") {
    appendCreatorMarkers(
      traces,
      scatterTraces,
      candidateRows,
      topCreators,
      famColorMap,
      plotX,
      pointOpacity,
      focusIdSet,
      paretoOnly,
      tokens,
      timeKey,
    );
  } else {
    const iiVals = posRows.map((r) => r.intelligence_index as number);
    const paidOp = pointOpacity(posRows);
    const paidIdx = traces.length;
    traces.push({
      type: "scatter",
      mode: "markers",
      name: "Models",
      legendrank: 10,
      x: posRows.map(plotX),
      y: posRows.map((r) => readNum(r, timeKey)),
      customdata: posRows.map(makeCustomData),
      text: posRows.map((r) => r._hoverText ?? hoverText(r)),
      hoverinfo: "none",
      marker: {
        size: isCompact ? 9 : 10,
        opacity: paidOp,
        color: iiVals,
        colorscale: tokens.plasma,
        showscale: posRows.length > 0,
        colorbar: makeColorbarConfig("Intelligence Index", isCompact),
        line: { width: 1, color: tokens.markerStroke },
      },
    });
    scatterTraces.push({
      traceIdx: paidIdx,
      baseOpacity: paidOp,
      points: posRows.map((r) => makePointMeta(r, plotX, timeKey)),
    });
    appendZeroTrace(
      traces,
      scatterTraces,
      zeroRows,
      scale,
      plotX,
      pointOpacity,
      focusIdSet,
      paretoOnly,
      tokens,
      timeKey,
    );
  }

  if (frontier3D.length > 0 && !paretoOnly) {
    traces.push({
      type: "scatter",
      mode: "markers",
      name: "3D Pareto (II×Cost×Time)",
      legendrank: 90,
      x: frontier3D.map(plotX),
      y: frontier3D.map((r) => readNum(r, timeKey)),
      hoverinfo: "skip",
      marker: {
        size: isCompact ? 13 : 15,
        symbol: "circle-open",
        color: tokens.paretoLabel,
        line: { width: 1.5, color: tokens.paretoLabel },
      },
    });
  }

  const xaxisCfg: Record<string, unknown> = { title: "Cost per Task (USD)", type: scale, gridcolor: tokens.grid };
  if (isLog && plottedXs.length > 0) {
    const posMinPlot =
      posRows.length > 0 ? Math.min(...posRows.map((r) => r.cost_per_task as number)) : xMinPlot;
    const ticks = buildLogTicks(zeroRows.length > 0 ? posMinPlot : xMinPlot, xMaxPlot, true);
    if (zeroRows.length > 0) {
      if (ticks.tickvals.length === 0 || Math.log10(ticks.tickvals[0]) - Math.log10(logFloor) >= 0.22) {
        ticks.tickvals.unshift(logFloor);
        ticks.ticktext.unshift("$0");
      }
    }
    if (ticks.tickvals.length > 0) {
      xaxisCfg.tickmode = "array";
      xaxisCfg.tickvals = ticks.tickvals;
      xaxisCfg.ticktext = ticks.ticktext;
    }
    xaxisCfg.range = [Math.log10(xMinPlot) - 0.08, Math.log10(xMaxPlot) + 0.14];
  } else if (!isLog && plottedXs.length > 0) {
    const span = xMaxPlot - xMinPlot;
    xaxisCfg.range =
      span > 0 ? [xMinPlot - 0.05 * span, xMaxPlot * 1.15] : [xMinPlot - 0.1, xMaxPlot * 1.15 + 0.1];
  }

  const yaxisCfg: Record<string, unknown> = { title: waitMeta.label, type: scale, gridcolor: tokens.grid };
  if (isLog && plottedYs.length > 0) {
    const yTicks = buildLogTicks(yMinPlot, yMaxPlot, false);
    if (yTicks.tickvals.length > 0) {
      yaxisCfg.tickmode = "array";
      yaxisCfg.tickvals = yTicks.tickvals;
      yaxisCfg.ticktext = yTicks.ticktext;
    }
    yaxisCfg.range = [Math.log10(yMinPlot) - 0.08, Math.log10(yMaxPlot) + 0.12];
  } else if (!isLog && plottedYs.length > 0) {
    const ySpan = Math.max(0.5, yMaxPlot - yMinPlot);
    yaxisCfg.range = [Math.max(0, yMinPlot - 0.06 * ySpan), yMaxPlot + 0.08 * ySpan];
  }
  if (xaxisCfg.range) bounds.xRange = xaxisCfg.range as [number, number];
  if (yaxisCfg.range) bounds.yRange = yaxisCfg.range as [number, number];

  const legendItemCount = traces.filter((t) => t.showlegend !== false).length;
  const layoutBase = baseLayout(tokens);
  const marginT = legendTopMargin(legendItemCount, containerW, true);
  const marginB = isCompact && colorMode !== "creator" ? 112 : 56;
  const marginR = isCompact ? 16 : 28;
  const marginL = isCompact ? 50 : 64;
  layoutBase.margin = { l: marginL, r: marginR, t: marginT, b: marginB };
  layoutBase.hoverdistance = isCompact ? 22 : 14;
  const estPlotW = Math.max(200, containerW - marginL - (!isCompact && colorMode !== "creator" ? 105 : marginR));
  const estPlotH = Math.max(200, containerH - marginT - marginB);

  let annotations: Array<Record<string, unknown>> = [];
  let placedLabelFamilies: string[] = [];
  if (labelMode === "auto") {
    const built = buildFamilyAnnotations(
      candidateRows,
      "cost_per_task",
      scale,
      bounds,
      focusIdSet,
      search,
      matches,
      plotX,
      topCreators,
      famColorMap,
      tokens,
      estPlotW,
      estPlotH,
      timeKey,
      isLog,
    );
    annotations = built.annotations;
    placedLabelFamilies = built.placedLabelFamilies;
  }

  const ctShapes: Array<Record<string, unknown>> = [];
  const hasZeroSep = isLog && zeroRows.length > 0 && posRows.length > 0;
  if (hasZeroSep) {
    const posMinLog = Math.log10(Math.min(...posRows.map((r) => r.cost_per_task as number)));
    const sepX = 10 ** ((Math.log10(logFloor) + posMinLog) / 2);
    ctShapes.push({
      type: "line",
      xref: "x",
      yref: "paper",
      x0: sepX,
      x1: sepX,
      y0: 0,
      y1: 1,
      layer: "below",
      line: { color: tokens.border, width: 1, dash: "dot" },
    });
  }
  const images = candidateRows.length >= 4 ? buildSweetSpotImages(tokens, "bottom-left") : [];
  if (candidateRows.length >= 4) {
    annotations.push({
      xref: "paper",
      yref: "paper",
      x: 0.012,
      y: 0.025,
      xanchor: "left",
      yanchor: "bottom",
      text: "Sweet Spot",
      showarrow: false,
      bgcolor: hasZeroSep
        ? tokens.isLight
          ? "rgba(236,253,245,0.9)"
          : "rgba(15,23,42,0.8)"
        : undefined,
      borderpad: hasZeroSep ? 2 : undefined,
      font: { size: 11, color: tokens.sweetSpotText },
    });
  } else if (candidateRows.length === 0) {
    xaxisCfg.showticklabels = false;
    xaxisCfg.showgrid = false;
    xaxisCfg.zeroline = false;
    yaxisCfg.showticklabels = false;
    yaxisCfg.showgrid = false;
    yaxisCfg.zeroline = false;
    annotations.push(emptyStateAnnotation(tokens));
  }

  const hoverLineColor = tokens.isLight ? "#0f172a" : "#f8fafc";
  traces.push({
    type: "scatter",
    mode: "lines+markers",
    name: "__hover_family_line",
    x: [],
    y: [],
    visible: false,
    showlegend: false,
    hoverinfo: "skip",
    line: { color: hoverLineColor, width: 2.5 },
    marker: { size: 13, symbol: "circle-open", color: hoverLineColor, line: { width: 2, color: hoverLineColor } },
  });
  const hoverState: HoverState = {
    hoverLineTraceIdx: traces.length - 1,
    scatterTraces,
    hoverLineColor,
    haloColor: tokens.plotBg,
    labelFamilies: placedLabelFamilies,
  };
  const chartTitle = `Cost per Task vs. ${waitMeta.title} vs. ${colorMode === "creator" ? "Creator" : "Intelligence Index"}`;
  plotChart(
    divId,
    traces,
    {
      ...layoutBase,
      title: titleObj(chartTitle),
      xaxis: xaxisCfg,
      yaxis: yaxisCfg,
      shapes: ctShapes,
      images,
      annotations,
      legend: { orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" },
    },
    { responsive: true },
  );
  attachFamilyHover(divId, hoverState, opts.onModelClick);
}

export function renderCapabilities(
  rows: PreprocessedRow[],
  capabilities: CapabilityMeta[],
  tokens: ThemeTokens,
  opts: { search?: string } = {},
): void {
  const search = (opts.search || "").trim().toLowerCase();
  const matches = (r: PreprocessedRow) =>
    !search ||
    (r._nameLc ?? r.name.toLowerCase()).includes(search) ||
    (r._creatorLc ?? r.creator.toLowerCase()).includes(search);
  const scored = rows
    .map((r) => {
      const vals = capabilities
        .map((c) => r[c.key])
        .filter((v): v is number => v !== null && v !== undefined);
      return {
        row: r,
        count: vals.length,
        avg: vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : -1,
      };
    })
    .filter((x) => x.count > 0)
    .sort((a, b) => b.avg - a.avg)
    .slice(0, 25)
    .reverse();

  const el = document.getElementById("chart-capabilities");
  const nextHeight = computeCapabilitiesHeight(scored.length);
  if (el) el.style.height = `${nextHeight}px`;
  const containerW = el && el.clientWidth > 160 ? el.clientWidth : 1120;
  const isCompact = containerW <= 640;

  const capLabels = uniqueLabelMap(scored.map((s) => s.row));
  const yLabels = scored.map((s) => {
    const base = capLabels.get(s.row) || s.row.name;
    return search && matches(s.row) ? `▸ ${base}` : base;
  });
  const capMatchCount = search ? scored.filter((s) => matches(s.row)).length : 0;
  const noteEl = document.getElementById("note-capabilities");
  if (noteEl) {
    const baseNote =
      scored.length === 0
        ? "No capability index scores available for the current filters."
        : `Top ${scored.length} models by average score across Artificial Analysis's 6 Capability Indexes.`;
    noteEl.textContent = search
      ? `${baseNote} (${capMatchCount} match${capMatchCount === 1 ? "" : "es"} marked with ▸.)`
      : baseNote;
  }

  const hoverGrid = scored.map((s) =>
    capabilities.map((c) => {
      const v = s.row[c.key] as number | null | undefined;
      return `<b>${escHtml(s.row.name)}</b> (${escHtml(s.row.creator)})<br>${escHtml(c.label)}: ${fmtClean(v)}`;
    }),
  );
  const capAnnotations = scored.length === 0 ? [emptyStateAnnotation(tokens)] : [];
  plotChart(
    "chart-capabilities",
    [
      {
        type: "heatmap",
        x: capabilities.map((c) => c.label),
        y: yLabels,
        z: scored.map((s) => capabilities.map((c) => s.row[c.key])),
        text: hoverGrid,
        hovertemplate: "%{text}<extra></extra>",
        colorscale: tokens.capColorscale,
        colorbar: makeColorbarConfig("Score", isCompact),
        hoverongaps: false,
      },
    ],
    {
      ...baseLayout(tokens),
      title: titleObj(
        scored.length > 0 && scored.length < 25
          ? `6-Domain Capability Indexes (Top ${scored.length} Models)`
          : "6-Domain Capability Indexes (Top 25 Models)",
      ),
      margin: {
        l: isCompact ? 16 : 24,
        r: isCompact ? 16 : 28,
        t: 80,
        b: isCompact ? 124 : 80,
      },
      yaxis: { automargin: true },
      xaxis: { tickangle: isCompact ? -35 : 0 },
      annotations: capAnnotations,
    },
    { responsive: true },
  );
}

export function renderTimeline(
  rows: PreprocessedRow[],
  tokens: ThemeTokens,
  onModelClick?: (datum: ChartDatum, divId: string) => void,
  opts: { search?: string } = {},
): void {
  const search = (opts.search || "").trim().toLowerCase();
  const matches = (r: PreprocessedRow) =>
    !search ||
    (r._nameLc ?? r.name.toLowerCase()).includes(search) ||
    (r._creatorLc ?? r.creator.toLowerCase()).includes(search);
  const valid = rows
    .filter((r) => r.release_date && r.intelligence_index !== null && r.intelligence_index !== undefined)
    .sort(
      (a, b) =>
        (a.release_date as string).localeCompare(b.release_date as string) ||
        (a.intelligence_index as number) - (b.intelligence_index as number) ||
        a.name.localeCompare(b.name),
    );
  const topCreators = selectTopCreators(valid, 9);
  const colorMap = creatorColorMap(topCreators, tokens);
  const byGroup = new Map<string, PreprocessedRow[]>();
  for (const r of valid) {
    const grp = topCreators.includes(r.creator) ? r.creator : "Other";
    if (!byGroup.has(grp)) byGroup.set(grp, []);
    byGroup.get(grp)!.push(r);
  }
  const showCreatorLegend = byGroup.size > 1;
  const traces: PlotlyTrace[] = [...byGroup.entries()].map(([grp, items]) => ({
    type: "scatter",
    mode: "markers",
    name: grp,
    showlegend: showCreatorLegend,
    x: items.map((r) => r.release_date),
    y: items.map((r) => r.intelligence_index),
    text: items.map((r) => r._hoverText ?? hoverText(r)),
    customdata: items.map((r) => ({
      id: r.id,
      name: r.name,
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
    })),
    hoverinfo: "none",
    marker: {
      size: 9,
      color: colorMap.get(grp),
      opacity: search ? items.map((r) => (matches(r) ? 0.95 : 0.16)) : 0.86,
      line: { width: 1, color: tokens.markerStroke },
    },
  }));
  const maxByDate = new Map<string, number>();
  for (const r of valid) {
    const date = r.release_date as string;
    const ii = r.intelligence_index as number;
    const prev = maxByDate.get(date);
    if (prev === undefined || ii > prev) maxByDate.set(date, ii);
  }
  const frontier: Array<{ release_date: string; intelligence_index: number }> = [];
  let maxII = -Infinity;
  for (const [date, ii] of maxByDate.entries()) {
    if (ii > maxII) {
      maxII = ii;
      frontier.push({ release_date: date, intelligence_index: ii });
    }
  }
  if (frontier.length > 0) {
    const lastDate = valid[valid.length - 1].release_date as string;
    if (frontier[frontier.length - 1].release_date < lastDate) {
      frontier.push({ release_date: lastDate, intelligence_index: maxII });
    }
  }
  traces.push({
    type: "scatter",
    mode: "lines",
    name: "Cumulative Frontier",
    x: frontier.map((r) => r.release_date),
    y: frontier.map((r) => r.intelligence_index),
    line: { shape: "hv", color: tokens.paretoLine, width: 2 },
    hoverinfo: "skip",
  });
  const tlEl = document.getElementById("chart-timeline");
  const tlContainerW = tlEl && tlEl.clientWidth > 160 ? tlEl.clientWidth : 1120;
  const tlIsCompact = tlContainerW <= 640;
  const timelineLayout = baseLayout(tokens);
  timelineLayout.margin = {
    l: tlIsCompact ? 50 : 64,
    r: tlIsCompact ? 16 : 28,
    t: legendTopMargin(traces.filter((t) => t.showlegend !== false).length, tlContainerW, showCreatorLegend),
    b: 56,
  };
  timelineLayout.hoverdistance = tlIsCompact ? 22 : 14;
  const tlAnnotations = valid.length === 0 ? [emptyStateAnnotation(tokens)] : [];
  const dateSpanDays =
    valid.length >= 2
      ? (Date.parse(valid[valid.length - 1].release_date as string) -
          Date.parse(valid[0].release_date as string)) /
        86400000
      : 0;
  const tlTickFormat = dateSpanDays > 180 ? "%b %Y" : "%b %d, %Y";
  plotChart(
    "chart-timeline",
    traces,
    {
      ...timelineLayout,
      title: titleObj("Intelligence Frontier Over Time"),
      xaxis: { title: "Release Date", gridcolor: tokens.grid, tickformat: tlTickFormat },
      yaxis: { title: "Intelligence Index", gridcolor: tokens.grid },
      legend: { orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" },
      annotations: tlAnnotations,
    },
    { responsive: true },
  );
  const tgd = document.getElementById("chart-timeline") as PlotlyGraphDiv | null;
  if (tgd && typeof tgd.on === "function") {
    if (typeof tgd.removeAllListeners === "function") {
      tgd.removeAllListeners("plotly_hover");
      tgd.removeAllListeners("plotly_unhover");
      tgd.removeAllListeners("plotly_click");
    }
    tgd.on("plotly_hover", (ev) => {
      const pt = ev && ev.points && ev.points[0];
      const datum = pt && pt.customdata;
      if (!datum || tgd.__aaLastHoverId === (datum.id || datum.name)) return;
      tgd.__aaLastHoverId = datum.id || datum.name;
      setInspector("chart-timeline", datum);
    });
    tgd.on("plotly_unhover", () => {
      tgd.__aaLastHoverId = null;
      setInspector("chart-timeline", null);
    });
    tgd.on("plotly_click", (ev) => {
      const pt = ev && ev.points && ev.points[0];
      const datum = pt && pt.customdata;
      if (datum && typeof onModelClick === "function") {
        onModelClick(datum, "chart-timeline");
      }
    });
  }
}

export function renderLatencyAndCache(
  rows: PreprocessedRow[],
  tokens: ThemeTokens,
  opts: { search?: string } = {},
): void {
  const search = (opts.search || "").trim().toLowerCase();
  const matches = (r: PreprocessedRow) =>
    !search ||
    (r._nameLc ?? r.name.toLowerCase()).includes(search) ||
    (r._creatorLc ?? r.creator.toLowerCase()).includes(search);
  const waitTop = rows
    .filter(
      (r) =>
        r.ttft_s !== null &&
        r.ttft_s !== undefined &&
        r.thinking_wait_s !== null &&
        r.thinking_wait_s !== undefined &&
        r.thinking_wait_s > 0,
    )
    .sort((a, b) => (b.thinking_wait_s ?? 0) - (a.thinking_wait_s ?? 0) || (b.ttfat_s ?? 0) - (a.ttfat_s ?? 0))
    .slice(0, 15)
    .reverse();
  const cacheTop = rows
    .filter(
      (r) =>
        r.cache_discount_pct !== null &&
        r.cache_discount_pct !== undefined &&
        r.price_1m_input !== null &&
        r.price_1m_input > 0,
    )
    .sort((a, b) => (b.cache_discount_pct ?? 0) - (a.cache_discount_pct ?? 0))
    .slice(0, 15)
    .reverse();

  const lcEl = document.getElementById("chart-latency-cache");
  const lcDims = computeLatencyCacheLayout(waitTop.length, cacheTop.length);
  if (lcEl) lcEl.style.height = `${lcDims.height}px`;
  const lcContainerW = lcEl && lcEl.clientWidth > 160 ? lcEl.clientWidth : 1120;
  const lcIsCompact = lcContainerW <= 640;

  const waitLabels = uniqueLabelMap(waitTop);
  const cacheLabels = uniqueLabelMap(cacheTop);
  const barOpacity = (list: PreprocessedRow[]) =>
    search ? list.map((r) => (matches(r) ? 0.96 : 0.2)) : 0.92;
  const traces: PlotlyTrace[] = [
    {
      type: "bar",
      orientation: "h",
      name: "TTFT (s)",
      x: waitTop.map((r) => r.ttft_s),
      y: waitTop.map((r) => waitLabels.get(r)),
      text: waitTop.map(
        (r) => `<b>${escHtml(r.name)}</b> (${escHtml(r.creator)})<br>TTFT: ${formatDuration(r.ttft_s)}`,
      ),
      hovertemplate: "%{text}<extra></extra>",
      marker: { color: tokens.barTtft, opacity: barOpacity(waitTop) },
      xaxis: "x",
      yaxis: "y",
    },
    {
      type: "bar",
      orientation: "h",
      name: "Thinking Wait (TTFAT - TTFT, s)",
      x: waitTop.map((r) => r.thinking_wait_s),
      y: waitTop.map((r) => waitLabels.get(r)),
      text: waitTop.map(
        (r) =>
          `<b>${escHtml(r.name)}</b> (${escHtml(r.creator)})<br>Thinking wait: ${formatDuration(r.thinking_wait_s)} (TTFAT: ${formatDuration(r.ttfat_s)})`,
      ),
      hovertemplate: "%{text}<extra></extra>",
      marker: { color: tokens.barThinking, opacity: barOpacity(waitTop) },
      xaxis: "x",
      yaxis: "y",
    },
    {
      type: "bar",
      orientation: "h",
      name: "Cache Discount %",
      x: cacheTop.map((r) => r.cache_discount_pct),
      y: cacheTop.map((r) => cacheLabels.get(r)),
      text: cacheTop.map(
        (r) =>
          `<b>${escHtml(r.name)}</b> (${escHtml(r.creator)})<br>Cache discount: ${Number(r.cache_discount_pct).toFixed(1)}%`,
      ),
      hovertemplate: "%{text}<extra></extra>",
      marker: { color: tokens.barCache, opacity: barOpacity(cacheTop) },
      xaxis: "x2",
      yaxis: "y2",
    },
  ];
  const lcAnnotations =
    waitTop.length === 0 && cacheTop.length === 0 ? [emptyStateAnnotation(tokens)] : [];
  const unsplitWaitCount = rows.filter(
    (r) =>
      r.ttfat_s !== null &&
      r.ttfat_s !== undefined &&
      r.ttfat_s > 0 &&
      (r.ttft_s === null ||
        r.ttft_s === undefined ||
        r.thinking_wait_s === null ||
        r.thinking_wait_s === undefined ||
        r.thinking_wait_s <= 0),
  ).length;
  const lcNoteEl = document.getElementById("note-latency-cache");
  if (lcNoteEl) {
    const exclNote =
      unsplitWaitCount > 0
        ? ` (${unsplitWaitCount} model${unsplitWaitCount === 1 ? "" : "s"} with TTFAT omitted — TTFT missing or equals TTFAT)`
        : "";
    lcNoteEl.textContent = `Top: Thinking wait (TTFT to TTFAT, ${waitTop.length} shown${exclNote}). Bottom: Prompt-cache discount % (${cacheTop.length} shown with input > $0).`;
  }
  const waitTitlePart = waitTop.length < 15 ? `Top ${waitTop.length} split` : "Top 15 Thinking Wait";
  plotChart(
    "chart-latency-cache",
    traces,
    {
      ...baseLayout(tokens),
      barmode: "stack",
      title: titleObj(`Thinking Wait Breakdown (${waitTitlePart}) & Prompt-Cache Discount %`),
      margin: { l: lcIsCompact ? 16 : 24, r: lcIsCompact ? 16 : 28, t: lcIsCompact ? 104 : 88, b: 52 },
      xaxis: { domain: [0, 1], anchor: "y", title: "Seconds", gridcolor: tokens.grid },
      yaxis: { domain: lcDims.topDomain, anchor: "x", automargin: true },
      xaxis2: { domain: [0, 1], anchor: "y2", title: "Cache Discount (%)", gridcolor: tokens.grid },
      yaxis2: { domain: lcDims.bottomDomain, anchor: "x2", automargin: true },
      legend: { orientation: "h", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom" },
      annotations: lcAnnotations,
    },
    { responsive: true },
  );
}
