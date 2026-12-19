import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pinnedByChart } from "../src/hover";
import { init } from "../src/main";
import type { PlotlyGraphDiv } from "../src/types";
import {
  clearPlotlySpy,
  installPlotlySpy,
  makeModel,
  makePayload,
  mountRealDom,
  sampleRows,
  type RecordedPlot,
} from "./fixtures";

let plots: Record<string, RecordedPlot>;

beforeEach(() => {
  localStorage.clear();
  history.replaceState(null, "", "/");
  pinnedByChart.clear();
  mountRealDom();
  plots = installPlotlySpy(true);
});

afterEach(() => {
  clearPlotlySpy();
  pinnedByChart.clear();
});

describe("dashboard init and interactive flows", () => {
  it("falls back to est_task_gen_s and hides E2E column when API omits E2E", () => {
    const row = makeModel({ id: "1", name: "NoE2E", e2e_s: null });
    init(makePayload([row]));
    const waitSel = document.getElementById("wait-metric") as HTMLSelectElement;
    expect(waitSel.value).toBe("est_task_gen_s");
    const e2eOpt = Array.from(waitSel.options).find((o) => o.value === "e2e_s")!;
    expect(e2eOpt.disabled).toBe(true);
    const e2eTh = document.querySelector<HTMLTableCellElement>('th[data-col="e2e_s"]')!;
    expect(e2eTh.hidden).toBe(true);
  });

  it("supports custom preset save/apply/delete, chips, and reset", () => {
    const rows = [
      makeModel({ id: "1", name: "Model, Alpha", creator: "OpenAI", intelligence_index: 55 }),
      makeModel({ id: "2", name: "Beta Model", creator: "Anthropic", intelligence_index: 45 }),
    ];
    init(makePayload(rows));
    expect(document.getElementById("model-count-badge")!.textContent).toBe("2/2 models · 2 plotted");

    // Save custom preset hiding Beta Model
    const exclInput = document.getElementById("exclude-models") as HTMLInputElement;
    exclInput.value = "Beta";
    exclInput.dispatchEvent(new Event("input"));
    const saveName = document.getElementById("save-preset-name") as HTMLInputElement;
    saveName.value = "no-beta";
    document.getElementById("save-preset-btn")!.click();

    const presetSel = document.getElementById("preset-filter") as HTMLSelectElement;
    expect(presetSel.value).toBe("custom:no-beta");
    expect((document.getElementById("delete-preset-btn") as HTMLButtonElement).disabled).toBe(false);
    expect(document.getElementById("active-filters-bar")!.hidden).toBe(false);

    // Reset restores defaults
    document.getElementById("reset-filters")!.click();
    expect(presetSel.value).toBe("__NONE__");
    expect(exclInput.value).toBe("");
    expect(document.getElementById("model-count-badge")!.textContent).toBe("2/2 models · 2 plotted");

    // Re-apply custom preset and delete it
    presetSel.value = "custom:no-beta";
    presetSel.dispatchEvent(new Event("change"));
    expect(exclInput.value).toBe("Beta");
    document.getElementById("delete-preset-btn")!.click();
    expect(presetSel.value).toBe("__NONE__");
    expect(JSON.parse(localStorage.getItem("aa_free_tier_custom_presets_v1") || "{}")).toEqual({});
  });

  it("pins inspector on Plotly click, supports Escape unpin, and focuses search on /", () => {
    const row = makeModel({ id: "1", name: "GPT-5 (High)", creator: "OpenAI", intelligence_index: 60 });
    init(makePayload([row]));

    const costDiv = document.getElementById("chart-cost") as PlotlyGraphDiv & {
      listeners: Record<string, Array<(ev: unknown) => void>>;
    };
    const datum = (plots["chart-cost"].traces.find((t) => t.name === "Models")!.customdata as unknown[])[0];
    costDiv.listeners.plotly_click[0]({ points: [{ customdata: datum }] });

    const insp = document.getElementById("inspector-cost")!;
    expect(insp.classList.contains("is-pinned")).toBe(true);
    expect(insp.textContent).toContain("Pinned");
    expect(Array.from(insp.querySelectorAll("button")).map((b) => b.textContent)).toEqual([
      "Hide model",
      "Only OpenAI",
      "Search family",
      "Unpin",
    ]);

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(insp.classList.contains("is-pinned")).toBe(false);

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "/" }));
    expect(document.activeElement).toBe(document.getElementById("search-filter"));
  });

  it("sorts table via keyboard, hides rows, and expands pagination past 100 rows", () => {
    const rows = Array.from({ length: 105 }, (_, i) =>
      makeModel({ id: `m${i}`, name: `Model ${String(i).padStart(3, "0")}`, intelligence_index: i }),
    );
    init(makePayload(rows));
    const tbody = document.getElementById("model-table-body")!;
    expect(tbody.querySelectorAll("tr")).toHaveLength(100);
    const footer = document.getElementById("table-footer")!;
    expect(footer.hidden).toBe(false);

    document.getElementById("table-show-all-btn")!.click();
    expect(tbody.querySelectorAll("tr")).toHaveLength(105);
    expect(footer.hidden).toBe(true);

    // Keyboard sort by Name
    const nameTh = document.querySelector<HTMLTableCellElement>('th[data-sort="name"]')!;
    nameTh.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(nameTh.getAttribute("aria-sort")).toBe("ascending");
    expect(tbody.querySelector("tr button.table-model-link")!.textContent).toBe("Model 000");

    // Per-row hide button hides that model
    const hideBtn = tbody.querySelector<HTMLButtonElement>('button[data-action="hide"]')!;
    expect(hideBtn.getAttribute("aria-label")).toBe("Hide Model 000");
    hideBtn.click();
    expect((document.getElementById("exclude-models") as HTMLInputElement).value).toBe("Model 000");
  });

  it("restores state from URL hash and reacts to hashchange", () => {
    history.replaceState(null, "", "#theme=light&scale=linear&pareto=1");
    init(makePayload(sampleRows()));
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect((document.getElementById("scale-filter") as HTMLSelectElement).value).toBe("linear");
    expect((document.getElementById("pareto-only") as HTMLInputElement).checked).toBe(true);

    history.replaceState(null, "", "#theme=dark&scale=log");
    window.dispatchEvent(new Event("hashchange"));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect((document.getElementById("scale-filter") as HTMLSelectElement).value).toBe("log");
  });

  it("renders CDN error message when Plotly fails to load", () => {
    clearPlotlySpy();
    init(makePayload(sampleRows()));
    expect(document.getElementById("chart-cost")!.innerHTML).toContain("cdn.plot.ly");
  });

  it("filters comparison table with live search, shows empty state, and supports Clear search", () => {
    vi.useFakeTimers();
    try {
      const rows = [
        makeModel({ id: "1", name: "GPT-5 (High)", creator: "OpenAI", intelligence_index: 60 }),
        makeModel({ id: "2", name: "Claude (Medium)", creator: "Anthropic", intelligence_index: 58 }),
      ];
      init(makePayload(rows));
      const searchInput = document.getElementById("search-filter") as HTMLInputElement;
      const tbody = document.getElementById("model-table-body")!;
      const tableCount = document.getElementById("table-count")!;

      searchInput.value = "Claude";
      searchInput.dispatchEvent(new Event("input"));
      vi.advanceTimersByTime(160);
      expect(tbody.querySelectorAll("tr")).toHaveLength(1);
      expect(tableCount.textContent).toContain("1 of 2 matching");

      searchInput.value = "no-such-model";
      searchInput.dispatchEvent(new Event("input"));
      vi.advanceTimersByTime(160);
      expect(tbody.querySelector(".table-empty")!.textContent).toContain('No models match "no-such-model"');
      const clearBtn = tbody.querySelector<HTMLButtonElement>('button[data-action="clear-search"]')!;
      clearBtn.click();
      expect(searchInput.value).toBe("");
      expect(tbody.querySelectorAll("tr")).toHaveLength(2);
      expect(tableCount.textContent).toContain("(2 models)");
    } finally {
      vi.useRealTimers();
    }
  });

  it("applies pinned inspector Only creator and Search family actions", () => {
    const rows = [
      makeModel({ id: "1", name: "GPT-5 (High)", creator: "OpenAI", intelligence_index: 60 }),
      makeModel({ id: "2", name: "Claude (High)", creator: "Anthropic", intelligence_index: 58 }),
    ];
    init(makePayload(rows));
    const costDiv = document.getElementById("chart-cost") as PlotlyGraphDiv & {
      listeners: Record<string, Array<(ev: unknown) => void>>;
    };
    const datum = (plots["chart-cost"].traces.find((t) => t.name === "Models")!.customdata as Array<{ creator: string }>)[0];
    costDiv.listeners.plotly_click[0]({ points: [{ customdata: datum }] });

    const insp = document.getElementById("inspector-cost")!;
    const onlyBtn = Array.from(insp.querySelectorAll("button")).find((b) => b.textContent?.startsWith("Only "))!;
    onlyBtn.click();
    expect((document.getElementById("creator-filter") as HTMLSelectElement).value).toBe(datum.creator);

    // Re-pin and test Search family
    costDiv.listeners.plotly_click[0]({ points: [{ customdata: datum }] });
    const famBtn = Array.from(insp.querySelectorAll("button")).find((b) => b.textContent === "Search family")!;
    famBtn.click();
    expect((document.getElementById("search-filter") as HTMLInputElement).value).toBe("GPT-5");
  });

  it("collapses filters by default on mobile width and persists theme choice", () => {
    const origWidth = window.innerWidth;
    Object.defineProperty(window, "innerWidth", { value: 390, configurable: true });
    try {
      init(makePayload(sampleRows()));
      const controlsBar = document.getElementById("controls-bar")!;
      const toggleBtn = document.getElementById("toggle-controls") as HTMLButtonElement;
      expect(controlsBar.hidden).toBe(true);
      expect(toggleBtn.textContent).toBe("Show Filters");
      toggleBtn.click();
      expect(controlsBar.hidden).toBe(false);
      expect(toggleBtn.textContent).toBe("Hide Filters");

      const themeSel = document.getElementById("theme-toggle") as HTMLSelectElement;
      themeSel.value = "light";
      themeSel.dispatchEvent(new Event("change"));
      expect(localStorage.getItem("aa_free_tier_theme_v1")).toBe("light");
      expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    } finally {
      Object.defineProperty(window, "innerWidth", { value: origWidth, configurable: true });
    }
  });

  it("guards disabled e2e_s option on hashchange and updates Cost vs. Time Y-axis on wait-metric switch", () => {
    const row = makeModel({ id: "1", name: "NoE2E", e2e_s: null, ttfat_s: 2.5 });
    init(makePayload([row]));
    const waitSel = document.getElementById("wait-metric") as HTMLSelectElement;

    history.replaceState(null, "", "#wait=e2e_s");
    window.dispatchEvent(new Event("hashchange"));
    expect(waitSel.value).toBe("est_task_gen_s");

    waitSel.value = "ttfat_s";
    waitSel.dispatchEvent(new Event("change"));
    expect((plots["chart-cost-time"].layout.yaxis as { title: string }).title).toContain("Time to First Answer Token");
    expect((plots["chart-wait"].layout.xaxis as { title: string }).title).toContain("Time to First Answer Token");
  });
});
