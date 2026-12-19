import type { ChartDatum, ModelRow } from "./types";

export function escHtml(s: unknown): string {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function shortLabel(name: unknown): string {
  return String(name ?? "").replace(/,\s*Default Fallback(?=\))/g, "");
}

export function fmt(v: number | null | undefined, unit = ""): string {
  return v === null || v === undefined ? "n/a" : `${Number(v).toFixed(Math.abs(v) < 1 ? 4 : 2)}${unit}`;
}

export function fmtClean(v: number | null | undefined, unit = ""): string {
  if (v === null || v === undefined) return "n/a";
  const n = Number(v);
  if (!Number.isFinite(n)) return "n/a";
  if (Number.isInteger(n)) return `${n}${unit}`;
  return `${n.toFixed(Math.abs(n) < 1 ? 4 : 2)}${unit}`;
}

export function formatDuration(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return "n/a";
  const n = Number(sec);
  if (!Number.isFinite(n)) return "n/a";
  if (n < 120) return `${n.toFixed(Math.abs(n) < 1 ? 2 : 1)}s`;
  if (n < 7200) return `${(n / 60).toFixed(1)}m`;
  return `${(n / 3600).toFixed(1)}h`;
}

export function formatTokensK(k: number | null | undefined): string {
  if (k === null || k === undefined) return "n/a";
  const n = Number(k);
  if (!Number.isFinite(n)) return "n/a";
  if (n >= 1000) return `${(n / 1000).toFixed(2)}M`;
  return `${Math.round(n)}k`;
}

export function formatSyncTime(iso: string | null | undefined): string {
  if (!iso) return "unknown";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

export function uniqueLabelMap<T extends { id: string | null; name: string; creator: string }>(
  rows: T[],
): Map<T, string> {
  const displayNames = rows.map((r) => shortLabel(r.name));
  const nameCounts = new Map<string, number>();
  for (const d of displayNames) nameCounts.set(d, (nameCounts.get(d) || 0) + 1);
  const baseLabels = rows.map((r, i) =>
    (nameCounts.get(displayNames[i]) || 0) > 1 ? `${displayNames[i]} (${r.creator})` : displayNames[i],
  );
  const baseCounts = new Map<string, number>();
  for (const lbl of baseLabels) baseCounts.set(lbl, (baseCounts.get(lbl) || 0) + 1);
  const out = new Map<T, string>();
  rows.forEach((r, i) => {
    const lbl = (baseCounts.get(baseLabels[i]) || 0) > 1 ? `${baseLabels[i]} [${r.id}]` : baseLabels[i];
    out.set(r, lbl);
  });
  return out;
}

export function hoverText(r: ModelRow): string {
  const genPart =
    r.est_task_gen_s !== null && r.est_task_gen_s !== undefined
      ? `<br>Est. Gen*: ${formatDuration(r.est_task_gen_s)}`
      : "";
  return (
    `<b>${escHtml(r.name)}</b> (${escHtml(r.creator)})` +
    `<br>Released: ${escHtml(r.release_date || "n/a")}` +
    `<br>Intelligence: ${fmt(r.intelligence_index)}` +
    `<br>Cost/Task: $${fmt(r.cost_per_task)}` +
    `<br>Blended 3:1: $${fmt(r.blended_price_3_to_1)}/1M` +
    `<br>Speed: ${fmt(r.output_tps, " tok/s")}` +
    `<br>E2E: ${formatDuration(r.e2e_s)}` +
    `<br>TTFAT: ${fmt(r.ttfat_s, "s")} (TTFT ${fmt(r.ttft_s, "s")})` +
    `<br>Out-Equiv Tok: ${formatTokensK(r.out_equiv_tokens_k)}${genPart}`
  );
}

export function formatInspectorData(d: ChartDatum | null | undefined, isPinned = false): string {
  if (!d) return "";
  const primary = [
    `<b>${escHtml(d.name)}</b> (${escHtml(d.creator || "n/a")})`,
    `II: ${fmtClean(d.intelligence_index)}`,
    `Cost/Task: $${fmt(d.cost_per_task)}`,
    `E2E: ${formatDuration(d.e2e_s)}`,
    `Speed: ${fmtClean(d.output_tps, " tok/s")}`,
  ];
  const secondary = [
    `TTFAT: ${fmt(d.ttfat_s, "s")} (TTFT ${fmt(d.ttft_s, "s")})`,
    `Blended 3:1: $${fmt(d.blended_price_3_to_1)}/1M`,
    `Out-Equiv Tok: ${formatTokensK(d.out_equiv_tokens_k)}`,
  ];
  if (d.est_task_gen_s !== null && d.est_task_gen_s !== undefined) {
    secondary.push(`Est. Gen*: ${formatDuration(d.est_task_gen_s)}`);
  }
  secondary.push(`Released: ${escHtml(d.release_date || "n/a")}`);
  const hint = isPinned ? "Pinned · Esc to unpin" : "Click point to pin actions";
  return (
    `<div class="inspector-line">${primary.join(" · ")}</div>` +
    `<div class="inspector-line inspector-line--muted">${secondary.join(" · ")} · <i>${hint}</i></div>`
  );
}

export function csvEscape(val: unknown): string {
  if (val === null || val === undefined) return "";
  const s = String(val);
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function buildFilteredCsv(rows: ModelRow[] | null | undefined): string {
  const headers = [
    "Model",
    "Creator",
    "Release Date",
    "Intelligence Index",
    "Cost/Task (USD)",
    "Blended 3:1 ($/1M)",
    "Speed (tok/s)",
    "TTFAT (s)",
    "TTFT (s)",
    "Cache Discount (%)",
    "E2E (s)",
    "Out-Equiv Tok/Task (k)",
    "Est. Task Gen* (s)",
  ];
  const lines = [headers.map(csvEscape).join(",")];
  for (const r of rows || []) {
    lines.push(
      [
        r.name,
        r.creator,
        r.release_date,
        r.intelligence_index,
        r.cost_per_task,
        r.blended_price_3_to_1,
        r.output_tps,
        r.ttfat_s,
        r.ttft_s,
        r.cache_discount_pct,
        r.e2e_s,
        r.out_equiv_tokens_k,
        r.est_task_gen_s,
      ]
        .map(csvEscape)
        .join(","),
    );
  }
  return lines.join("\r\n");
}
