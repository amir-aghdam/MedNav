/**
 * GraphOverview: the whole knowledge graph as a radial map, with a camera that follows the model.
 *
 * Before the model starts, the map shows every domain, procedure and code. While it navigates, the camera glides
 * to the domain it is working in and pulls back as it moves on; once the run settles, it frames the reported codes
 * and their paths. Dragging or zooming takes the camera over ("Follow" turns off); "Fit" shows the whole graph.
 * Labels appear as the view zooms in: domains always, procedures and codes when there is room for them.
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent, type WheelEvent } from "react";
import type { CodeProposed, CodeRejected, GraphNode, NavigationStep } from "../contracts/events";
import { codeKey } from "../stream/present";
import { cameraTarget, pathTo, radialLayout, visits, withoutFamilies, type Box } from "../stream/graph";
import "./GraphOverview.css";

interface Props {
  nodes: GraphNode[];
  steps: NavigationStep[];
  codes: CodeProposed[];
  rejected: CodeRejected[];
  hueOf: Record<string, number>;
  settled: boolean;
  /** Animate the active node (while running or replaying). */
  live: boolean;
  selectedCode: string | null;
  onSelectCode: (code: string | null) => void;
}

const GLIDE_MS = 900;

function ease(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function lerpBox(a: Box, b: Box, t: number): Box {
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, w: a.w + (b.w - a.w) * t, h: a.h + (b.h - a.h) * t };
}

export function GraphOverview({ nodes: raw, steps, codes, rejected, hueOf, settled, live, selectedCode, onSelectCode }: Props) {
  const nodes = useMemo(() => withoutFamilies(raw), [raw]);
  const L = useMemo(() => radialLayout(nodes), [nodes]);
  const [follow, setFollow] = useState(true);
  const [view, setView] = useState<Box>(L.bounds);
  const viewRef = useRef(view);
  viewRef.current = view;
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; box: Box } | null>(null);

  const reported = useMemo(() => new Map(codes.map((c) => [c.code, c])), [codes]);
  const removed = useMemo(() => new Set(rejected.filter((r) => r.kind === "rule").map((r) => r.code)), [rejected]);
  const v = useMemo(() => visits(nodes, steps), [nodes, steps]);
  const path = useMemo(() => new Set(selectedCode ? pathTo(nodes, `code:${selectedCode}`) : []), [nodes, selectedCode]);
  const target = useMemo(() => cameraTarget(L, nodes, steps, codes.map((c) => c.code), settled),
    [L, nodes, steps, codes, settled]);

  // Glide the camera to the target whenever it changes, unless the user has taken over.
  useEffect(() => {
    if (!follow) return;
    const from = viewRef.current;
    const start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / GLIDE_MS);
      setView(lerpBox(from, target, ease(t)));
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, follow]);

  const zoom = L.bounds.w / view.w;          // 1 = whole graph
  const showConcepts = zoom >= 1.8;
  const showCodes = zoom >= 3.2;
  const unit = view.w / 900;                 // screen-constant sizes in graph units (≈ 1 px at 900 px wide)

  function toGraph(clientX: number, clientY: number) {
    const r = svg.current!.getBoundingClientRect();
    const s = Math.max(view.w / r.width, view.h / r.height);       // preserveAspectRatio="xMidYMid meet"
    const ox = view.x + view.w / 2 - (r.width * s) / 2;
    const oy = view.y + view.h / 2 - (r.height * s) / 2;
    return { x: ox + (clientX - r.left) * s, y: oy + (clientY - r.top) * s, s };
  }

  function zoomBy(factor: number, cx?: number, cy?: number) {
    setFollow(false);
    setView((b) => {
      const c = cx === undefined ? { x: b.x + b.w / 2, y: b.y + b.h / 2 } : { x: cx, y: cy! };
      const w = Math.min(L.bounds.w * 1.2, Math.max(L.bounds.w / 40, b.w * factor));
      const h = (b.h / b.w) * w;
      return { x: c.x - ((c.x - b.x) / b.w) * w, y: c.y - ((c.y - b.y) / b.h) * h, w, h };
    });
  }

  function onWheel(e: WheelEvent<SVGSVGElement>) {
    const p = toGraph(e.clientX, e.clientY);
    zoomBy(e.deltaY > 0 ? 1.15 : 1 / 1.15, p.x, p.y);
  }

  function onPointerDown(e: PointerEvent<SVGSVGElement>) {
    if ((e.target as Element).closest(".go-code")) return;
    drag.current = { x: e.clientX, y: e.clientY, box: view };
    (e.target as Element).setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e: PointerEvent<SVGSVGElement>) {
    const d = drag.current;
    if (!d) return;
    const r = svg.current!.getBoundingClientRect();
    const s = Math.max(d.box.w / r.width, d.box.h / r.height);
    if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) setFollow(false);
    setView({ ...d.box, x: d.box.x - (e.clientX - d.x) * s, y: d.box.y - (e.clientY - d.y) * s });
  }

  const byId = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, n])), [nodes]);
  const edges = nodes.filter((n) => n.parent && L.positions[n.parent] && L.positions[n.id]);

  return (
    <div className="go">
      <svg ref={svg} className="go-canvas" viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        preserveAspectRatio="xMidYMid meet" role="img" aria-label="Whole knowledge graph with the model's navigation"
        onWheel={onWheel} onPointerDown={onPointerDown} onPointerMove={onPointerMove}
        onPointerUp={() => { drag.current = null; }} onPointerLeave={() => { drag.current = null; }}>
        <g className="go-rings">
          {L.rings.slice(1).map((r, i) => <circle key={i} r={r} style={{ strokeWidth: unit }} />)}
        </g>
        <g className="go-edges">
          {edges.map((n) => {
            const a = L.positions[n.parent!];
            const b = L.positions[n.id];
            const walked = (v.count[n.id] ?? 0) > 0 || (settled && n.kind === "code" && reported.has(n.label));
            const onPath = path.has(n.id) && path.has(n.parent!);
            return (
              <line key={n.id} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                className={`go-edge${walked ? " is-walked" : ""}${onPath ? " is-path" : ""}`}
                style={{ strokeWidth: (walked || onPath ? 1.8 : 0.7) * unit }} />
            );
          })}
        </g>
        <g className="go-nodes">
          {nodes.map((n) => {
            const p = L.positions[n.id];
            if (!p) return null;
            const count = v.count[n.id] ?? 0;
            const code = n.kind === "code" ? reported.get(n.label) : undefined;
            const gone = n.kind === "code" && settled && removed.has(n.label);
            const active = live && v.active === n.id;
            const cls = ["go-node", `is-${n.kind}`, count > 0 ? "is-visited" : "", active ? "is-active" : "",
              v.recorded.has(n.id) ? "is-recorded" : "", settled && code ? "is-reported" : "", gone ? "is-removed" : "",
              path.has(n.id) ? "is-path" : "", selectedCode === n.label && n.kind === "code" ? "is-selected" : ""]
              .filter(Boolean).join(" ");
            const style = code ? ({ "--hue": `var(--code-${hueOf[codeKey(code)] ?? 0})` } as CSSProperties) : undefined;
            const r = (n.kind === "root" ? 7 : n.kind === "domain" ? 6 : n.kind === "concept" ? 4 : code ? 4.2 : 2.4) * unit;
            const labelled = n.kind === "domain" || n.kind === "root"
              || (n.kind === "concept" && (showConcepts || count > 0))
              || (n.kind === "code" && (showCodes || (settled && code) || path.has(n.id)));
            const right = Math.cos(p.angle) >= 0;
            const dx = (r + 5 * unit) * (n.kind === "root" ? 0 : Math.cos(p.angle));
            const dy = (r + 5 * unit) * (n.kind === "root" ? 1.6 : Math.sin(p.angle));
            return (
              <g key={n.id} className={cls} style={style}
                {...(n.kind === "code" ? {
                  role: "button", tabIndex: 0, onClick: () => onSelectCode(selectedCode === n.label ? null : n.label),
                  onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") onSelectCode(n.label); },
                } : {})}>
                <title>{`${n.label}${n.detail ? ` ${n.detail}` : ""}`}</title>
                {active && <circle className="go-pulse" cx={p.x} cy={p.y} r={r * 3} style={{ strokeWidth: 1.5 * unit }} />}
                <circle className={n.kind === "code" ? "go-dot go-code" : "go-dot"} cx={p.x} cy={p.y} r={r}
                  style={{ strokeWidth: unit }} />
                {gone && <line className="go-strike" x1={p.x - r * 1.8} y1={p.y} x2={p.x + r * 1.8} y2={p.y}
                  style={{ strokeWidth: 1.4 * unit }} />}
                {labelled && (
                  <text className={`go-label is-${n.kind}`} x={p.x + dx} y={p.y + dy}
                    textAnchor={n.kind === "root" ? "middle" : right ? "start" : "end"} dominantBaseline="middle"
                    style={{ fontSize: (n.kind === "domain" || n.kind === "root" ? 12.5 : n.kind === "concept" ? 11 : 10.5) * unit }}>
                    {n.kind === "root" ? "Coding guidelines" : n.label}
                    {n.kind === "code" && byId[n.id]?.condition && showCodes ? ` · ${byId[n.id].condition}` : ""}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      </svg>
      <div className="go-controls">
        <button type="button" className={`go-follow${follow ? " is-on" : ""}`} aria-pressed={follow}
          onClick={() => setFollow((f) => !f)}>Follow model</button>
        <button type="button" aria-label="Zoom in" onClick={() => zoomBy(1 / 1.4)}>+</button>
        <button type="button" aria-label="Zoom out" onClick={() => zoomBy(1.4)}>−</button>
        <button type="button" onClick={() => { setFollow(false); setView(L.bounds); }}>Fit</button>
      </div>
      <p className="go-scale">{nodes.filter((n) => n.kind === "code").length.toLocaleString()} codes ·{" "}
        {nodes.filter((n) => n.kind === "concept").length.toLocaleString()} procedures ·{" "}
        {nodes.filter((n) => n.kind === "domain").length} domains</p>
    </div>
  );
}
