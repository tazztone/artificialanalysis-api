import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  computeCapabilitiesHeight,
  computeLatencyCacheLayout,
  renderCapabilities,
  renderCostTimeChart,
  renderLatencyAndCache,
  renderTimeline,
  renderTradeoff,
} from "../src/charts";
import { PLASMA_DARK, PLASMA_LIGHT } from "../src/constants";
import { preprocessRows } from "../src/data";
import { applyFamilyHoverVisual, computeFamilyHoverUpdate } from "../src/hover";
import { themeTokens } from "../src/theme";
import type { HoverState, PlotlyGraphDiv, PlotlyTrace } from "../src/types";
import {
  clearPlotlySpy,
  DEFAULT_CAPABILITIES,
  installPlotlySpy,
  makeModel,
  mountRealDom,
  sampleRows,
  type RecordedPlot,
} from "./fixtures";

let plots: Record<string, RecordedPlot>;

beforeEach(() => {
  mountRealDom();
  plots = installPlotlySpy(true);
});

afterEach(() => {
  clearPlotlySpy();
});

function findTrace(divId: string, predicate: (t: PlotlyTrace) => boolean): PlotlyTrace | undefined {
  return plots[divId]?.traces.find(predicate);
}

describe("renderTradeoff", () => {
  it("plots $0 models on log scale with log-floor tick and border-colored separator", () => {
    const rows = preprocessRows(sampleRows());
    rows[0].output_tps = 50;
    rows[0].ttft_s = 1;
    rows[0].ttfat_s = 1;
    const tokens = themeTokens("dark");

    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", true, true, { tokens });
    const zeroTrace = findTrace("chart-cost", (t) => String(t.name || "").includes("$0"));
    expect(zeroTrace).toBeDefined();
    expect((zeroTrace!.x as number[])[0]).toBeGreaterThan(0);
    const pareto = findTrace("chart-cost", (t) => String(t.name || "").includes("Pareto"));
    expect(pareto!.y).toEqual([20, 35]);
    const xaxis = plots["chart-cost"].layout.xaxis as { ticktext: string[] };
    expect(xaxis.ticktext[0]).toBe("$0");
    const shapes = plots["chart-cost"].layout.shapes as Array<{ line: { color: string } }>;
    expect(shapes).toHaveLength(1);
    expect(shapes[0].line.color).toBe("#334155");

    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", false, true, { tokens });
    expect(findTrace("chart-cost", (t) => String(t.name || "").includes("$0"))).toBeUndefined();

    // Non-cost wait chart retains $0 models even when includeZero=false
    renderTradeoff("chart-wait", "note-wait", rows, "ttfat_s", "TTFAT", "Wait", "log", false, false, { tokens });
    const waitModels = findTrace("chart-wait", (t) => t.name === "Models");
    expect([...(waitModels!.y as number[])].sort((a, b) => a - b)).toEqual([20, 35]);
  });

  it("splits null output_tps, uses plasma scale, and honors hoverinfo=none", () => {
    const noSpeed = makeModel({
      id: "no-speed",
      name: "No Speed",
      cost_per_task: 0.5,
      intelligence_index: 28,
      output_tps: null,
    });
    const rows = preprocessRows([...sampleRows(), noSpeed]);
    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", false, true);
    const main = findTrace("chart-cost", (t) => t.name === "Models")!;
    const marker = main.marker as { colorscale: unknown; size: number; opacity: number; color: unknown[] };
    expect(marker.colorscale).toEqual(PLASMA_DARK);
    expect(marker.size).toBe(10);
    expect(marker.opacity).toBeCloseTo(0.86);
    expect(marker.color).not.toContain(null);
    expect(main.hoverinfo).toBe("none");

    const ns = findTrace("chart-cost", (t) => t.name === "No speed data");
    expect(ns).toBeDefined();
    expect(ns!.x).toEqual([0.5]);
  });

  it("handles label modes, search dimming, sweet spot, and light theme", () => {
    const rows = preprocessRows([
      makeModel({ id: "1", name: "Alpha (High)", cost_per_task: 0.1, intelligence_index: 20 }),
      makeModel({ id: "2", name: "Beta", cost_per_task: 0.5, intelligence_index: 35 }),
      makeModel({ id: "3", name: "Gamma", cost_per_task: 0.8, intelligence_index: 45 }),
      makeModel({ id: "4", name: "Delta", cost_per_task: 5.0, intelligence_index: 55 }),
    ]);

    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", false, true, {
      labelMode: "auto",
      tokens: themeTokens("light"),
    });
    const main = findTrace("chart-cost", (t) => t.name === "Models")!;
    expect((main.marker as { colorscale: unknown }).colorscale).toEqual(PLASMA_LIGHT);
    expect(plots["chart-cost"].layout.plot_bgcolor).toBe("#ffffff");
    expect((plots["chart-cost"].layout.images as unknown[]).length).toBe(1);
    const anns = plots["chart-cost"].layout.annotations as Array<{ showarrow: boolean; text: string }>;
    expect(anns.some((a) => a.showarrow)).toBe(true);
    expect(anns.some((a) => a.text === "Sweet Spot")).toBe(true);

    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", false, true, {
      labelMode: "pareto",
    });
    expect(findTrace("chart-cost", (t) => t.name === "Pareto Frontier")!.mode).toBe("lines+text");

    renderTradeoff("chart-cost", "note-cost", rows, "cost_per_task", "Cost", "Cost", "log", false, true, {
      labelMode: "off",
      search: "Beta",
    });
    const offAnns = plots["chart-cost"].layout.annotations as Array<{ showarrow: boolean }>;
    expect(offAnns.filter((a) => a.showarrow)).toHaveLength(0);
    const ops = (findTrace("chart-cost", (t) => t.name === "Models")!.marker as { opacity: number[] }).opacity;
    expect(ops).toContain(0.16);
    expect(ops).toContain(0.95);
  });

  it("escapes XSS payloads in tooltip text and supports colorMode=time", () => {
    const xss = makeModel({
      id: "x1",
      name: "<script>alert(1)</script> & Co",
      creator: 'Bad<Creator>&"\'',
      intelligence_index: -0.5,
      output_tps: -5,
      e2e_s: 12,
    });
    renderTradeoff("chart-cost", "note-cost", preprocessRows([xss]), "cost_per_task", "Cost", "Cost", "log", false, true, {
      colorMode: "time",
      waitMetric: "e2e_s",
    });
    const main = findTrace("chart-cost", (t) => t.name === "Models")!;
    const tip = (main.text as string[])[0];
    expect(tip).not.toContain("<script>");
    expect(tip).toContain("&lt;script&gt;alert(1)&lt;/script&gt; &amp; Co");
    expect((main.marker as { reversescale: boolean }).reversescale).toBe(true);
  });
});

describe("renderCostTimeChart", () => {
  it("plots Cost vs. Time with 2D min-min frontier, II coloring, 3D Pareto rings, and no mirror note", () => {
    const rows = preprocessRows([
      makeModel({ id: "a", name: "Cheap Slow", cost_per_task: 0.2, intelligence_index: 30, e2e_s: 60 }),
      makeModel({ id: "b", name: "Mid Fast", cost_per_task: 1.0, intelligence_index: 45, e2e_s: 5 }),
      makeModel({ id: "c", name: "Dominated", cost_per_task: 2.0, intelligence_index: 40, e2e_s: 20 }),
      makeModel({ id: "d", name: "Smart", cost_per_task: 5.0, intelligence_index: 60, e2e_s: 15 }),
    ]);
    renderCostTimeChart("chart-cost-time", "note-cost-time", rows, "e2e_s", "log", false, {
      paretoOnly: false,
      colorMode: "speed",
    });
    const frontier = findTrace("chart-cost-time", (t) => t.name === "Cost×Time Frontier")!;
    expect(frontier.x).toEqual([0.2, 1.0]);
    expect(frontier.y).toEqual([60, 5]);
    const main = findTrace("chart-cost-time", (t) => t.name === "Models")!;
    expect(main.y).toEqual([60, 5, 20, 15]);
    expect((main.marker as { color: number[] }).color).toEqual([30, 45, 40, 60]);
    expect(findTrace("chart-cost-time", (t) => String(t.name).includes("3D Pareto"))).toBeDefined();
    expect((plots["chart-cost-time"].layout.yaxis as { type: string }).type).toBe("log");
    const anns = plots["chart-cost-time"].layout.annotations as Array<{ text: string; yanchor?: string }>;
    const sweet = anns.find((a) => a.text === "Sweet Spot")!;
    expect(sweet.yanchor).toBe("bottom");

    // paretoOnly dims dominated model and hides duplicate 3D ring overlay
    renderCostTimeChart("chart-cost-time", "note-cost-time", rows, "e2e_s", "log", false, {
      paretoOnly: true,
      colorMode: "speed",
    });
    const focused = findTrace("chart-cost-time", (t) => t.name === "Models")!;
    expect((focused.marker as { opacity: number[] }).opacity).toEqual([1, 1, 0.1, 1]);
    expect(findTrace("chart-cost-time", (t) => String(t.name).includes("3D Pareto"))).toBeUndefined();
    expect(document.getElementById("note-cost-time")!.textContent).toContain("3D Pareto");

    // Creator mode plots distinct Cost vs. Time axes with no mirror disclaimer
    renderCostTimeChart("chart-cost-time", "note-cost-time", rows, "e2e_s", "log", false, {
      colorMode: "creator",
    });
    expect(document.getElementById("note-cost-time")!.textContent).not.toContain("mirrors Cost/Task");

    // Empty state hides ticks and grid
    renderCostTimeChart("chart-cost-time", "note-cost-time", [], "e2e_s", "log", false);
    expect((plots["chart-cost-time"].layout.xaxis as { showticklabels: boolean }).showticklabels).toBe(false);
    expect((plots["chart-cost-time"].layout.yaxis as { showgrid: boolean }).showgrid).toBe(false);
  });
});

describe("renderCapabilities, renderTimeline, and renderLatencyAndCache", () => {
  it("disambiguates duplicate capability labels, sizes dynamically, highlights search, and supports empty state", () => {
    const rows = preprocessRows([
      makeModel({ id: "1", name: "Shared", creator: "Alpha", cap_finance: 30 }),
      makeModel({ id: "2", name: "Shared", creator: "Beta", cap_finance: 35 }),
    ]);
    renderCapabilities(rows, DEFAULT_CAPABILITIES, themeTokens("dark"), { search: "Beta" });
    const y = plots["chart-capabilities"].traces[0].y as string[];
    expect(y).toEqual(["Shared (Alpha)", "▸ Shared (Beta)"]);
    expect(document.getElementById("chart-capabilities")!.style.height).toBe(`${computeCapabilitiesHeight(2)}px`);
    expect(document.getElementById("note-capabilities")!.textContent).toContain("1 match");

    renderCapabilities([], DEFAULT_CAPABILITIES, themeTokens("dark"));
    expect(document.getElementById("chart-capabilities")!.style.height).toBe("220px");
    expect((plots["chart-capabilities"].layout.annotations as Array<{ text: string }>)[0].text).toBe(
      "No models match current filters",
    );
  });

  it("computes deterministic same-date timeline frontier extending to latest release", () => {
    const mLow = makeModel({ id: "1", name: "Low", release_date: "2026-09-01", intelligence_index: 10 });
    const mHigh = makeModel({ id: "2", name: "High", release_date: "2026-09-01", intelligence_index: 25 });
    const mLater = makeModel({ id: "3", name: "Later", release_date: "2026-10-01", intelligence_index: 18 });
    renderTimeline(preprocessRows([mLow, mHigh, mLater]), themeTokens("dark"));
    const fA = findTrace("chart-timeline", (t) => String(t.name).includes("Frontier"))!;
    renderTimeline(preprocessRows([mHigh, mLow, mLater]), themeTokens("dark"));
    const fB = findTrace("chart-timeline", (t) => String(t.name).includes("Frontier"))!;
    expect(fA.x).toEqual(["2026-09-01", "2026-10-01"]);
    expect(fA.y).toEqual([25, 25]);
    expect(fA.x).toEqual(fB.x);
  });

  it("sorts latency chart by thinking_wait_s, adjusts height dynamically, and dims non-matching bars on search", () => {
    const pureTtft = makeModel({
      id: "1",
      name: "Pure TTFT",
      ttft_s: 100,
      ttfat_s: 100,
      thinking_wait_s: 0,
    });
    const thinker = makeModel({
      id: "2",
      name: "Heavy Thinker",
      ttft_s: 2,
      ttfat_s: 42,
      thinking_wait_s: 40,
      price_1m_input: 2,
      cache_discount_pct: 50,
    });
    const other = makeModel({
      id: "3",
      name: "Other Model",
      ttft_s: 1,
      ttfat_s: 11,
      thinking_wait_s: 10,
      price_1m_input: 2,
      cache_discount_pct: 40,
    });
    renderLatencyAndCache(preprocessRows([pureTtft, thinker, other]), themeTokens("dark"), { search: "Heavy" });
    const thinkTrace = findTrace("chart-latency-cache", (t) => String(t.name).includes("Thinking Wait"))!;
    expect((thinkTrace.y as string[]).at(-1)).toBe("Heavy Thinker");
    expect((thinkTrace.marker as { opacity: number[] }).opacity).toEqual([0.2, 0.96]);
    expect(thinkTrace.hovertemplate).toBe("%{text}<extra></extra>");
    expect(document.getElementById("chart-latency-cache")!.style.height).toBe(
      `${computeLatencyCacheLayout(2, 2).height}px`,
    );
    expect(computeCapabilitiesHeight(0)).toBe(220);
    expect(computeCapabilitiesHeight(25)).toBe(680);
    expect(computeLatencyCacheLayout(0, 0).height).toBe(220);
    expect(computeLatencyCacheLayout(15, 15).height).toBe(860);
  });
});

describe("family hover overlay", () => {
  it("computes effort-ordered hover line and renders SVG overlay cleanly", () => {
    const fk = JSON.stringify(["OpenAI", "GPT-5"]);
    const hoverState: HoverState = {
      hoverLineTraceIdx: 1,
      hoverLineColor: "#f8fafc",
      haloColor: "#0f172a",
      labelFamilies: [fk, JSON.stringify(["Anthropic", "Claude"])],
      scatterTraces: [
        {
          traceIdx: 0,
          baseOpacity: 0.86,
          points: [
            { x: 1, y: 40, familyKey: fk, isReasoning: true, rank: 1, tag: "L" },
            { x: 2, y: 50, familyKey: fk, isReasoning: true, rank: 3, tag: "H" },
            { x: 3, y: 45, familyKey: JSON.stringify(["Anthropic", "Claude"]), isReasoning: false, rank: -1, tag: null },
          ],
        },
      ],
    };
    const upd = computeFamilyHoverUpdate(hoverState, {
      id: "1",
      name: "GPT-5 (Low)",
      creator: "OpenAI",
      familyKey: fk,
      release_date: null,
      intelligence_index: 40,
      cost_per_task: 1,
      blended_price_3_to_1: 1,
      output_tps: 60,
      ttfat_s: 2,
      ttft_s: 1,
      e2e_s: 5,
      out_equiv_tokens_k: 100,
      est_task_gen_s: 1000,
    });
    expect(upd.lineVisible).toBe(true);
    expect(upd.lineX).toEqual([1, 2]);
    expect(upd.lineTags).toEqual(["L", "H"]);
    expect(upd.opacities[0]).toEqual([1, 1, 0.12]);

    const gd = document.createElement("div") as PlotlyGraphDiv;
    gd.innerHTML =
      '<svg><g class="scatterlayer"><g class="trace"><path class="point"></path><path class="point"></path><path class="point"></path></g></g><g class="infolayer"><g class="annotation" data-index="0"></g><g class="annotation" data-index="1"></g></g></svg>';
    const traceG = gd.querySelector("g.trace") as unknown as { __data__: unknown };
    traceG.__data__ = [{ trace: { index: 0, mode: "markers", name: "Models" } }];
    gd.querySelectorAll("path.point").forEach((el, i) => {
      (el as unknown as { __data__: { i: number } }).__data__ = { i };
    });
    gd._fullLayout = {
      xaxis: { type: "linear", d2p: (v) => Number(v) * 100 },
      yaxis: { type: "linear", d2p: (v) => 300 - Number(v) * 4 },
    };

    const ok = applyFamilyHoverVisual(gd, hoverState, {
      id: "1",
      name: "GPT-5 (Low)",
      creator: "OpenAI",
      familyKey: fk,
      release_date: null,
      intelligence_index: 40,
      cost_per_task: 1,
      blended_price_3_to_1: 1,
      output_tps: 60,
      ttfat_s: 2,
      ttft_s: 1,
      e2e_s: 5,
      out_equiv_tokens_k: 100,
      est_task_gen_s: 1000,
    });
    expect(ok).toBe(true);
    const overlay = gd.querySelector(".aa-hover-family-layer")!;
    expect(overlay.querySelectorAll("path")).toHaveLength(1);
    expect(overlay.querySelectorAll("circle")).toHaveLength(2);
    expect(Array.from(overlay.querySelectorAll("text")).map((t) => t.textContent)).toEqual(["L", "H"]);

    // Clearing removes overlay shapes and restores annotation opacity
    applyFamilyHoverVisual(gd, hoverState, null);
    expect(overlay.children).toHaveLength(0);
    expect((gd.querySelectorAll(".annotation")[1] as SVGElement).style.opacity).toBe("");
  });
});
