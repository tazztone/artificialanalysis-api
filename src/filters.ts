import { BIG3_LABS, CUSTOM_PRESETS_KEY, THEME_STORAGE_KEY, TOP_FRONTIER_LABS } from "./constants";
import { parseEffortVariant } from "./data";
import type {
  CustomPresetMap,
  FilterState,
  ParsedHashState,
  PreprocessedRow,
  ThemeMode,
} from "./types";

export function isCreatorAllowedByPreset(creator: string, preset: string): boolean {
  if (preset === "big3") return BIG3_LABS.has(creator);
  if (preset === "top_labs") return TOP_FRONTIER_LABS.has(creator);
  if (preset === "challengers") return !BIG3_LABS.has(creator);
  return true;
}

export function loadSavedTheme(): ThemeMode | null {
  try {
    if (typeof localStorage === "undefined" || !localStorage) return null;
    const t = localStorage.getItem(THEME_STORAGE_KEY);
    return t === "dark" || t === "light" ? t : null;
  } catch {
    return null;
  }
}

export function saveTheme(theme: ThemeMode | string): void {
  try {
    if (typeof localStorage === "undefined" || !localStorage) return;
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // ignore storage errors
  }
}

export function serializeFilterState(st: FilterState = {}): string {
  const pairs: string[] = [];
  const add = (k: string, v: string | number) =>
    pairs.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  if (st.creator && st.creator !== "__ALL__") add("creator", st.creator);
  if (st.minDate) add("minDate", st.minDate);
  if (Number(st.minII) > 0) add("minII", Number(st.minII));
  if (st.search && String(st.search).trim()) add("search", String(st.search).trim());
  if (st.scale && st.scale !== "log") add("scale", st.scale);
  if (st.zero === true) add("zero", "1");
  if (st.wait && st.wait !== "e2e_s") add("wait", st.wait);
  if (st.color && st.color !== "speed") add("color", st.color);
  if (st.labels && st.labels !== "auto") add("labels", st.labels);
  if (st.lines === false) add("lines", "0");
  if (st.pareto === true) add("pareto", "1");
  if (st.preset && st.preset !== "__NONE__") add("preset", st.preset);
  if (st.theme === "light") add("theme", "light");
  if (st.exclude && String(st.exclude).trim()) add("exclude", String(st.exclude).trim());
  if (Array.isArray(st.exclProv) && st.exclProv.length > 0) add("exclProv", st.exclProv.join(","));
  return pairs.length ? `#${pairs.join("&")}` : "";
}

export function parseFilterStateHash(hashStr: string): ParsedHashState {
  const raw = String(hashStr || "").replace(/^#/, "").trim();
  const out: ParsedHashState = {};
  if (!raw) return out;
  for (const part of raw.split("&")) {
    if (!part) continue;
    const eq = part.indexOf("=");
    const k = decodeURIComponent((eq >= 0 ? part.slice(0, eq) : part).replace(/\+/g, " "));
    const v = eq >= 0 ? decodeURIComponent(part.slice(eq + 1).replace(/\+/g, " ")) : "";
    if (k === "zero" || k === "lines" || k === "pareto") {
      out[k] = v === "1" || v === "true";
    } else if (k === "exclProv") {
      out[k] = v ? v.split(",").filter(Boolean) : [];
    } else {
      out[k] = v;
    }
  }
  return out;
}

export function parseExcludeTerms(val: string | string[] | undefined): string[] {
  if (Array.isArray(val)) {
    return val.map((s) => String(s || "").trim().toLowerCase()).filter(Boolean);
  }
  const s = String(val || "");
  const terms: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === '"') {
      inQuotes = !inQuotes;
    } else if (ch === "," && !inQuotes) {
      const t = cur.trim().toLowerCase();
      if (t) terms.push(t);
      cur = "";
    } else {
      cur += ch;
    }
  }
  const last = cur.trim().toLowerCase();
  if (last) terms.push(last);
  return terms;
}

export function removeExcludeTerm(rawVal: string, termToRemove: string): string {
  const target = String(termToRemove || "").toLowerCase();
  let removed = false;
  const kept: string[] = [];
  for (const t of parseExcludeTerms(rawVal)) {
    if (!removed && t === target) {
      removed = true;
      continue;
    }
    kept.push(t.includes(",") ? `"${t}"` : t);
  }
  return kept.join(", ");
}

export function loadCustomPresets(): CustomPresetMap {
  try {
    if (typeof localStorage === "undefined" || !localStorage) return {};
    const raw = localStorage.getItem(CUSTOM_PRESETS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as CustomPresetMap)
      : {};
  } catch {
    return {};
  }
}

export function saveCustomPresets(presets: CustomPresetMap): boolean {
  try {
    if (typeof localStorage === "undefined" || !localStorage) return false;
    localStorage.setItem(CUSTOM_PRESETS_KEY, JSON.stringify(presets || {}));
    return true;
  } catch {
    return false;
  }
}

export function applyFiltersAndExclusions(
  rows: PreprocessedRow[],
  state: FilterState = {},
): PreprocessedRow[] {
  const creator = state.creator || "__ALL__";
  const minDate = state.minDate || "";
  const minII = Number(state.minII) || 0;
  const preset = state.preset || "__NONE__";
  const excludedSet = new Set(state.excludedProviders || []);
  const terms = parseExcludeTerms(state.excludeTerms ?? state.excludeModels ?? "");
  const customDef =
    preset.startsWith("custom:") && state.customPresets
      ? state.customPresets[preset.slice(7)] || null
      : null;
  const customExcluded = customDef ? new Set(customDef.excludedProviders || []) : null;
  const customTerms = customDef
    ? parseExcludeTerms(customDef.excludeTerms ?? customDef.excludeModels ?? "")
    : [];

  return rows.filter((r) => {
    if (creator !== "__ALL__" && r.creator !== creator) return false;
    if (minDate && (!r.release_date || r.release_date < minDate)) return false;
    if (minII > 0 && (r.intelligence_index === null || r.intelligence_index < minII)) return false;
    if (excludedSet.has(r.creator)) return false;
    if (customExcluded && customExcluded.has(r.creator)) return false;

    if (preset === "top_labs" && !TOP_FRONTIER_LABS.has(r.creator)) return false;
    if (preset === "big3" && !BIG3_LABS.has(r.creator)) return false;
    if (preset === "challengers" && BIG3_LABS.has(r.creator)) return false;
    if (preset === "reasoning_only") {
      const pv = r._pv || parseEffortVariant(r.name);
      if (!pv.isReasoning || pv.rank <= 1) return false;
    }
    if (preset === "paid_frontier") {
      const pv = r._pv || parseEffortVariant(r.name);
      if (r.cost_per_task === 0 || r.blended_price_3_to_1 === 0 || !pv.isReasoning) return false;
    }

    const allTerms = customTerms.length ? [...terms, ...customTerms] : terms;
    if (allTerms.length > 0) {
      const nameLc = r._nameLc ?? String(r.name || "").toLowerCase();
      const creatorLc = r._creatorLc ?? String(r.creator || "").toLowerCase();
      if (allTerms.some((t) => nameLc.includes(t) || creatorLc.includes(t))) return false;
    }
    return true;
  });
}
