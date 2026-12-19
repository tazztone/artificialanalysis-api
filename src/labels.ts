import { FAMILY_LABEL_ANGLES, FAMILY_LABEL_RINGS, LABEL_DIRS } from "./constants";
import { normCoord, offsetCoord, parseEffortVariant } from "./data";
import { shortLabel } from "./format";
import type {
  Bounds,
  FamilyLabelCandidate,
  LabelBox,
  PlacedFamilyLabel,
  PlacedLabel,
  PreprocessedRow,
} from "./types";

export function titleObj(text: string): {
  text: string;
  x: number;
  y: number;
  xanchor: "left";
  yanchor: "top";
} {
  return { text, x: 0, y: 0.96, xanchor: "left", yanchor: "top" };
}

export function placeLabels(
  candidates: PreprocessedRow[],
  xKey: string,
  yKey: string,
  scale: string,
  bounds: Bounds,
  allPoints?: PreprocessedRow[],
  frontierIds: Set<string | null> | null = null,
): PlacedLabel[] {
  const isLog = scale === "log";
  const getX = bounds.plotX || ((r: PreprocessedRow) => r[xKey] as number | null);
  const pts: Array<{ nx: number; ny: number }> = [];
  for (const p of allPoints || candidates) {
    const px = getX(p);
    const py = p[yKey] as number | null | undefined;
    if (px === null || px === undefined || py === null || py === undefined) continue;
    if (isLog && px <= 0) continue;
    pts.push({
      nx: normCoord(px, bounds.xMin, bounds.xMax, isLog),
      ny: normCoord(py, bounds.yMin, bounds.yMax, false),
    });
  }
  const placed: PlacedLabel[] = [];
  const placedBoxes: LabelBox[] = [];
  for (const r of candidates) {
    const xv = getX(r);
    const yv = r[yKey] as number | null | undefined;
    if (xv === null || xv === undefined || yv === null || yv === undefined) continue;
    if (isLog && xv <= 0) continue;
    const nx = normCoord(xv, bounds.xMin, bounds.xMax, isLog);
    const ny = normCoord(yv, bounds.yMin, bounds.yMax, false);
    const label = shortLabel(r.name);
    const w = Math.min(0.28, 0.045 + label.length * 0.0075);
    const h = 0.044;

    let order: number[];
    if (nx > 0.78) {
      order = [3, 5, 7, 0, 1, 2, 4, 6];
    } else if (nx < 0.12) {
      order = [2, 4, 6, 0, 1, 3, 5, 7];
    } else if (frontierIds && frontierIds.has(r.id)) {
      order = [3, 0, 7, 2, 1, 5, 4, 6];
    } else if (placed.length % 2 === 0) {
      order = [0, 1, 2, 3, 4, 5, 6, 7];
    } else {
      order = [1, 0, 4, 5, 2, 3, 6, 7];
    }

    let chosen: { d: (typeof LABEL_DIRS)[number]; box: LabelBox } | null = null;
    for (const dirIdx of order) {
      const d = LABEL_DIRS[dirIdx];
      const x0 = d.ax === 1 ? nx + d.dx : d.ax === -1 ? nx + d.dx - w : nx + d.dx - w / 2;
      const x1 = x0 + w;
      const y0 = d.ay === 1 ? ny + d.dy : d.ay === -1 ? ny + d.dy - h : ny + d.dy - h / 2;
      const y1 = y0 + h;
      if (x0 < -0.08 || x1 > 1.08 || y0 < -0.1 || y1 > 1.12) continue;
      const hitsBox = placedBoxes.some(
        (b) => !(x1 < b.x0 - 0.008 || x0 > b.x1 + 0.008 || y1 < b.y0 - 0.006 || y0 > b.y1 + 0.006),
      );
      if (hitsBox) continue;
      const hitsDot = pts.some(
        (pt) => pt.nx >= x0 - 0.016 && pt.nx <= x1 + 0.016 && pt.ny >= y0 - 0.024 && pt.ny <= y1 + 0.024,
      );
      if (hitsDot) continue;
      chosen = { d, box: { x0, x1, y0, y1 } };
      break;
    }
    if (!chosen) continue;

    placedBoxes.push(chosen.box);
    placed.push({
      row: r,
      x: offsetCoord(xv, chosen.d.dx, bounds.xMin, bounds.xMax, isLog),
      y: offsetCoord(yv, chosen.d.dy, bounds.yMin, bounds.yMax, false),
      nx,
      ny,
      label,
      textposition: chosen.d.pos,
    });
  }
  return placed;
}

export function segIntersectsSeg(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cx: number,
  cy: number,
  dx: number,
  dy: number,
): boolean {
  const ccw = (p1x: number, p1y: number, p2x: number, p2y: number, p3x: number, p3y: number) =>
    (p3y - p1y) * (p2x - p1x) > (p2y - p1y) * (p3x - p1x);
  return (
    ccw(ax, ay, cx, cy, dx, dy) !== ccw(bx, by, cx, cy, dx, dy) &&
    ccw(ax, ay, bx, by, cx, cy) !== ccw(ax, ay, bx, by, dx, dy)
  );
}

export function segIntersectsBox(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  box: LabelBox,
  pad = 2,
): boolean {
  const x0 = box.x0 - pad;
  const x1 = box.x1 + pad;
  const y0 = box.y0 - pad;
  const y1 = box.y1 + pad;
  if (Math.max(ax, bx) < x0 || Math.min(ax, bx) > x1 || Math.max(ay, by) < y0 || Math.min(ay, by) > y1) {
    return false;
  }
  if ((ax >= x0 && ax <= x1 && ay >= y0 && ay <= y1) || (bx >= x0 && bx <= x1 && by >= y0 && by <= y1)) {
    return true;
  }
  return (
    segIntersectsSeg(ax, ay, bx, by, x0, y0, x1, y0) ||
    segIntersectsSeg(ax, ay, bx, by, x1, y0, x1, y1) ||
    segIntersectsSeg(ax, ay, bx, by, x1, y1, x0, y1) ||
    segIntersectsSeg(ax, ay, bx, by, x0, y1, x0, y0)
  );
}

export function buildFamilyLabelCandidates(
  candidateRows: PreprocessedRow[] | null | undefined,
  frontierIdSet: Set<string | null> | null,
  search: string,
  matches: (r: PreprocessedRow) => boolean,
  plotX: (r: PreprocessedRow) => number | null,
  yKey = "intelligence_index",
): FamilyLabelCandidate[] {
  const groups = new Map<
    string,
    { familyKey: string; creator: string; familyLabel: string; rows: PreprocessedRow[] }
  >();
  for (const r of candidateRows || []) {
    const pv = r._pv || parseEffortVariant(r.name);
    const fKey = r._familyKey || JSON.stringify([r.creator, pv.family]);
    if (!groups.has(fKey)) {
      groups.set(fKey, {
        familyKey: fKey,
        creator: r.creator,
        familyLabel: shortLabel(pv.family || r.name),
        rows: [],
      });
    }
    groups.get(fKey)!.rows.push(r);
  }
  const numY = (r: PreprocessedRow) => {
    const v = r[yKey];
    return typeof v === "number" && Number.isFinite(v) ? v : 0;
  };
  const items: FamilyLabelCandidate[] = [];
  for (const g of groups.values()) {
    const descY = [...g.rows].sort(
      (a, b) =>
        numY(b) - numY(a) ||
        ((b._pv && b._pv.rank) ?? -1) - ((a._pv && a._pv.rank) ?? -1) ||
        (plotX(b) ?? 0) - (plotX(a) ?? 0),
    );
    const ascY = [...g.rows].sort(
      (a, b) => numY(a) - numY(b) || (plotX(a) ?? 0) - (plotX(b) ?? 0),
    );
    const frontierRows = descY.filter((r) => frontierIdSet && frontierIdSet.has(r.id));
    const anchors: PreprocessedRow[] = [];
    const seenAnchor = new Set<string>();
    const pushAnchor = (r: PreprocessedRow | undefined) => {
      if (!r) return;
      const key = r.id || r.name;
      if (!seenAnchor.has(key)) {
        seenAnchor.add(key);
        anchors.push(r);
      }
    };
    pushAnchor(descY[0]);
    pushAnchor(ascY[0]);
    if (frontierRows.length > 0) pushAnchor(frontierRows[0]);
    if (ascY.length >= 3) pushAnchor(ascY[Math.floor(ascY.length / 2)]);
    items.push({
      familyKey: g.familyKey,
      creator: g.creator,
      label: g.familyLabel,
      anchors,
      maxII: descY[0].intelligence_index ?? 0,
      touchesFrontier: frontierRows.length > 0,
      matchesSearch: Boolean(search) && g.rows.some((r) => matches(r)),
    });
  }
  const roundRobinByCreator = (list: FamilyLabelCandidate[]): FamilyLabelCandidate[] => {
    const byCreator = new Map<string, FamilyLabelCandidate[]>();
    for (const it of [...list].sort((a, b) => b.maxII - a.maxII)) {
      if (!byCreator.has(it.creator)) byCreator.set(it.creator, []);
      byCreator.get(it.creator)!.push(it);
    }
    const queues = [...byCreator.values()];
    const out: FamilyLabelCandidate[] = [];
    let idx = 0;
    let active = true;
    while (active) {
      active = false;
      for (const q of queues) {
        if (idx < q.length) {
          out.push(q[idx]);
          active = true;
        }
      }
      idx += 1;
    }
    return out;
  };
  const searchList = items.filter((it) => it.matchesSearch).sort((a, b) => b.maxII - a.maxII);
  const frontierList = roundRobinByCreator(items.filter((it) => !it.matchesSearch && it.touchesFrontier));
  const restList = roundRobinByCreator(items.filter((it) => !it.matchesSearch && !it.touchesFrontier));
  return [...searchList, ...frontierList, ...restList];
}

export function placeFamilyLabels(
  familyGroups: FamilyLabelCandidate[] | null | undefined,
  xKey: string,
  yKey: string,
  scale: string,
  bounds: Bounds,
  allPoints: PreprocessedRow[] | null | undefined,
  opts: { yLog?: boolean; plotW?: number; plotH?: number; maxLabels?: number } = {},
): PlacedFamilyLabel[] {
  const isLog = scale === "log";
  const yLog = Boolean(opts.yLog);
  const getX = bounds.plotX || ((r: PreprocessedRow) => r[xKey] as number | null);
  const plotW = opts.plotW || 1120;
  const plotH = opts.plotH || 400;
  const maxLabels = opts.maxLabels || 30;
  const toNormX = (v: number) => {
    if (bounds.xRange && bounds.xRange[1] !== bounds.xRange[0]) {
      const xv = isLog ? Math.log10(v) : v;
      return (xv - bounds.xRange[0]) / (bounds.xRange[1] - bounds.xRange[0]);
    }
    return normCoord(v, bounds.xMin, bounds.xMax, isLog);
  };
  const toNormY = (v: number) => {
    if (bounds.yRange && bounds.yRange[1] !== bounds.yRange[0]) {
      const yv = yLog ? Math.log10(v) : v;
      return (yv - bounds.yRange[0]) / (bounds.yRange[1] - bounds.yRange[0]);
    }
    return normCoord(v, bounds.yMin, bounds.yMax, yLog);
  };
  const pts: Array<{ px: number; py: number }> = [];
  for (const p of allPoints || []) {
    const pxVal = getX(p);
    const pyVal = p[yKey] as number | null | undefined;
    if (pxVal === null || pxVal === undefined || pyVal === null || pyVal === undefined) continue;
    if (isLog && pxVal <= 0) continue;
    if (yLog && pyVal <= 0) continue;
    pts.push({
      px: toNormX(pxVal) * plotW,
      py: (1 - toNormY(pyVal)) * plotH,
    });
  }
  const placed: PlacedFamilyLabel[] = [];
  const placedBoxes: LabelBox[] = [];
  const placedSegs: Array<{ x0: number; y0: number; x1: number; y1: number }> = [];
  for (const grp of familyGroups || []) {
    if (placed.length >= maxLabels) break;
    const label = grp.label;
    const w = Math.min(210, 22 + label.length * 6.8);
    const h = 24;
    let best: PlacedFamilyLabel | null = null;
    for (let anchorIdx = 0; anchorIdx < grp.anchors.length; anchorIdx++) {
      const r = grp.anchors[anchorIdx];
      const xv = getX(r);
      const yv = r[yKey] as number | null | undefined;
      if (xv === null || xv === undefined || yv === null || yv === undefined) continue;
      if (isLog && xv <= 0) continue;
      if (yLog && yv <= 0) continue;
      const nx = toNormX(xv);
      const ny = toNormY(yv);
      const dotPx = nx * plotW;
      const dotPy = (1 - ny) * plotH;
      const angles: readonly number[] =
        nx > 0.78
          ? [
              Math.PI,
              (-3 * Math.PI) / 4,
              (3 * Math.PI) / 4,
              (-5 * Math.PI) / 6,
              (5 * Math.PI) / 6,
              -Math.PI / 2,
              Math.PI / 2,
              -Math.PI / 4,
              Math.PI / 4,
              -Math.PI / 6,
              Math.PI / 6,
              0,
            ]
          : nx < 0.14
            ? [
                0,
                -Math.PI / 4,
                Math.PI / 4,
                -Math.PI / 6,
                Math.PI / 6,
                -Math.PI / 2,
                Math.PI / 2,
                (-3 * Math.PI) / 4,
                (3 * Math.PI) / 4,
                (-5 * Math.PI) / 6,
                (5 * Math.PI) / 6,
                Math.PI,
              ]
            : FAMILY_LABEL_ANGLES;
      for (let ringIdx = 0; ringIdx < FAMILY_LABEL_RINGS.length; ringIdx++) {
        const rad = FAMILY_LABEL_RINGS[ringIdx];
        for (const ang of angles) {
          const ax = Math.cos(ang) * rad;
          const ay = Math.sin(ang) * rad;
          const xanchor: "left" | "right" | "center" = ax > 6 ? "left" : ax < -6 ? "right" : "center";
          const yanchor: "top" | "bottom" | "middle" = ay > 6 ? "top" : ay < -6 ? "bottom" : "middle";
          const tipX = dotPx + ax;
          const tipY = dotPy + ay;
          const x0 = xanchor === "left" ? tipX : xanchor === "right" ? tipX - w : tipX - w / 2;
          const y0 = yanchor === "top" ? tipY : yanchor === "bottom" ? tipY - h : tipY - h / 2;
          const x1 = x0 + w;
          const y1 = y0 + h;
          if (x0 < -6 || x1 > plotW + 6 || y0 < -4 || y1 > plotH + 4) continue;
          const box: LabelBox = { x0, x1, y0, y1 };
          const hitsBox = placedBoxes.some(
            (b) => !(x1 < b.x0 - 6 || x0 > b.x1 + 6 || y1 < b.y0 - 6 || y0 > b.y1 + 6),
          );
          if (hitsBox) continue;
          const hitsSegBox =
            placedBoxes.some((b) => segIntersectsBox(dotPx, dotPy, tipX, tipY, b, 2)) ||
            placedSegs.some((s) => segIntersectsBox(s.x0, s.y0, s.x1, s.y1, box, 2));
          if (hitsSegBox) continue;
          const crossesSeg = placedSegs.some((s) =>
            segIntersectsSeg(dotPx, dotPy, tipX, tipY, s.x0, s.y0, s.x1, s.y1),
          );
          if (crossesSeg) continue;
          let dotHits = 0;
          for (const pt of pts) {
            if (Math.abs(pt.px - dotPx) < 1 && Math.abs(pt.py - dotPy) < 1) continue;
            if (pt.px >= x0 - 6 && pt.px <= x1 + 6 && pt.py >= y0 - 6 && pt.py <= y1 + 6) dotHits += 1;
          }
          const score =
            ringIdx * 18 + anchorIdx * 12 + dotHits * 45 + (ringIdx === 0 && dotHits > 0 ? 120 : 0);
          if (!best || score < best.score) {
            best = {
              score,
              row: r,
              familyKey: grp.familyKey,
              creator: grp.creator,
              label,
              anchorX: xv,
              anchorY: yv,
              ax,
              ay,
              xanchor,
              yanchor,
              touchesFrontier: grp.touchesFrontier,
              box,
              seg: { x0: dotPx, y0: dotPy, x1: tipX, y1: tipY },
            };
          }
        }
      }
    }
    if (!best) continue;
    placedBoxes.push(best.box);
    placedSegs.push(best.seg);
    placed.push(best);
  }
  return placed;
}
