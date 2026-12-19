import { formatInspectorData } from "./format";
import type {
  ChartDatum,
  FamilyHoverUpdate,
  HoverState,
  PinHandlers,
  PlotlyGraphDiv,
} from "./types";

export const pinnedByChart = new Map<string, ChartDatum>();

interface InspectorEl extends HTMLElement {
  __aaLastInspectorKey?: string;
  __aaPinHandlers?: PinHandlers;
}

interface PlotlyBoundElement extends Element {
  __data__?: Array<{ trace?: { index?: number; mode?: string; name?: string } }> & { i?: number };
}

export function setInspector(
  divId: string,
  datum: ChartDatum | null | undefined,
  pinHandlers?: PinHandlers,
): void {
  const el = document.getElementById(divId.replace("chart-", "inspector-")) as InspectorEl | null;
  if (!el) return;
  const activeDatum = datum || pinnedByChart.get(divId) || null;
  const isPinned = Boolean(!datum && pinnedByChart.has(divId)) || Boolean(pinHandlers);
  const stateKey = activeDatum ? `${activeDatum.id || activeDatum.name}|${isPinned ? 1 : 0}` : "EMPTY";
  if (!pinHandlers && el.__aaLastInspectorKey === stateKey) return;
  el.__aaLastInspectorKey = stateKey;
  el.className = isPinned ? "hover-inspector is-pinned" : "hover-inspector";
  if (!activeDatum) {
    el.innerHTML =
      '<div class="inspector-text">Hover a point for details. <span>· Click any dot to pin &amp; filter</span></div>';
    return;
  }
  el.innerHTML = `<div class="inspector-text">${formatInspectorData(activeDatum, isPinned)}</div>`;
  const handlers = pinHandlers || (isPinned ? el.__aaPinHandlers : null);
  if (isPinned && handlers) {
    el.__aaPinHandlers = handlers;
    const bar = document.createElement("div");
    bar.className = "inspector-actions";
    const addBtn = (label: string, fn: () => void, title?: string) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "inspector-btn";
      b.textContent = label;
      if (title) b.title = title;
      b.addEventListener("click", fn);
      bar.appendChild(b);
    };
    addBtn("Hide model", () => handlers.onHide(activeDatum), `Hide ${activeDatum.name}`);
    if (activeDatum.creator) {
      addBtn(`Only ${activeDatum.creator}`, () => handlers.onOnlyCreator(activeDatum));
    }
    addBtn("Search family", () => handlers.onSearchFamily(activeDatum));
    addBtn("Unpin", () => handlers.onUnpin());
    el.appendChild(bar);
  }
}

export function computeFamilyHoverUpdate(
  hoverState: HoverState | null | undefined,
  hoveredDatum: ChartDatum | null | undefined,
): FamilyHoverUpdate {
  const scatterTraces = (hoverState && hoverState.scatterTraces) || [];
  const traceIndices = scatterTraces.map((st) => st.traceIdx);
  if (!hoveredDatum || !hoveredDatum.familyKey) {
    return {
      traceIndices,
      opacities: scatterTraces.map((st) => st.baseOpacity),
      lineX: [],
      lineY: [],
      lineTags: [],
      lineVisible: false,
    };
  }
  const targetKey = hoveredDatum.familyKey;
  const opacities: Array<number | number[]> = [];
  const reasoningPts: HoverState["scatterTraces"][number]["points"] = [];
  for (const st of scatterTraces) {
    opacities.push(st.points.map((pt) => (pt.familyKey === targetKey ? 1.0 : 0.12)));
    for (const pt of st.points) {
      if (pt.familyKey === targetKey && pt.isReasoning === true) {
        reasoningPts.push(pt);
      }
    }
  }
  reasoningPts.sort((a, b) => a.rank - b.rank || (a.x ?? 0) - (b.x ?? 0));
  const lineX = reasoningPts.map((p) => p.x);
  const lineY = reasoningPts.map((p) => p.y);
  const lineTags = reasoningPts.map((p) => p.tag || "");
  return {
    traceIndices,
    opacities,
    lineX,
    lineY,
    lineTags,
    lineVisible: lineX.length >= 2,
  };
}

export function applyFamilyHoverVisual(
  gd: PlotlyGraphDiv | null | undefined,
  hoverState: HoverState | null | undefined,
  datum: ChartDatum | null | undefined,
): boolean {
  const scatterLayer = gd && typeof gd.querySelector === "function" ? gd.querySelector(".scatterlayer") : null;
  if (!scatterLayer || !hoverState) return false;
  const traceMap = new Map((hoverState.scatterTraces || []).map((st) => [st.traceIdx, st]));
  const targetKey = datum && datum.familyKey ? datum.familyKey : null;
  const traceEls = scatterLayer.querySelectorAll("g.trace");
  for (const g of traceEls) {
    const bound = g as PlotlyBoundElement;
    const d0 = bound.__data__ && bound.__data__[0];
    const traceObj = d0 && d0.trace;
    const tIdx = traceObj && typeof traceObj.index === "number" ? traceObj.index : -1;
    const st = traceMap.get(tIdx);
    if (!st) {
      if (traceObj && traceObj.mode === "lines" && traceObj.name !== "Pareto Frontier") {
        for (const lineEl of g.querySelectorAll("path.js-line")) {
          if (lineEl instanceof HTMLElement || lineEl instanceof SVGElement) {
            lineEl.style.opacity = targetKey ? "0.08" : "";
          }
        }
      }
      continue;
    }
    for (const ptEl of g.querySelectorAll("path.point")) {
      const htmlOrSvg = ptEl as SVGElement & { __data__?: { i?: number } };
      if (!targetKey) {
        htmlOrSvg.style.opacity = "";
      } else {
        const pIdx = htmlOrSvg.__data__ && typeof htmlOrSvg.__data__.i === "number" ? htmlOrSvg.__data__.i : -1;
        const pt = st.points[pIdx];
        htmlOrSvg.style.opacity = pt && pt.familyKey === targetKey ? "1" : "0.12";
      }
    }
  }
  if (gd && typeof gd.querySelectorAll === "function") {
    const labelFamilies = hoverState.labelFamilies || [];
    let annEls = gd.querySelectorAll(".infolayer g.annotation, .infolayer .annotation");
    if (!annEls || annEls.length === 0) {
      annEls = gd.querySelectorAll(".infolayer .annotation-text-g, .infolayer .annotation-arrow-g");
    }
    for (const annEl of annEls) {
      const el = annEl as SVGElement | HTMLElement;
      let idxAttr = el.getAttribute("data-index");
      if ((idxAttr === null || idxAttr === "") && el.parentNode instanceof Element) {
        idxAttr = el.parentNode.getAttribute("data-index");
      }
      const famAttr = el.getAttribute("data-family");
      const fam =
        famAttr || (idxAttr !== null && idxAttr !== "" ? labelFamilies[Number(idxAttr)] : undefined);
      if (fam === undefined) continue;
      el.style.opacity = !targetKey ? "" : fam === targetKey ? "1" : "0.14";
    }
  }
  let overlay = scatterLayer.querySelector(".aa-hover-family-layer");
  const svgNs = "http://www.w3.org/2000/svg";
  if (!overlay && typeof document !== "undefined" && typeof document.createElementNS === "function") {
    overlay = document.createElementNS(svgNs, "g");
    overlay.setAttribute("class", "aa-hover-family-layer");
    overlay.setAttribute("pointer-events", "none");
    scatterLayer.appendChild(overlay);
  }
  if (overlay) {
    if (typeof overlay.replaceChildren === "function") {
      overlay.replaceChildren();
    } else {
      while (overlay.firstChild) overlay.removeChild(overlay.firstChild);
    }
    if (
      targetKey &&
      gd &&
      gd._fullLayout &&
      gd._fullLayout.xaxis &&
      gd._fullLayout.yaxis &&
      typeof document !== "undefined" &&
      typeof document.createElementNS === "function"
    ) {
      const upd = computeFamilyHoverUpdate(hoverState, datum);
      if (upd.lineVisible) {
        const xa = gd._fullLayout.xaxis;
        const ya = gd._fullLayout.yaxis;
        const toPx = (ax: NonNullable<typeof xa>, v: number | null) => {
          if (v === null) return NaN;
          if (typeof ax.d2p === "function") return ax.d2p(v);
          if (typeof ax.c2p === "function") return ax.c2p(ax.type === "log" ? Math.log10(v) : v);
          return NaN;
        };
        const coords: Array<[number, number, string]> = [];
        for (let i = 0; i < upd.lineX.length; i++) {
          const px = toPx(xa, upd.lineX[i]);
          const py = toPx(ya, upd.lineY[i]);
          if (Number.isFinite(px) && Number.isFinite(py)) {
            coords.push([px, py, (upd.lineTags && upd.lineTags[i]) || ""]);
          }
        }
        if (coords.length >= 2) {
          const strokeColor = hoverState.hoverLineColor || "#f8fafc";
          const haloColor = hoverState.haloColor || "#0f172a";
          overlay.setAttribute(
            "style",
            `filter: drop-shadow(0 0 2px ${haloColor}) drop-shadow(0 0 2px ${haloColor});`,
          );
          const path = document.createElementNS(svgNs, "path");
          path.setAttribute(
            "d",
            coords.map(([x, y], idx) => `${idx === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`).join(" "),
          );
          path.setAttribute("fill", "none");
          path.setAttribute("stroke", strokeColor);
          path.setAttribute("stroke-width", "2.5");
          path.setAttribute("stroke-linecap", "round");
          path.setAttribute("stroke-linejoin", "round");
          overlay.appendChild(path);
          for (const [cx, cy, tag] of coords) {
            const circle = document.createElementNS(svgNs, "circle");
            circle.setAttribute("cx", cx.toFixed(1));
            circle.setAttribute("cy", cy.toFixed(1));
            circle.setAttribute("r", "6.5");
            circle.setAttribute("fill", "none");
            circle.setAttribute("stroke", strokeColor);
            circle.setAttribute("stroke-width", "2");
            overlay.appendChild(circle);
            if (tag) {
              const txt = document.createElementNS(svgNs, "text");
              txt.setAttribute("x", (cx + 8).toFixed(1));
              txt.setAttribute("y", (cy < 18 ? cy + 14 : cy - 8).toFixed(1));
              txt.setAttribute("fill", strokeColor);
              txt.setAttribute("stroke", haloColor);
              txt.setAttribute("stroke-width", "2.5");
              txt.setAttribute("paint-order", "stroke");
              txt.setAttribute("font-size", "10.5");
              txt.setAttribute("font-weight", "700");
              txt.textContent = tag;
              overlay.appendChild(txt);
            }
          }
        }
      }
    }
  }
  return true;
}

export function attachFamilyHover(
  divId: string,
  hoverState: HoverState,
  onModelClick?: (datum: ChartDatum, divId: string) => void,
): void {
  const gd = document.getElementById(divId) as PlotlyGraphDiv | null;
  if (!gd || typeof gd.on !== "function") return;
  gd.__aaHoverState = hoverState;
  gd.__aaOnModelClick = onModelClick;
  gd.__aaActiveFamilyKey = null;
  if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {
    clearTimeout(gd.__aaUnhoverTimer);
    gd.__aaUnhoverTimer = null;
  }
  if (gd.__aaRafId && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(gd.__aaRafId);
    gd.__aaRafId = null;
  }
  if (typeof gd.removeAllListeners === "function") {
    gd.removeAllListeners("plotly_hover");
    gd.removeAllListeners("plotly_unhover");
    gd.removeAllListeners("plotly_click");
    gd.removeAllListeners("plotly_relayout");
  }
  if (gd.__aaMouseLeave && typeof gd.removeEventListener === "function") {
    gd.removeEventListener("mouseleave", gd.__aaMouseLeave);
  }
  const scheduleVisualHover = (datum: ChartDatum | null) => {
    if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {
      clearTimeout(gd.__aaUnhoverTimer);
      gd.__aaUnhoverTimer = null;
    }
    const nextKey = datum && datum.familyKey ? datum.familyKey : null;
    if (nextKey === gd.__aaActiveFamilyKey) return;
    const applyVisual = () => {
      gd.__aaRafId = null;
      gd.__aaActiveFamilyKey = nextKey;
      applyFamilyHoverVisual(gd, gd.__aaHoverState, datum);
    };
    if (typeof requestAnimationFrame === "function") {
      if (gd.__aaRafId && typeof cancelAnimationFrame === "function") cancelAnimationFrame(gd.__aaRafId);
      gd.__aaRafId = requestAnimationFrame(applyVisual);
    } else {
      applyVisual();
    }
  };
  const restorePinnedOrClearImmediate = () => {
    if (gd.__aaUnhoverTimer && typeof clearTimeout === "function") {
      clearTimeout(gd.__aaUnhoverTimer);
      gd.__aaUnhoverTimer = null;
    }
    if (gd.__aaRafId && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(gd.__aaRafId);
      gd.__aaRafId = null;
    }
    const pinned = pinnedByChart.get(divId) || null;
    gd.__aaActiveFamilyKey = pinned && pinned.familyKey ? pinned.familyKey : null;
    applyFamilyHoverVisual(gd, gd.__aaHoverState, pinned);
  };
  gd.on("plotly_hover", (ev) => {
    const pt = ev && ev.points && ev.points[0];
    const datum = pt && pt.customdata;
    if (datum) setInspector(divId, datum);
    if (!datum || !datum.familyKey || !gd.__aaHoverState) return;
    scheduleVisualHover(datum);
  });
  gd.on("plotly_unhover", () => {
    setInspector(divId, null);
    if (!gd.__aaHoverState) return;
    const fallback = pinnedByChart.get(divId) || null;
    if (typeof window !== "undefined" && typeof setTimeout === "function") {
      if (gd.__aaUnhoverTimer) clearTimeout(gd.__aaUnhoverTimer);
      gd.__aaUnhoverTimer = setTimeout(() => {
        gd.__aaUnhoverTimer = null;
        scheduleVisualHover(pinnedByChart.get(divId) || null);
      }, 50);
    } else {
      scheduleVisualHover(fallback);
    }
  });
  gd.on("plotly_relayout", restorePinnedOrClearImmediate);
  gd.__aaMouseLeave = () => {
    restorePinnedOrClearImmediate();
    setInspector(divId, null);
  };
  if (typeof gd.addEventListener === "function") {
    gd.addEventListener("mouseleave", gd.__aaMouseLeave);
  }
  gd.on("plotly_click", (ev) => {
    const pt = ev && ev.points && ev.points[0];
    const datum = pt && pt.customdata;
    if (datum && typeof gd.__aaOnModelClick === "function") {
      gd.__aaOnModelClick(datum, divId);
    }
  });
}
