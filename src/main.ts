import "./styles.css";
import {
  renderCapabilities,
  renderCostTimeChart,
  renderLatencyAndCache,
  renderTimeline,
  renderTradeoff,
} from "./charts";
import {
  CREATOR_PALETTE_DARK,
  CREATOR_PALETTE_LIGHT,
  PRESET_LABELS,
  TABLE_PAGE_SIZE,
  WAIT_METRICS,
} from "./constants";
import { parseEffortVariant, preprocessRows, sortModelRows } from "./data";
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
} from "./filters";
import {
  buildFilteredCsv,
  fmt,
  fmtClean,
  formatDuration,
  formatSyncTime,
  formatTokensK,
} from "./format";
import { applyFamilyHoverVisual, pinnedByChart, setInspector } from "./hover";
import { debounceIfBrowser } from "./plotly";
import { themeTokens } from "./theme";
import type {
  ChartDatum,
  DashboardPayload,
  PlotlyGraphDiv,
  PreprocessedRow,
  RedrawScope,
  SortDir,
  TradeoffOptions,
  WaitMetricKey,
} from "./types";

const INSPECTABLE_CHARTS = [
  "chart-cost",
  "chart-cost-time",
  "chart-wait",
  "chart-blended",
  "chart-timeline",
] as const;

interface ProviderItem {
  cb: HTMLInputElement;
  lbl: HTMLLabelElement;
  swatch: HTMLSpanElement | null;
  creator: string;
  nameLc: string;
}

export function init(overridePayload?: DashboardPayload): void {
  const dataEl = document.getElementById("aa-data");
  const PAYLOAD: DashboardPayload =
    overridePayload ?? (dataEl ? (JSON.parse(dataEl.textContent || "{}") as DashboardPayload) : {
      synced_at: "unknown",
      tier: "free",
      intelligence_index_version: "?",
      rows: [],
      capabilities: [],
    });

  const creatorSel = document.getElementById("creator-filter") as HTMLSelectElement;
  const dateInput = document.getElementById("date-filter") as HTMLInputElement;
  const scaleSel = document.getElementById("scale-filter") as HTMLSelectElement;
  const zeroCb = document.getElementById("zero-filter") as HTMLInputElement;
  const labelSel = document.getElementById("label-mode") as HTMLSelectElement;
  const colorSel = document.getElementById("color-mode") as HTMLSelectElement;
  const searchInput = document.getElementById("search-filter") as HTMLInputElement;
  const waitSel = document.getElementById("wait-metric") as HTMLSelectElement;
  const minIISel = document.getElementById("min-ii-filter") as HTMLSelectElement;
  const linesCb = document.getElementById("show-family-lines") as HTMLInputElement;
  const paretoEl = document.getElementById("pareto-only") as HTMLInputElement | null;
  const presetSel = document.getElementById("preset-filter") as HTMLSelectElement | null;
  const excludeInput = document.getElementById("exclude-models") as HTMLInputElement | null;
  const toggleExclBtn = document.getElementById("toggle-exclusions") as HTMLButtonElement | null;
  const exclPanel = document.getElementById("exclusion-panel") as HTMLElement | null;
  const provContainer = document.getElementById("provider-checkboxes") as HTMLElement | null;
  const provSearchInput = document.getElementById("provider-search") as HTMLInputElement | null;
  const creatorOverrideNote = document.getElementById("creator-override-note") as HTMLElement | null;
  const activeFiltersBar = document.getElementById("active-filters-bar") as HTMLElement | null;
  const modelCountBadge = document.getElementById("model-count-badge") as HTMLElement | null;
  const toggleControlsBtn = document.getElementById("toggle-controls") as HTMLButtonElement | null;
  const controlsBar = document.getElementById("controls-bar") as HTMLElement | null;
  const themeSel = document.getElementById("theme-toggle") as HTMLSelectElement | null;
  const lastClickedEl = document.getElementById("last-clicked-action") as HTMLElement | null;
  const savePresetName = document.getElementById("save-preset-name") as HTMLInputElement | null;
  const savePresetBtn = document.getElementById("save-preset-btn") as HTMLButtonElement | null;
  const deletePresetBtn = document.getElementById("delete-preset-btn") as HTMLButtonElement | null;
  const tableBody = document.getElementById("model-table-body") as HTMLTableSectionElement | null;
  const tableCountEl = document.getElementById("table-count") as HTMLElement | null;
  const exportCsvBtn = document.getElementById("export-csv-btn") as HTMLButtonElement | null;
  const modelTableEl = document.getElementById("model-table") as HTMLTableElement | null;
  const tableFooterEl = document.getElementById("table-footer") as HTMLElement | null;
  const tableShowAllBtn = document.getElementById("table-show-all-btn") as HTMLButtonElement | null;

  const MOBILE_BREAKPOINT = 768;
  let tableSortKey = "intelligence_index";
  let tableSortDir: SortDir = "desc";
  let tableShowAll = false;
  let lastFilteredRows: PreprocessedRow[] = [];
  let lastTableTotalCount = 0;
  let lastTableSearch = "";
  let cachedFiltered: PreprocessedRow[] = [];

  const filterRowsBySearch = (rows: PreprocessedRow[], searchText: string): PreprocessedRow[] => {
    const q = (searchText || "").trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (r) =>
        (r._nameLc ?? String(r.name || "").toLowerCase()).includes(q) ||
        (r._creatorLc ?? String(r.creator || "").toLowerCase()).includes(q),
    );
  };

  preprocessRows(PAYLOAD.rows);
  const hasE2E = PAYLOAD.rows.some((r) => r.e2e_s !== null && r.e2e_s !== undefined && r.e2e_s >= 0);
  const defaultWaitMetric: WaitMetricKey = hasE2E ? "e2e_s" : "est_task_gen_s";
  if (!hasE2E && waitSel && waitSel.options) {
    for (const opt of Array.from(waitSel.options)) {
      if (opt.value === "e2e_s") {
        opt.textContent = "E2E Response (s) — no data";
        opt.disabled = true;
      }
    }
  }
  if (!hasE2E && modelTableEl) {
    const e2eTh = modelTableEl.querySelector<HTMLTableCellElement>('th[data-col="e2e_s"]');
    if (e2eTh) e2eTh.hidden = true;
  }

  const savedTheme = loadSavedTheme();
  if (savedTheme && themeSel) themeSel.value = savedTheme;

  const creatorCounts = new Map<string, number>();
  for (const r of PAYLOAD.rows) {
    creatorCounts.set(r.creator, (creatorCounts.get(r.creator) || 0) + 1);
  }
  const creators = [...creatorCounts.keys()].sort();
  if (provSearchInput) provSearchInput.placeholder = `Filter ${creators.length} providers...`;

  let customPresets = loadCustomPresets();
  let activeCustomPreset: string | null = null;
  const clearCustomPresetIfSelected = () => {
    if (presetSel && (presetSel.value || "").startsWith("custom:")) {
      presetSel.value = "__NONE__";
    }
    activeCustomPreset = null;
  };

  const providerChecks = new Map<string, HTMLInputElement>();
  const providerItems: ProviderItem[] = [];
  for (const c of creators) {
    const opt = document.createElement("option");
    opt.value = c;
    opt.textContent = c;
    creatorSel.appendChild(opt);

    const lbl = document.createElement("label");
    lbl.className = "provider-pill";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = c;
    cb.checked = true;
    cb.addEventListener("change", () => {
      clearCustomPresetIfSelected();
      redraw();
    });
    let swatch: HTMLSpanElement | null = null;
    const txt = ` ${c} (${creatorCounts.get(c) || 0})`;
    lbl.appendChild(cb);
    lbl.appendChild(document.createTextNode(txt));
    if (CREATOR_PALETTE_DARK[c]) {
      swatch = document.createElement("span");
      swatch.className = "provider-swatch";
      swatch.setAttribute("data-swatch-creator", c);
      swatch.style.backgroundColor = CREATOR_PALETTE_DARK[c];
      lbl.appendChild(swatch);
    }
    if (provContainer) provContainer.appendChild(lbl);
    providerChecks.set(c, cb);
    providerItems.push({ cb, lbl, swatch, creator: c, nameLc: c.toLowerCase() });
  }

  if (provSearchInput) {
    provSearchInput.addEventListener("input", () => {
      const q = (provSearchInput.value || "").trim().toLowerCase();
      for (const item of providerItems) {
        item.lbl.hidden = Boolean(q && !item.nameLc.includes(q));
      }
    });
  }

  if (
    typeof window !== "undefined" &&
    window.innerWidth > 0 &&
    window.innerWidth <= MOBILE_BREAKPOINT &&
    controlsBar &&
    toggleControlsBtn
  ) {
    controlsBar.hidden = true;
    toggleControlsBtn.setAttribute("aria-expanded", "false");
    toggleControlsBtn.textContent = "Show Filters";
  }
  if (toggleControlsBtn && controlsBar) {
    toggleControlsBtn.addEventListener("click", () => {
      const nextHidden = !controlsBar.hidden;
      controlsBar.hidden = nextHidden;
      toggleControlsBtn.setAttribute("aria-expanded", String(!nextHidden));
      toggleControlsBtn.textContent = nextHidden ? "Show Filters" : "Hide Filters";
    });
  }

  const renderCustomPresetOptions = () => {
    if (!presetSel) return;
    for (const opt of Array.from(presetSel.querySelectorAll('option[data-custom="1"]'))) {
      opt.remove();
    }
    for (const name of Object.keys(customPresets).sort()) {
      const opt = document.createElement("option");
      opt.value = `custom:${name}`;
      opt.textContent = `Custom: ${name}`;
      opt.setAttribute("data-custom", "1");
      presetSel.appendChild(opt);
    }
  };
  renderCustomPresetOptions();

  const getExcludedProviders = (): Set<string> => {
    const excluded = new Set<string>();
    for (const [c, cb] of providerChecks.entries()) {
      if (cb && cb.checked === false) excluded.add(c);
    }
    return excluded;
  };

  const setExcludedProviders = (excludedList: string[]) => {
    const exSet = new Set(excludedList || []);
    for (const [c, cb] of providerChecks.entries()) {
      if (cb) cb.checked = !exSet.has(c);
    }
  };

  const hideModelByName = (modelName: string) => {
    if (excludeInput) {
      const existing = parseExcludeTerms(excludeInput.value);
      if (!existing.includes(modelName.toLowerCase())) {
        const formatted = modelName.includes(",") ? `"${modelName}"` : modelName;
        excludeInput.value = excludeInput.value.trim()
          ? `${excludeInput.value.trim()}, ${formatted}`
          : formatted;
      }
    }
    clearCustomPresetIfSelected();
    redraw();
    if (lastClickedEl) lastClickedEl.replaceChildren();
  };

  const onModelClick = (datum: ChartDatum, divId: string) => {
    if (!datum || !datum.name) return;
    const modelName = datum.name;
    if (divId) {
      pinnedByChart.set(divId, datum);
      const gd = document.getElementById(divId) as PlotlyGraphDiv | null;
      if (gd && gd.__aaHoverState) {
        gd.__aaActiveFamilyKey = datum.familyKey || null;
        applyFamilyHoverVisual(gd, gd.__aaHoverState, datum);
      }
      setInspector(divId, datum, {
        onHide: (d) => hideModelByName(d.name),
        onOnlyCreator: (d) => {
          if (d.creator && creatorSel) creatorSel.value = d.creator;
          redraw();
        },
        onSearchFamily: (d) => {
          if (searchInput) {
            const pv = parseEffortVariant(d.name);
            searchInput.value = pv.family || d.name;
          }
          redraw();
        },
        onUnpin: () => {
          pinnedByChart.delete(divId);
          setInspector(divId, null);
          const gdUnpin = document.getElementById(divId) as PlotlyGraphDiv | null;
          if (gdUnpin && gdUnpin.__aaHoverState) {
            gdUnpin.__aaActiveFamilyKey = null;
            applyFamilyHoverVisual(gdUnpin, gdUnpin.__aaHoverState, null);
          }
        },
      });
    }
    if (lastClickedEl) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-sm";
      btn.textContent = `Hide ${modelName}`;
      btn.addEventListener("click", () => hideModelByName(modelName));
      lastClickedEl.replaceChildren(btn);
    }
  };

  const renderModelTable = (
    rows: PreprocessedRow[],
    resetPage = true,
    searchQuery = lastTableSearch,
    totalBeforeSearch = rows.length,
  ) => {
    lastFilteredRows = rows;
    lastTableSearch = searchQuery;
    lastTableTotalCount = totalBeforeSearch;
    if (resetPage) tableShowAll = false;
    const trimmedSearch = (searchQuery || "").trim();
    if (tableCountEl) {
      tableCountEl.textContent = trimmedSearch
        ? ` (${rows.length} of ${totalBeforeSearch} matching)`
        : ` (${rows.length} models)`;
    }
    if (!tableBody) return;
    const sorted = sortModelRows(rows, tableSortKey, tableSortDir);
    const visible = tableShowAll ? sorted : sorted.slice(0, TABLE_PAGE_SIZE);
    if (tableFooterEl) {
      tableFooterEl.hidden = sorted.length <= TABLE_PAGE_SIZE || tableShowAll;
    }
    if (tableShowAllBtn && sorted.length > TABLE_PAGE_SIZE && !tableShowAll) {
      tableShowAllBtn.textContent = `Show all ${sorted.length} models (showing ${visible.length})`;
    }
    if (sorted.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.className = "table-empty";
      td.colSpan = hasE2E ? 13 : 12;
      td.appendChild(
        document.createTextNode(
          trimmedSearch
            ? `No models match "${trimmedSearch}".`
            : "No models match the current filters.",
        ),
      );
      if (trimmedSearch) {
        const clearBtn = document.createElement("button");
        clearBtn.type = "button";
        clearBtn.className = "btn-sm";
        clearBtn.textContent = "Clear search";
        clearBtn.setAttribute("data-action", "clear-search");
        td.appendChild(clearBtn);
      }
      tr.appendChild(td);
      tableBody.replaceChildren(tr);
      return;
    }
    const frag = document.createDocumentFragment();
    for (const r of visible) {
      const tr = document.createElement("tr");
      const tdName = document.createElement("td");
      const nameBtn = document.createElement("button");
      nameBtn.type = "button";
      nameBtn.className = "table-model-link";
      nameBtn.textContent = r.name || "Unknown";
      nameBtn.setAttribute("data-action", "search");
      nameBtn.setAttribute("data-name", r.name || "");
      tdName.appendChild(nameBtn);
      tr.appendChild(tdName);

      const cells: Array<{ val: string; num: boolean }> = [
        { val: r.creator || "n/a", num: false },
        { val: r.release_date || "n/a", num: false },
        { val: fmtClean(r.intelligence_index), num: true },
        { val: r.cost_per_task === null || r.cost_per_task === undefined ? "n/a" : `$${fmt(r.cost_per_task)}`, num: true },
        { val: r.blended_price_3_to_1 === null || r.blended_price_3_to_1 === undefined ? "n/a" : `$${fmt(r.blended_price_3_to_1)}`, num: true },
        { val: fmtClean(r.output_tps, " tok/s"), num: true },
        { val: fmt(r.ttfat_s, "s"), num: true },
        ...(hasE2E ? [{ val: formatDuration(r.e2e_s), num: true }] : []),
        { val: formatTokensK(r.out_equiv_tokens_k), num: true },
        { val: formatDuration(r.est_task_gen_s), num: true },
        {
          val:
            r.cache_discount_pct === null || r.cache_discount_pct === undefined
              ? "n/a"
              : `${Number(r.cache_discount_pct).toFixed(1)}%`,
          num: true,
        },
      ];
      for (const c of cells) {
        const td = document.createElement("td");
        if (c.num) td.className = "num";
        td.textContent = c.val;
        tr.appendChild(td);
      }
      const tdAct = document.createElement("td");
      const hideBtn = document.createElement("button");
      hideBtn.type = "button";
      hideBtn.className = "inspector-btn";
      hideBtn.textContent = "Hide";
      hideBtn.setAttribute("data-action", "hide");
      hideBtn.setAttribute("data-name", r.name || "");
      hideBtn.setAttribute("aria-label", `Hide ${r.name || "model"}`);
      tdAct.appendChild(hideBtn);
      tr.appendChild(tdAct);
      frag.appendChild(tr);
    }
    tableBody.replaceChildren(frag);
  };

  if (tableBody) {
    tableBody.addEventListener("click", (ev) => {
      const target = ev.target;
      if (!(target instanceof Element)) return;
      const el = target.closest("button[data-action]");
      if (!el) return;
      const action = el.getAttribute("data-action");
      const modelName = el.getAttribute("data-name") || "";
      if (action === "search") {
        if (searchInput) searchInput.value = modelName;
        redraw("search");
        const costCard = document.getElementById("card-cost");
        if (costCard && typeof costCard.scrollIntoView === "function") {
          costCard.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      } else if (action === "hide" && modelName) {
        hideModelByName(modelName);
      } else if (action === "clear-search") {
        if (searchInput) searchInput.value = "";
        redraw("search");
      }
    });
  }

  if (tableShowAllBtn) {
    tableShowAllBtn.addEventListener("click", () => {
      tableShowAll = true;
      renderModelTable(lastFilteredRows, false, lastTableSearch, lastTableTotalCount);
    });
  }

  const updateSortHeaders = () => {
    if (!modelTableEl) return;
    for (const th of Array.from(modelTableEl.querySelectorAll("th[data-sort]"))) {
      const base = th.getAttribute("data-label") || (th.textContent || "").replace(/ [↑↓]$/, "");
      th.setAttribute("data-label", base);
      const key = th.getAttribute("data-sort");
      const isCurrent = key === tableSortKey;
      th.textContent = isCurrent ? `${base} ${tableSortDir === "asc" ? "↑" : "↓"}` : base;
      th.setAttribute("aria-sort", isCurrent ? (tableSortDir === "asc" ? "ascending" : "descending") : "none");
    }
  };

  if (modelTableEl) {
    const toggleSort = (th: Element) => {
      const key = th.getAttribute("data-sort");
      if (!key) return;
      if (tableSortKey === key) {
        tableSortDir = tableSortDir === "asc" ? "desc" : "asc";
      } else {
        tableSortKey = key;
        tableSortDir = key === "name" || key === "creator" || key === "release_date" ? "asc" : "desc";
      }
      updateSortHeaders();
      renderModelTable(lastFilteredRows, true, lastTableSearch, lastTableTotalCount);
    };
    for (const th of Array.from(modelTableEl.querySelectorAll("th[data-sort]"))) {
      th.addEventListener("click", () => toggleSort(th));
      th.addEventListener("keydown", (ev) => {
        const keyEv = ev as KeyboardEvent;
        if (keyEv.key === "Enter" || keyEv.key === " ") {
          keyEv.preventDefault();
          toggleSort(th);
        }
      });
    }
  }

  if (exportCsvBtn) {
    exportCsvBtn.addEventListener("click", () => {
      const csv = buildFilteredCsv(sortModelRows(lastFilteredRows, tableSortKey, tableSortDir));
      if (typeof Blob === "undefined" || typeof URL === "undefined" || !URL.createObjectURL) return;
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aa-free-tier-models.csv";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
  }

  const redraw = (scope: RedrawScope = "all") => {
    const creator = creatorSel.value;
    const minDate = dateInput.value;
    const scale = scaleSel.value;
    const includeZero = zeroCb.checked;
    const labelMode = labelSel.value;
    const colorMode = colorSel.value || "speed";
    const search = searchInput.value;
    const waitMetric = (waitSel.value || defaultWaitMetric) as WaitMetricKey;
    const minII = Number(minIISel.value) || 0;
    const theme = (themeSel ? themeSel.value : "dark") || "dark";
    const preset = presetSel ? presetSel.value || "__NONE__" : "__NONE__";
    const excludeTerms = excludeInput ? excludeInput.value || "" : "";
    const excludedProviders = getExcludedProviders();

    document.documentElement.setAttribute("data-theme", theme);
    const tokens = themeTokens(theme);
    const activePalette = tokens.isLight ? CREATOR_PALETTE_LIGHT : CREATOR_PALETTE_DARK;
    for (const item of providerItems) {
      if (item.swatch && activePalette[item.creator]) {
        item.swatch.style.backgroundColor = activePalette[item.creator];
      }
    }
    if (scope === "all" || cachedFiltered.length === 0) {
      cachedFiltered = applyFiltersAndExclusions(PAYLOAD.rows, {
        creator,
        minDate,
        minII,
        preset,
        excludedProviders,
        excludeTerms,
        customPresets,
      });
    }
    const filtered = cachedFiltered;

    if (scope === "all" || scope === "cost" || scope === "search") {
      const hiddenCount = PAYLOAD.rows.length - filtered.length;
      const hasExclusions =
        excludedProviders.size > 0 || parseExcludeTerms(excludeTerms).length > 0 || preset !== "__NONE__";
      if (toggleExclBtn) {
        toggleExclBtn.textContent =
          hasExclusions && hiddenCount > 0
            ? `Filter Providers / Models (${hiddenCount} hidden)`
            : "Filter Providers / Models";
      }

      const chart1Plottable = filtered.filter(
        (r) =>
          r.cost_per_task !== null &&
          r.intelligence_index !== null &&
          (includeZero ? r.cost_per_task >= 0 : r.cost_per_task > 0),
      ).length;
      const summaryEl = document.getElementById("summary-meta");
      if (summaryEl) {
        summaryEl.textContent = `II v${PAYLOAD.intelligence_index_version} · ${chart1Plottable} plotted (Chart 1) · synced ${formatSyncTime(PAYLOAD.synced_at)}`;
        summaryEl.title = String(PAYLOAD.synced_at || "");
      }
      if (modelCountBadge) {
        modelCountBadge.textContent = `${filtered.length}/${PAYLOAD.rows.length} models · ${chart1Plottable} plotted`;
        modelCountBadge.title = `${chart1Plottable} of ${filtered.length} filtered models have Cost/Task + II data for Chart 1`;
      }
      if (deletePresetBtn) {
        deletePresetBtn.disabled = !(preset && preset.startsWith("custom:"));
      }
      const hasCreatorPreset = preset === "big3" || preset === "top_labs" || preset === "challengers";
      for (const item of providerItems) {
        const masked = hasCreatorPreset && !isCreatorAllowedByPreset(item.creator, preset);
        item.lbl.classList.toggle("is-preset-masked", masked);
      }
      if (creatorOverrideNote) {
        if (creator !== "__ALL__" && excludedProviders.has(creator)) {
          creatorOverrideNote.textContent = `Note: "${creator}" is unchecked in Providers below.`;
          creatorOverrideNote.hidden = false;
        } else if (hasCreatorPreset) {
          creatorOverrideNote.textContent = `Preset "${PRESET_LABELS[preset] || preset}" active — only matching labs shown.`;
          creatorOverrideNote.hidden = false;
        } else {
          creatorOverrideNote.textContent = "";
          creatorOverrideNote.hidden = true;
        }
      }
    }

    if ((scope === "all" || scope === "search") && activeFiltersBar) {
      const chips: HTMLButtonElement[] = [];
      const addChip = (label: string, onRemove: () => void) => {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "filter-chip";
        chip.textContent = `× ${label}`;
        chip.addEventListener("click", onRemove);
        chips.push(chip);
      };
      if (creator !== "__ALL__") {
        addChip(`Creator: ${creator}`, () => {
          creatorSel.value = "__ALL__";
          redraw("all");
        });
      }
      if (minII > 0) {
        addChip(`Min II: ${minII}+`, () => {
          minIISel.value = "0";
          redraw("all");
        });
      }
      if (minDate) {
        addChip(`Released >= ${minDate}`, () => {
          dateInput.value = "";
          redraw("all");
        });
      }
      if (search.trim()) {
        addChip(`Search: ${search.trim()}`, () => {
          searchInput.value = "";
          redraw("search");
        });
      }
      if (preset !== "__NONE__") {
        const presetLabel = preset.startsWith("custom:") ? preset.slice(7) : PRESET_LABELS[preset] || preset;
        addChip(`Preset: ${presetLabel}`, () => {
          if (presetSel) presetSel.value = "__NONE__";
          if (activeCustomPreset) {
            setExcludedProviders([]);
            if (excludeInput) excludeInput.value = "";
            activeCustomPreset = null;
          }
          redraw("all");
        });
      }
      if (excludedProviders.size > 0) {
        addChip(`Excluded providers (${excludedProviders.size})`, () => {
          clearCustomPresetIfSelected();
          setExcludedProviders([]);
          redraw("all");
        });
      }
      for (const term of parseExcludeTerms(excludeTerms)) {
        addChip(`Hidden: ${term}`, () => {
          clearCustomPresetIfSelected();
          if (excludeInput) excludeInput.value = removeExcludeTerm(excludeInput.value, term);
          redraw("all");
        });
      }
      activeFiltersBar.replaceChildren(...chips);
      activeFiltersBar.hidden = chips.length === 0;
    }

    const showFamilyLines = linesCb.checked;
    const paretoOnly = Boolean(paretoEl && paretoEl.type === "checkbox" && paretoEl.checked);
    const tradeOpts: TradeoffOptions = {
      search,
      labelMode,
      colorMode,
      waitMetric,
      tokens,
      onModelClick,
      showFamilyLines,
      paretoOnly,
    };

    if (typeof history !== "undefined" && typeof history.replaceState === "function" && typeof location !== "undefined") {
      const nextHash = serializeFilterState({
        creator,
        minDate,
        minII,
        search,
        scale: scale as "log" | "linear",
        zero: includeZero,
        wait: waitMetric,
        color: colorMode,
        labels: labelMode,
        lines: showFamilyLines,
        pareto: paretoOnly,
        preset,
        theme,
        exclude: excludeTerms,
        exclProv: [...excludedProviders],
      });
      if (nextHash !== location.hash) {
        history.replaceState(null, "", nextHash || `${location.pathname}${location.search}`);
      }
    }

    const waitMeta = WAIT_METRICS[waitMetric] || WAIT_METRICS.e2e_s;
    const colorSuffix =
      colorMode === "creator" ? "Creator" : colorMode === "time" ? waitMeta.short : "Output Speed";
    const waitColorSuffix = colorMode === "time" ? "Cost/Task" : colorSuffix;

    if (
      scope === "all" ||
      scope === "cost" ||
      scope === "tradeoff" ||
      scope === "search" ||
      (scope === "wait" && colorMode === "time")
    ) {
      renderTradeoff(
        "chart-cost",
        "note-cost",
        filtered,
        "cost_per_task",
        "Cost per Task (USD)",
        `Intelligence Index vs. Cost per Task vs. ${colorSuffix}`,
        scale,
        includeZero,
        true,
        tradeOpts,
      );
      renderTradeoff(
        "chart-blended",
        "note-blended",
        filtered,
        "blended_price_3_to_1",
        "Blended 3:1 Price ($ / 1M tokens)",
        `Intelligence Index vs. Blended 3:1 Price vs. ${colorSuffix}`,
        scale,
        includeZero,
        true,
        tradeOpts,
      );
    }
    if (scope === "all" || scope === "cost" || scope === "wait" || scope === "tradeoff" || scope === "search") {
      renderCostTimeChart("chart-cost-time", "note-cost-time", filtered, waitMetric, scale, includeZero, tradeOpts);
    }
    if (scope === "all" || scope === "wait" || scope === "tradeoff" || scope === "search") {
      const waitTitle = `Intelligence Index vs. ${waitMeta.title} vs. ${waitColorSuffix}`;
      renderTradeoff("chart-wait", "note-wait", filtered, waitMetric, waitMeta.label, waitTitle, scale, includeZero, false, {
        ...tradeOpts,
        customNote: waitMeta.note,
      });
    }
    if (scope === "all" || scope === "search") {
      renderTimeline(filtered, tokens, onModelClick, { search });
      renderCapabilities(filtered, PAYLOAD.capabilities, tokens, { search });
      renderLatencyAndCache(filtered, tokens, { search });
      renderModelTable(filterRowsBySearch(filtered, search), true, search, filtered.length);
    }
    if (scope === "all") {
      pinnedByChart.clear();
      for (const id of INSPECTABLE_CHARTS) {
        setInspector(id, null);
      }
    }
  };

  const scopeByControl: Record<string, RedrawScope> = {
    "wait-metric": "wait",
    "zero-filter": "cost",
    "scale-filter": "tradeoff",
    "label-mode": "tradeoff",
    "color-mode": "tradeoff",
    "show-family-lines": "tradeoff",
    "pareto-only": "tradeoff",
  };
  for (const id of [
    "creator-filter",
    "date-filter",
    "scale-filter",
    "zero-filter",
    "color-mode",
    "label-mode",
    "wait-metric",
    "min-ii-filter",
    "theme-toggle",
    "show-family-lines",
    "pareto-only",
  ]) {
    const ctrlEl = document.getElementById(id);
    if (ctrlEl) {
      ctrlEl.addEventListener("change", () => {
        if (id === "theme-toggle" && themeSel) saveTheme(themeSel.value || "dark");
        redraw(scopeByControl[id] || "all");
      });
    }
  }

  if (presetSel) {
    presetSel.addEventListener("change", () => {
      const val = presetSel.value || "__NONE__";
      if (val.startsWith("custom:") && customPresets[val.slice(7)]) {
        const def = customPresets[val.slice(7)];
        setExcludedProviders(def.excludedProviders || []);
        if (excludeInput) excludeInput.value = def.excludeTerms || "";
        activeCustomPreset = val;
      } else if (activeCustomPreset) {
        setExcludedProviders([]);
        if (excludeInput) excludeInput.value = "";
        activeCustomPreset = null;
      }
      redraw();
    });
  }

  if (toggleExclBtn && exclPanel) {
    toggleExclBtn.addEventListener("click", () => {
      exclPanel.hidden = !exclPanel.hidden;
      toggleExclBtn.setAttribute("aria-expanded", String(!exclPanel.hidden));
    });
  }

  document.getElementById("providers-all")?.addEventListener("click", () => {
    clearCustomPresetIfSelected();
    setExcludedProviders([]);
    redraw();
  });
  document.getElementById("providers-none")?.addEventListener("click", () => {
    clearCustomPresetIfSelected();
    setExcludedProviders(creators);
    redraw();
  });
  if (excludeInput) {
    excludeInput.addEventListener(
      "input",
      debounceIfBrowser(() => {
        clearCustomPresetIfSelected();
        redraw("all");
      }, 150),
    );
  }
  if (savePresetBtn) {
    savePresetBtn.addEventListener("click", () => {
      const name = (savePresetName ? savePresetName.value : "").trim();
      if (!name) return;
      customPresets[name] = {
        excludedProviders: [...getExcludedProviders()],
        excludeTerms: excludeInput ? excludeInput.value : "",
      };
      saveCustomPresets(customPresets);
      renderCustomPresetOptions();
      if (presetSel) presetSel.value = `custom:${name}`;
      activeCustomPreset = `custom:${name}`;
      if (savePresetName) savePresetName.value = "";
      redraw();
    });
  }
  if (deletePresetBtn) {
    deletePresetBtn.addEventListener("click", () => {
      const val = presetSel ? presetSel.value : "";
      if (!val || !val.startsWith("custom:")) return;
      delete customPresets[val.slice(7)];
      saveCustomPresets(customPresets);
      renderCustomPresetOptions();
      if (presetSel) presetSel.value = "__NONE__";
      if (activeCustomPreset === val) {
        setExcludedProviders([]);
        if (excludeInput) excludeInput.value = "";
        activeCustomPreset = null;
      }
      redraw();
    });
  }

  searchInput.addEventListener(
    "input",
    debounceIfBrowser(() => redraw("search"), 150),
  );

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "/") {
      const tag = ev.target instanceof Element ? ev.target.tagName.toUpperCase() : "";
      if (tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") {
        ev.preventDefault();
        searchInput.focus();
      }
    } else if (ev.key === "Escape") {
      pinnedByChart.clear();
      for (const id of INSPECTABLE_CHARTS) {
        setInspector(id, null);
        const gdEsc = document.getElementById(id) as PlotlyGraphDiv | null;
        if (gdEsc && gdEsc.__aaHoverState) {
          gdEsc.__aaActiveFamilyKey = null;
          applyFamilyHoverVisual(gdEsc, gdEsc.__aaHoverState, null);
        }
      }
    }
  });

  document.getElementById("reset-filters")?.addEventListener("click", () => {
    creatorSel.value = "__ALL__";
    dateInput.value = "";
    scaleSel.value = "log";
    zeroCb.checked = false;
    colorSel.value = "speed";
    labelSel.value = "auto";
    searchInput.value = "";
    waitSel.value = defaultWaitMetric;
    minIISel.value = "0";
    if (themeSel) themeSel.value = "dark";
    saveTheme("dark");
    linesCb.checked = true;
    if (paretoEl) paretoEl.checked = false;
    if (presetSel) presetSel.value = "__NONE__";
    activeCustomPreset = null;
    if (excludeInput) excludeInput.value = "";
    if (provSearchInput) {
      provSearchInput.value = "";
      for (const item of providerItems) item.lbl.hidden = false;
    }
    if (savePresetName) savePresetName.value = "";
    setExcludedProviders([]);
    tableSortKey = "intelligence_index";
    tableSortDir = "desc";
    updateSortHeaders();
    if (lastClickedEl) lastClickedEl.textContent = "";
    redraw();
  });

  if (typeof IntersectionObserver === "function") {
    const navLinks = Array.from(document.querySelectorAll(".jump-nav a[href^='#']"));
    const linkById = new Map(navLinks.map((a) => [(a.getAttribute("href") || "").slice(1), a]));
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          const activeId = entry.target.id;
          for (const [id, link] of linkById.entries()) {
            const on = id === activeId;
            link.classList.toggle("is-active", on);
            link.setAttribute("aria-current", on ? "true" : "false");
          }
        }
      },
      { rootMargin: "-20% 0px -65% 0px" },
    );
    for (const id of linkById.keys()) {
      const sec = document.getElementById(id);
      if (sec) observer.observe(sec);
    }
  }

  const applyFilterStateFromHash = (hashStr: string, resetDefaults = false): string | null => {
    const hs = parseFilterStateHash(hashStr);
    if (resetDefaults) {
      creatorSel.value = "__ALL__";
      dateInput.value = "";
      minIISel.value = "0";
      searchInput.value = "";
      scaleSel.value = "log";
      zeroCb.checked = false;
      waitSel.value = defaultWaitMetric;
      colorSel.value = "speed";
      labelSel.value = "auto";
      linesCb.checked = true;
      if (paretoEl) paretoEl.checked = false;
      if (presetSel) presetSel.value = "__NONE__";
      activeCustomPreset = null;
      if (excludeInput) excludeInput.value = "";
      if (themeSel) themeSel.value = loadSavedTheme() || "dark";
      setExcludedProviders([]);
    }
    if (hs.creator && creators.includes(hs.creator)) creatorSel.value = hs.creator;
    if (hs.minDate) dateInput.value = hs.minDate;
    if (hs.minII) minIISel.value = hs.minII;
    if (hs.search) searchInput.value = hs.search;
    if (hs.scale === "log" || hs.scale === "linear") scaleSel.value = hs.scale;
    if (typeof hs.zero === "boolean") zeroCb.checked = hs.zero;
    if (
      hs.wait === "e2e_s" ||
      hs.wait === "est_task_gen_s" ||
      hs.wait === "ttfat_s" ||
      hs.wait === "est_500_tok_s"
    ) {
      waitSel.value = hs.wait === "e2e_s" && !hasE2E ? defaultWaitMetric : hs.wait;
    }
    if (hs.color === "speed" || hs.color === "time" || hs.color === "creator") colorSel.value = hs.color;
    if (hs.labels === "auto" || hs.labels === "pareto" || hs.labels === "off") labelSel.value = hs.labels;
    if (typeof hs.lines === "boolean") linesCb.checked = hs.lines;
    if (paretoEl && typeof hs.pareto === "boolean") paretoEl.checked = hs.pareto;
    if (hs.preset && presetSel) presetSel.value = hs.preset;
    if ((hs.theme === "light" || hs.theme === "dark") && themeSel) themeSel.value = hs.theme;
    if (hs.exclude && excludeInput) excludeInput.value = hs.exclude;
    if (Array.isArray(hs.exclProv) && hs.exclProv.length > 0) setExcludedProviders(hs.exclProv);
    return hs.wait || null;
  };

  let explicitWait: string | null = null;
  if (typeof location !== "undefined" && location.hash) {
    explicitWait = applyFilterStateFromHash(location.hash, false);
  }
  window.addEventListener("hashchange", () => {
    applyFilterStateFromHash(location.hash, true);
    redraw();
  });
  if (!explicitWait && waitSel.value === "e2e_s") waitSel.value = defaultWaitMetric;
  redraw();
}

// Auto-initialize when loaded in a browser page with the dashboard DOM
if (typeof document !== "undefined" && document.getElementById("aa-data") && document.getElementById("creator-filter")) {
  init();
}
