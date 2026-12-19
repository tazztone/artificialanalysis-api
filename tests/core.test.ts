import { beforeEach, describe, expect, it } from "vitest";
import {
  buildLogTicks,
  computeSpeedBounds,
  paretoFrontier,
  paretoFrontier3D,
  paretoFrontierMinMin,
  parseEffortVariant,
  preprocessRows,
  sortModelRows,
} from "../src/data";
import {
  applyFiltersAndExclusions,
  isCreatorAllowedByPreset,
  loadCustomPresets,
  loadSavedTheme,
  parseExcludeTerms,
  parseFilterStateHash,
  removeExcludeTerm,
  saveCustomPresets,
  saveTheme,
  serializeFilterState,
} from "../src/filters";
import {
  buildFilteredCsv,
  csvEscape,
  escHtml,
  fmt,
  fmtClean,
  formatDuration,
  formatInspectorData,
  formatSyncTime,
  formatTokensK,
  shortLabel,
  uniqueLabelMap,
} from "../src/format";
import {
  buildFamilyLabelCandidates,
  placeFamilyLabels,
  placeLabels,
  segIntersectsBox,
  segIntersectsSeg,
} from "../src/labels";
import { creatorColorMap, selectTopCreators, themeTokens } from "../src/theme";
import { makeModel, sampleRows } from "./fixtures";

describe("effort parsing and preprocessing", () => {
  it("ranks reasoning effort variants and ignores non-reasoning / date tags", () => {
    const low = parseEffortVariant("Claude Fable 5.2 (Low)");
    const xhigh = parseEffortVariant("Claude Fable 5.2 (Xhigh)");
    const maxFb = parseEffortVariant("Claude Fable 5.2 (Max, Default Fallback)");
    const nonR = parseEffortVariant("GPT-6.1 Terra (Non-reasoning)");
    const rTag = parseEffortVariant("GPT-6 Luna (Reasoning)");
    const qwenDate = parseEffortVariant("Qwen3.8 Max (0902)");

    expect(low.family).toBe("Claude Fable 5.2");
    expect(low.isReasoning).toBe(true);
    expect(low.rank).toBe(1);
    expect(xhigh.rank).toBe(4);
    expect(maxFb.family).toBe("Claude Fable 5.2");
    expect(maxFb.rank).toBe(5);
    expect(low.rank).toBeLessThan(xhigh.rank);
    expect(xhigh.rank).toBeLessThan(maxFb.rank);

    expect(nonR.family).toBe("GPT-6.1 Terra");
    expect(nonR.isReasoning).toBe(false);
    expect(rTag.family).toBe("GPT-6 Luna");
    expect(rTag.isReasoning).toBe(true);
    expect(rTag.rank).toBe(3);
    expect(qwenDate.family).toBe("Qwen3.8 Max (0902)");
    expect(qwenDate.isReasoning).toBe(false);
  });

  it("derives missing token proxies and est_500_tok_s during preprocessing", () => {
    const raw = makeModel({
      id: "m1",
      name: "Derived Model (High)",
      cost_per_task: 2.0,
      price_1m_output: 10.0,
      output_tps: 100.0,
      ttfat_s: 4.0,
    });
    delete (raw as Record<string, unknown>).out_equiv_tokens_k;
    delete (raw as Record<string, unknown>).est_task_gen_s;
    const [row] = preprocessRows([raw]);
    expect(row.out_equiv_tokens_k).toBe(200);
    expect(row.est_task_gen_s).toBe(2000);
    expect(row.est_500_tok_s).toBeCloseTo(9.0, 5);
    expect(row._pv?.rank).toBe(3);
    expect(row._nameLc).toBe("derived model (high)");
  });
});

describe("Pareto frontiers", () => {
  it("computes 2D min-x / max-y frontier with ties", () => {
    const pts = [
      { name: "null-x", x: null, y: 99 },
      { name: "neg-x", x: -1, y: 99 },
      { name: "free", x: 0, y: 15 },
      { name: "tie-low", x: 1, y: 20 },
      { name: "tie-high", x: 1, y: 30 },
      { name: "dominated", x: 2, y: 25 },
      { name: "best", x: 2, y: 40 },
    ];
    expect(paretoFrontier(pts, "x", "y").map((p) => p.name)).toEqual(["free", "tie-high", "best"]);
  });

  it("computes 2D min-min and 3D II x Cost x Time Pareto frontiers", () => {
    const pts = [
      { id: "a", cost: 1, time: 10, ii: 50 },
      { id: "b", cost: 1, time: 20, ii: 50 }, // dominated by a
      { id: "c", cost: 0.5, time: 30, ii: 40 }, // cheapest
      { id: "d", cost: 2, time: 5, ii: 45 }, // fastest
      { id: "e", cost: 3, time: 25, ii: 60 }, // smartest
    ];
    expect(paretoFrontierMinMin(pts, "cost", "time").map((p) => p.id)).toEqual(["c", "a", "d"]);
    expect(paretoFrontier3D(pts, "cost", "time", "ii").map((p) => p.id).sort()).toEqual(["a", "c", "d", "e"]);
  });
});

describe("ticks, bounds, formatting, and CSV", () => {
  it("spaces log ticks cleanly for costs and durations", () => {
    const costTicks = buildLogTicks(0.01, 100, true);
    expect(costTicks.tickvals.length).toBeGreaterThanOrEqual(4);
    expect(costTicks.ticktext.every((t) => t.startsWith("$"))).toBe(true);
    for (let i = 1; i < costTicks.tickvals.length; i++) {
      expect(Math.log10(costTicks.tickvals[i]) - Math.log10(costTicks.tickvals[i - 1])).toBeGreaterThanOrEqual(0.259);
    }

    const timeTicks = buildLogTicks(0.2, 50, false);
    expect(timeTicks.ticktext.every((t) => t.endsWith("s"))).toBe(true);

    const longTimeTicks = buildLogTicks(10, 7200, false);
    expect(longTimeTicks.ticktext.some((t) => t.endsWith("h") || t.endsWith("m"))).toBe(true);
  });

  it("clamps speed bounds to p5-p95 only with >= 10 values", () => {
    expect(computeSpeedBounds([1, 2, 3, 4, 5])).toBeNull();
    const vals = [1, ...Array.from({ length: 23 }, (_, i) => 10 + i * 5), 9999];
    const b = computeSpeedBounds(vals);
    expect(b).not.toBeNull();
    expect(b!.cmin).toBeGreaterThan(1);
    expect(b!.cmax).toBeLessThan(9999);
  });

  it("formats values, escapes HTML, disambiguates labels, and builds CSV", () => {
    expect(shortLabel("Claude Fable 5.2 (Max, Default Fallback)")).toBe("Claude Fable 5.2 (Max)");
    expect(escHtml('<script>&"\'')).toBe("&lt;script&gt;&amp;&quot;&#39;");
    expect(fmt(-0.5)).toBe("-0.5000");
    expect(fmt(-5, " tok/s")).toBe("-5.00 tok/s");
    expect(fmtClean(40)).toBe("40");
    expect(fmtClean(40.123)).toBe("40.12");
    expect(formatDuration(0.5)).toBe("0.50s");
    expect(formatDuration(180)).toBe("3.0m");
    expect(formatDuration(7200)).toBe("2.0h");
    expect(formatTokensK(125)).toBe("125k");
    expect(formatTokensK(1250)).toBe("1.25M");
    expect(formatSyncTime("2026-11-24T15:05:00+00:00")).toBe("2026-11-24 15:05 UTC");

    const rows = [
      makeModel({ id: "1", name: "Shared", creator: "Alpha" }),
      makeModel({ id: "2", name: "Shared", creator: "Beta" }),
      makeModel({ id: "3", name: "Shared", creator: "Beta" }),
    ];
    const labels = uniqueLabelMap(rows);
    expect(labels.get(rows[0])).toBe("Shared (Alpha)");
    expect(labels.get(rows[1])).toBe("Shared (Beta) [2]");
    expect(labels.get(rows[2])).toBe("Shared (Beta) [3]");

    const info = formatInspectorData(rows[0], true);
    expect(info).toContain("Pinned");
    expect(info).toContain("E2E:");
    expect(info).toContain("Out-Equiv Tok:");

    expect(csvEscape('a, "b"\nc')).toBe('"a, ""b""\nc"');
    const csv = buildFilteredCsv(sampleRows());
    expect(csv).toContain("E2E (s)");
    expect(csv).toContain("Out-Equiv Tok/Task (k)");
    expect(csv).toContain("Est. Task Gen* (s)");
    expect(csv.split("\r\n")).toHaveLength(3);
  });

  it("sorts rows with nulls last", () => {
    const rows = [
      makeModel({ id: "1", name: "NullA", intelligence_index: null }),
      makeModel({ id: "2", name: "Low", intelligence_index: 20 }),
      makeModel({ id: "3", name: "High", intelligence_index: 50 }),
    ];
    expect(sortModelRows(rows, "intelligence_index", "desc").map((r) => r.name)).toEqual(["High", "Low", "NullA"]);
    expect(sortModelRows(rows, "intelligence_index", "asc").map((r) => r.name)).toEqual(["Low", "High", "NullA"]);
  });
});

describe("creator palettes and theme tokens", () => {
  it("prioritizes AA frontier labs and defines border token", () => {
    const labs = ["OpenAI", "Anthropic", "Google", "Meta", "Kimi", "Alibaba", "SpaceXAI", "DeepSeek", "Z AI"];
    const rows = [
      ...["Zed1", "Zed2", "Zed3", "Zed4"].flatMap((c) => Array.from({ length: 10 }, () => ({ creator: c }))),
      ...labs.map((creator) => ({ creator })),
    ];
    expect(selectTopCreators(rows, 9)).toEqual(labs);
    const lightMap = creatorColorMap(labs, { isLight: true });
    const darkMap = creatorColorMap(labs, { isLight: false });
    expect(lightMap.get("OpenAI")).toBe("#111827");
    expect(darkMap.get("OpenAI")).toBe("#f8fafc");
    expect(themeTokens("dark").border).toBe("#334155");
    expect(themeTokens("light").border).toBe("#cbd5e1");
  });
});

describe("filters, presets, hash state, and storage", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("parses quoted exclude terms and removes single term cleanly", () => {
    expect(parseExcludeTerms('Alpha, "Model, Max", beta')).toEqual(["alpha", "model, max", "beta"]);
    expect(removeExcludeTerm('Alpha, "Model, Max", beta', "model, max")).toBe("alpha, beta");
  });

  it("applies presets, custom presets, provider exclusions, and substring terms", () => {
    const rows = preprocessRows([
      makeModel({ id: "1", name: "GPT-5 (High)", creator: "OpenAI", intelligence_index: 60, cost_per_task: 1 }),
      makeModel({ id: "2", name: "Zero (High)", creator: "OpenAI", intelligence_index: 50, cost_per_task: 0, blended_price_3_to_1: 0 }),
      makeModel({ id: "3", name: "Acme Basic", creator: "Acme", intelligence_index: 40, cost_per_task: 0.5 }),
      makeModel({ id: "4", name: "DeepSeek R (Low)", creator: "DeepSeek", intelligence_index: 45, cost_per_task: 0.2 }),
    ]);
    expect(applyFiltersAndExclusions(rows, { preset: "big3" }).map((r) => r.id)).toEqual(["1", "2"]);
    expect(applyFiltersAndExclusions(rows, { preset: "challengers" }).map((r) => r.id)).toEqual(["3", "4"]);
    expect(applyFiltersAndExclusions(rows, { preset: "reasoning_only" }).map((r) => r.id)).toEqual(["1", "2"]);
    expect(applyFiltersAndExclusions(rows, { preset: "paid_frontier" }).map((r) => r.id)).toEqual(["1", "4"]);
    expect(applyFiltersAndExclusions(rows, { excludeTerms: "deepseek" }).map((r) => r.id)).toEqual(["1", "2", "3"]);
    expect(
      applyFiltersAndExclusions(rows, {
        preset: "custom:my",
        customPresets: { my: { excludedProviders: ["Acme"], excludeTerms: "zero" } },
      }).map((r) => r.id),
    ).toEqual(["1", "4"]);
    expect(isCreatorAllowedByPreset("OpenAI", "big3")).toBe(true);
    expect(isCreatorAllowedByPreset("Acme", "big3")).toBe(false);
  });

  it("roundtrips URL hash state and persists theme and custom presets", () => {
    const hash = serializeFilterState({
      creator: "OpenAI",
      minDate: "2026-01-01",
      minII: 50,
      search: "GPT",
      scale: "linear",
      zero: true,
      wait: "ttfat_s",
      color: "creator",
      labels: "pareto",
      lines: false,
      pareto: true,
      preset: "big3",
      theme: "light",
      exclude: "mini, turbo",
      exclProv: ["Acme", "Beta"],
    });
    expect(parseFilterStateHash(hash)).toEqual({
      creator: "OpenAI",
      minDate: "2026-01-01",
      minII: "50",
      search: "GPT",
      scale: "linear",
      zero: true,
      wait: "ttfat_s",
      color: "creator",
      labels: "pareto",
      lines: false,
      pareto: true,
      preset: "big3",
      theme: "light",
      exclude: "mini, turbo",
      exclProv: ["Acme", "Beta"],
    });

    expect(loadSavedTheme()).toBeNull();
    saveTheme("light");
    expect(loadSavedTheme()).toBe("light");

    expect(saveCustomPresets({ fav: { excludedProviders: ["Acme"], excludeTerms: "x" } })).toBe(true);
    expect(loadCustomPresets()).toEqual({ fav: { excludedProviders: ["Acme"], excludeTerms: "x" } });
  });
});

describe("label placement geometry", () => {
  it("detects segment intersections and places non-overlapping labels", () => {
    expect(segIntersectsSeg(0, 0, 10, 10, 0, 10, 10, 0)).toBe(true);
    expect(segIntersectsSeg(0, 0, 10, 0, 0, 5, 10, 5)).toBe(false);
    expect(segIntersectsBox(0, 5, 20, 5, { x0: 8, x1: 12, y0: 2, y1: 8 })).toBe(true);
    expect(segIntersectsBox(0, 20, 20, 20, { x0: 8, x1: 12, y0: 2, y1: 8 })).toBe(false);

    const rows = preprocessRows([
      makeModel({ id: "m1", name: "Fam A (Low)", creator: "OpenAI", intelligence_index: 30, cost_per_task: 0.2 }),
      makeModel({ id: "m2", name: "Fam A (High)", creator: "OpenAI", intelligence_index: 55, cost_per_task: 2.0 }),
      makeModel({ id: "m3", name: "Fam B", creator: "Anthropic", intelligence_index: 54, cost_per_task: 2.2 }),
    ]);
    const bounds = { xMin: 0.2, xMax: 2.2, yMin: 30, yMax: 55, plotX: (r: (typeof rows)[number]) => r.cost_per_task };
    const simple = placeLabels(rows, "cost_per_task", "intelligence_index", "log", bounds, rows, new Set(["m2"]));
    expect(simple.length).toBeGreaterThanOrEqual(2);

    const candidates = buildFamilyLabelCandidates(rows, new Set(["m2"]), "", () => true, (r) => r.cost_per_task);
    expect(candidates).toHaveLength(2);
    expect(candidates[0].anchors.length).toBeGreaterThanOrEqual(2);
    const placed = placeFamilyLabels(candidates, "cost_per_task", "intelligence_index", "log", bounds, rows, {
      plotW: 900,
      plotH: 400,
    });
    expect(placed).toHaveLength(2);
  });
});
