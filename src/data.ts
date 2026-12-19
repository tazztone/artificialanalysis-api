import { EFFORT_RANKS, EFFORT_RE, LOG_TICK_CANDIDATES, TIME_LOG_TICK_CANDIDATES } from "./constants";
import { hoverText, shortLabel } from "./format";
import type { EffortVariant, LogTicks, ModelRow, PreprocessedRow, SortDir } from "./types";

export function parseEffortVariant(name: unknown): EffortVariant {
  const s = String(name ?? "").trim();
  const m = s.match(EFFORT_RE);
  if (!m) {
    return { family: s, tag: null, rank: -1, isReasoning: false };
  }
  const tag = m[1];
  const key = tag.toLowerCase();
  const family = s.slice(0, m.index).trim();
  if (key === "non-reasoning") {
    return { family, tag, rank: -1, isReasoning: false };
  }
  return { family, tag, rank: EFFORT_RANKS[key], isReasoning: true };
}

export function preprocessRows(rows: ModelRow[] | null | undefined): PreprocessedRow[] {
  const list = (rows || []) as PreprocessedRow[];
  for (const r of list) {
    const pv = parseEffortVariant(r.name);
    r._pv = pv;
    r._familyKey = JSON.stringify([r.creator, pv.family]);
    r._nameLc = String(r.name || "").toLowerCase();
    r._creatorLc = String(r.creator || "").toLowerCase();
    r._shortLabel = shortLabel(r.name);
    r.e2e_s = r.e2e_s ?? null;
    if (r.out_equiv_tokens_k === undefined) {
      r.out_equiv_tokens_k =
        r.cost_per_task !== null &&
        r.cost_per_task !== undefined &&
        r.cost_per_task > 0 &&
        r.price_1m_output !== null &&
        r.price_1m_output !== undefined &&
        r.price_1m_output > 0
          ? Number(((r.cost_per_task / r.price_1m_output) * 1000).toFixed(2))
          : null;
    }
    if (r.est_task_gen_s === undefined) {
      r.est_task_gen_s =
        r.out_equiv_tokens_k !== null &&
        r.output_tps !== null &&
        r.output_tps !== undefined &&
        r.output_tps > 0
          ? Number(((r.out_equiv_tokens_k * 1000) / r.output_tps).toFixed(2))
          : null;
    }
    r.est_500_tok_s =
      r.ttfat_s !== null && r.ttfat_s !== undefined && r.output_tps !== null && r.output_tps > 0
        ? r.ttfat_s + 500 / r.output_tps
        : null;
    r._hoverText = hoverText(r);
  }
  return list;
}

export function paretoFrontier<T extends Record<string, unknown>>(
  points: T[],
  xKey: string,
  yKey: string,
): T[] {
  const valid = points
    .filter((p) => {
      const xv = p[xKey];
      const yv = p[yKey];
      return typeof xv === "number" && typeof yv === "number" && xv >= 0;
    })
    .sort((a, b) => (a[xKey] as number) - (b[xKey] as number) || (b[yKey] as number) - (a[yKey] as number));
  const out: T[] = [];
  let bestY = -Infinity;
  for (const p of valid) {
    const yv = p[yKey] as number;
    if (yv > bestY) {
      out.push(p);
      bestY = yv;
    }
  }
  return out;
}

export function paretoFrontierMinMin<T extends Record<string, unknown>>(
  points: T[],
  xKey: string,
  yKey: string,
): T[] {
  const valid = points
    .filter((p) => {
      const xv = p[xKey];
      const yv = p[yKey];
      return typeof xv === "number" && typeof yv === "number" && xv >= 0 && yv >= 0;
    })
    .sort((a, b) => (a[xKey] as number) - (b[xKey] as number) || (a[yKey] as number) - (b[yKey] as number));
  const out: T[] = [];
  let bestY = Infinity;
  for (const p of valid) {
    const yv = p[yKey] as number;
    if (yv < bestY) {
      out.push(p);
      bestY = yv;
    }
  }
  return out;
}

export function paretoFrontier3D<T extends Record<string, unknown>>(
  points: T[],
  xKey: string,
  yKey: string,
  zKey: string,
): T[] {
  const valid = points.filter((p) => {
    const xv = p[xKey];
    const yv = p[yKey];
    const zv = p[zKey];
    return typeof xv === "number" && xv >= 0 && typeof yv === "number" && yv >= 0 && typeof zv === "number";
  });
  return valid.filter(
    (a) =>
      !valid.some(
        (b) =>
          b !== a &&
          (b[xKey] as number) <= (a[xKey] as number) &&
          (b[yKey] as number) <= (a[yKey] as number) &&
          (b[zKey] as number) >= (a[zKey] as number) &&
          ((b[xKey] as number) < (a[xKey] as number) ||
            (b[yKey] as number) < (a[yKey] as number) ||
            (b[zKey] as number) > (a[zKey] as number)),
      ),
  );
}

export function buildLogTicks(minX: number, maxX: number, isCost: boolean): LogTicks {
  if (!Number.isFinite(minX) || !Number.isFinite(maxX) || minX <= 0 || maxX <= 0) {
    return { tickvals: [], ticktext: [] };
  }
  const useTimeTicks = !isCost && maxX > 500;
  const candidates = useTimeTicks ? TIME_LOG_TICK_CANDIDATES : LOG_TICK_CANDIDATES;
  const lo = minX * 0.85;
  const hi = maxX * 1.15;
  const tickvals: number[] = [];
  let lastLog = -Infinity;
  for (const v of candidates) {
    if (v < lo || v > hi) continue;
    const lv = Math.log10(v);
    if (lv - lastLog >= 0.26) {
      tickvals.push(v);
      lastLog = lv;
    }
  }
  if (tickvals.length === 0) {
    const minExp = Math.floor(Math.log10(minX));
    const maxExp = Math.ceil(Math.log10(maxX));
    for (let e = minExp; e <= maxExp; e++) {
      const v = Number((10 ** e).toPrecision(12));
      if (v >= lo && v <= hi) tickvals.push(v);
    }
  }
  if (tickvals.length === 0) {
    const nearest = candidates.reduce((best, v) =>
      Math.abs(Math.log10(v) - Math.log10(minX)) < Math.abs(Math.log10(best) - Math.log10(minX)) ? v : best,
    );
    tickvals.push(nearest);
  }
  const ticktext = tickvals.map((v) => {
    if (isCost) return `$${v}`;
    if (useTimeTicks && v >= 600) {
      return v >= 3600 ? `${v / 3600}h` : `${v / 60}m`;
    }
    return `${v}s`;
  });
  return { tickvals, ticktext };
}

export function computeSpeedBounds(
  values: Array<number | null | undefined>,
): { cmin: number; cmax: number } | null {
  const sorted = (values || [])
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v))
    .sort((a, b) => a - b);
  if (sorted.length < 10) return null;
  const cmin = sorted[Math.floor(sorted.length * 0.05)];
  const cmax = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))];
  if (!Number.isFinite(cmin) || !Number.isFinite(cmax) || cmax <= cmin) return null;
  return { cmin, cmax };
}

export function normCoord(val: number, min: number, max: number, isLog: boolean): number {
  if (isLog) {
    if (val <= 0 || min <= 0 || max <= 0) return 0;
    const lMin = Math.log10(min);
    const lMax = Math.log10(max);
    return lMax === lMin ? 0.5 : (Math.log10(val) - lMin) / (lMax - lMin);
  }
  return max === min ? 0.5 : (val - min) / (max - min);
}

export function edgeTextPos(nx: number, idx: number): string {
  if (nx > 0.78) return "top left";
  if (nx < 0.12) return "top right";
  return idx % 2 === 0 ? "top center" : "bottom center";
}

export function offsetCoord(val: number, dNorm: number, min: number, max: number, isLog: boolean): number {
  if (isLog) {
    const lSpan = min > 0 && max > 0 && max !== min ? Math.log10(max) - Math.log10(min) : 1;
    return val * 10 ** (dNorm * lSpan);
  }
  const span = max !== min ? max - min : 1;
  return val + dNorm * span;
}

export function sortModelRows<T extends Record<string, unknown>>(
  rows: T[] | null | undefined,
  sortKey = "intelligence_index",
  sortDir: SortDir = "desc",
): T[] {
  const dir = sortDir === "asc" ? 1 : -1;
  const isNil = (v: unknown) =>
    v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v)) || v === "";
  return [...(rows || [])].sort((a, b) => {
    const av = a ? a[sortKey] : null;
    const bv = b ? b[sortKey] : null;
    const aNil = isNil(av);
    const bNil = isNil(bv);
    const aName = String((a && a.name) || "");
    const bName = String((b && b.name) || "");
    if (aNil && bNil) return aName.localeCompare(bName);
    if (aNil) return 1;
    if (bNil) return -1;
    let cmp = 0;
    if (typeof av === "number" && typeof bv === "number") {
      cmp = av - bv;
    } else {
      cmp = String(av).localeCompare(String(bv));
    }
    if (cmp !== 0) return cmp * dir;
    return aName.localeCompare(bName);
  });
}
