/**
 * GraphMap: the guideline graph as a live map of the model's navigation.
 *
 * A left-to-right tree (root, domains, procedure concepts, decision tables, codes). While the model works, each
 * node it opens or records lights up and the newest one pulses; the edges it walked are drawn in the accent.
 * Each code leaf shows the facet values that select it, so the map reads as the decision tree the executor
 * applies. Once codes are decided, reported codes fill with their hue, codes the rules removed are struck out, and a
 * concept with a fact still to ask about carries a "?" badge. Selecting a code (here or on a code card) traces
 * its path from the root. A scrubber replays the navigation step by step.
 */
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import type { CodeProposed, CodeRejected, GraphNode, GraphSnapshot, NavigationStep, ProcedureFound, QuestionRaised } from "../contracts/events";
import { codeKey } from "../stream/present";
import { expandedDomains, layoutGraph, pathTo, visits, withoutFamilies } from "../stream/graph";
import { GraphOverview } from "./GraphOverview";
import "./GraphMap.css";

interface Props {
  graph: GraphSnapshot;
  steps: NavigationStep[];
  codes: CodeProposed[];
  rejected: CodeRejected[];
  questions: QuestionRaised[];
  procedures: Record<string, ProcedureFound>;
  hueOf: Record<string, number>;
  running: boolean;
  selectedCode: string | null;
  onSelectCode: (code: string | null) => void;
}

const REPLAY_MS = 260;
const PAD_X = 24;
const PAD_Y = 30;
const LABEL_W = 480;
const BOX_H = 26;
const BOX_PAD = 11;
const COL_GAP = 46;

let measurer: CanvasRenderingContext2D | null | undefined;
/** Rendered width of a node label; without a canvas (unit tests) a close estimate for the interface font. */
function textWidth(text: string): number {
  if (measurer === undefined) measurer = typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
  if (!measurer) return text.length * 6.9;
  measurer.font = '600 12px "IBM Plex Sans", system-ui, sans-serif';
  return measurer.measureText(text).width;
}

function clip(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
}

function words(value: string | null): string {
  return (value ?? "").replace(/_/g, " ").replace(/,/g, ", ");
}

export function describeStep(step: NavigationStep, labelOf: Record<string, string>): string {
  const where = step.node ? labelOf[step.node] ?? step.node : "";
  switch (step.tool) {
    case "open_node": return `Opened ${where}`;
    case "start_procedure": return `Recorded a procedure: ${where}`;
    case "submit_fact": return `${where}: ${words(step.facet)} = ${words(step.value)}`;
    case "link": return `Linked a step to ${where}`;
    case "search_note": return "Searched the note";
    case "finish": return "Finished navigating";
    default: return step.tool.replace(/_/g, " ");
  }
}

export function GraphMap({ graph, steps, codes, rejected, questions, procedures, hueOf, running, selectedCode, onSelectCode }: Props) {
  const [cursor, setCursor] = useState(steps.length);
  const [replaying, setReplaying] = useState(false);
  const [focus, setFocus] = useState(false);
  // "overview": the whole graph with a camera following the model; "tree": the readable decision tree.
  const [mode, setMode] = useState<"overview" | "tree">("overview");

  useEffect(() => {
    if (!replaying) setCursor(steps.length);
  }, [steps.length, replaying]);

  useEffect(() => {
    if (!replaying) return;
    if (cursor >= steps.length) {
      setReplaying(false);
      return;
    }
    const t = window.setTimeout(() => setCursor((c) => c + 1), REPLAY_MS);
    return () => window.clearTimeout(t);
  }, [replaying, cursor, steps.length]);

  const reported = useMemo(() => new Map(codes.map((c) => [c.code, c])), [codes]);
  const removed = useMemo(() => new Map(rejected.filter((r) => r.kind === "rule").map((r) => [r.code, r])), [rejected]);
  // "Visited only" keeps the domains the model entered (or that hold a reported code) and drops the rest.
  const nodes = useMemo(() => {
    const all = withoutFamilies(graph.nodes);
    if (!focus) return all;
    const keep = expandedDomains(all, steps, codes.map((c) => c.code), 0);
    const byId = Object.fromEntries(all.map((n) => [n.id, n]));
    // A domain is kept only if visited; anything below a domain follows its domain.
    const inKept = (n: GraphNode): boolean =>
      n.kind === "root" ? true : n.kind === "domain" ? keep.has(n.id) : n.parent ? inKept(byId[n.parent]) : false;
    return all.filter(inKept);
  }, [graph.nodes, focus, steps, codes]);
  const familyOf = useMemo(() => Object.fromEntries(graph.nodes.filter((n) => n.kind === "code")
    .map((n) => [n.id, graph.nodes.find((f) => f.id === n.parent)?.label ?? ""])), [graph.nodes]);
  const expanded = useMemo(() => expandedDomains(nodes, steps, codes.map((c) => c.code)), [nodes, steps, codes]);
  // Boxes are sized to their labels, and each column starts after the widest box of the one before, so no
  // edge or label ever crosses text.
  const boxW = useMemo(() => Object.fromEntries(nodes.filter((n) => n.kind !== "code")
    .map((n) => [n.id, Math.ceil(textWidth(n.label)) + BOX_PAD * 2])), [nodes]);
  const columns = useMemo(() => {
    const depthOf: Record<string, number> = { root: 0, domain: 1, concept: 2, code: 3 };
    const widest = [0, 0, 0];
    for (const n of nodes) if (n.kind !== "code") widest[depthOf[n.kind]] = Math.max(widest[depthOf[n.kind]], boxW[n.id]);
    const xs = [0];
    for (let d = 1; d <= 3; d++) xs.push(xs[d - 1] + widest[d - 1] + COL_GAP);
    return xs;
  }, [nodes, boxW]);
  const layout = useMemo(() => layoutGraph(nodes, expanded, columns), [nodes, expanded, columns]);
  const shown = steps.slice(0, cursor);
  const v = useMemo(() => visits(nodes, shown), [nodes, shown]);
  const labelOf = useMemo(() => Object.fromEntries(graph.nodes.map((n) => [n.id, n.label])), [graph.nodes]);
  const settled = !running && cursor >= steps.length;
  const path = useMemo(() => new Set(selectedCode ? pathTo(nodes, `code:${selectedCode}`) : []), [nodes, selectedCode]);
  const asking = useMemo(() => {
    const out = new Set<string>();
    for (const q of questions) {
      const pid = q.id?.split(":")[0];
      const proc = pid ? procedures[pid] : undefined;
      if (proc && q.kind !== "info") out.add(`concept:${proc.concept}`);
    }
    return out;
  }, [questions, procedures]);

  const width = layout.width + LABEL_W + PAD_X * 2;
  const height = layout.height + PAD_Y * 2;
  const current = shown[shown.length - 1];

  return (
    <div className={`graphmap${running ? " is-live" : ""}`}>
      <div className="graphmap-head">
        <div className="graphmap-ticker" aria-live="polite">
          {current ? (
            <>
              <span className="graphmap-step mono">Step {current.step}</span>
              <span className="graphmap-what">{describeStep(current, labelOf)}</span>
            </>
          ) : (
            <span className="graphmap-what is-muted">Waiting for the model to open the graph…</span>
          )}
        </div>
        <div className="graphmap-controls">
          <input type="range" min={0} max={steps.length} value={cursor} aria-label="Navigation step"
            disabled={running || steps.length === 0}
            onChange={(e) => { setReplaying(false); setCursor(Number(e.target.value)); }} />
          <div className="graphmap-mode" role="radiogroup" aria-label="Graph view">
            {(["overview", "tree"] as const).map((m) => (
              <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}>
                {m === "overview" ? "Whole graph" : "Tree"}
              </button>
            ))}
          </div>
          {mode === "tree" && (
            <button type="button" className={`graphmap-focus${focus ? " is-on" : ""}`} aria-pressed={focus}
              onClick={() => setFocus((f) => !f)}>Visited only</button>
          )}
          <button type="button" className="btn btn-secondary graphmap-replay" disabled={running || steps.length === 0}
            onClick={() => { setCursor(0); setReplaying(true); }}>
            {replaying ? "Replaying…" : "Replay"}
          </button>
        </div>
      </div>

      {mode === "overview" ? (
        <GraphOverview nodes={graph.nodes} steps={shown} codes={codes} rejected={rejected} hueOf={hueOf}
          settled={settled} live={running || replaying} selectedCode={selectedCode} onSelectCode={onSelectCode} />
      ) : (
      <div className="graphmap-canvas">
        <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMinYMin meet" role="img"
          aria-label="Guideline graph with the model's navigation path">
          <defs>
            {/* Sized to the drawing, not to each path: a horizontal path has a zero-height box, which would hide it. */}
            <linearGradient id="gm-walk" gradientUnits="userSpaceOnUse" x1={PAD_X} y1={0} x2={width - LABEL_W} y2={0}>
              <stop offset="0" className="gm-stop-a" />
              <stop offset="1" className="gm-stop-b" />
            </linearGradient>
          </defs>
          <g transform={`translate(${PAD_X},${PAD_Y})`}>
            {layout.visible.filter((n) => n.parent && layout.positions[n.parent]).map((n) => {
              const a = layout.positions[n.parent!];
              const b = layout.positions[n.id];
              const x1 = a.x + (boxW[n.parent!] ?? 0);
              const x2 = b.x;
              const mid = (x1 + x2) / 2;
              const walked = (v.count[n.id] ?? 0) > 0 || (settled && n.kind === "code" && reported.has(n.label));
              const onPath = path.has(n.id) && path.has(n.parent!);
              return (
                <path key={`e-${n.id}`} className={`gm-edge${walked ? " is-walked" : ""}${onPath ? " is-path" : ""}`}
                  d={`M${x1},${a.y} C${mid},${a.y} ${mid},${b.y} ${x2},${b.y}`} />
              );
            })}
            {layout.visible.map((n) => {
              const p = layout.positions[n.id];
              const count = v.count[n.id] ?? 0;
              const code = n.kind === "code" ? reported.get(n.label) : undefined;
              const gone = n.kind === "code" && settled ? removed.get(n.label) : undefined;
              const active = v.active === n.id && (running || replaying);
              const cls = [
                "gm-node", `is-${n.kind}`,
                count > 0 ? "is-visited" : "",
                active ? "is-active" : "",
                v.recorded.has(n.id) ? "is-recorded" : "",
                settled && code ? "is-reported" : "",
                gone ? "is-removed" : "",
                path.has(n.id) ? "is-path" : "",
                selectedCode && n.kind === "code" && n.label === selectedCode ? "is-selected" : "",
              ].filter(Boolean).join(" ");
              const style = code ? ({ "--hue": `var(--code-${hueOf[codeKey(code)] ?? 0})` } as CSSProperties) : undefined;
              if (n.kind !== "code") {
                const w = boxW[n.id];
                return (
                  <g key={n.id} className={cls} transform={`translate(${p.x},${p.y})`}>
                    <title>{n.label}</title>
                    {active && <rect className="gm-pulse" x={-3} y={-BOX_H / 2 - 3} width={w + 6} height={BOX_H + 6} rx={9} />}
                    <rect className="gm-box" x={0} y={-BOX_H / 2} width={w} height={BOX_H} rx={6} />
                    <text className="gm-label" x={BOX_PAD} y={4}>{n.label}</text>
                    {n.kind === "concept" && settled && asking.has(n.id) && (
                      <g className="gm-ask" transform={`translate(${w},${-BOX_H / 2})`}>
                        <circle r={7} /><text y={3.4}>?</text>
                      </g>
                    )}
                  </g>
                );
              }
              const r = 5.5;
              const detail = gone ? gone.reason : n.detail ?? "";
              return (
                <g key={n.id} className={cls} style={style} transform={`translate(${p.x + r + 1},${p.y})`}
                  onClick={() => onSelectCode(selectedCode === n.label ? null : n.label)}
                  role="button" tabIndex={0}
                  onKeyDown={(e) => { if (e.key === "Enter") onSelectCode(n.label); }}>
                  <title>{`${n.label} ${n.detail ?? ""} (${familyOf[n.id]})`}</title>
                  <circle className="gm-dot" r={r} />
                  {gone && <line className="gm-strike" x1={-r - 3} y1={0} x2={r + 3} y2={0} />}
                  <text className="gm-label is-code" x={r + 9} y={4}>
                    <tspan className="gm-code mono">{n.label}</tspan>
                    {n.condition && !gone && <tspan className="gm-cond" dx={10}>{clip(n.condition, 34)}</tspan>}
                    {(() => {
                      // With a deciding value shown, keep the descriptor only if a meaningful part of it fits.
                      const room = n.condition && !gone ? 44 - n.condition.length : 50;
                      return room >= 18 ? <tspan className="gm-detail" dx={10}>{clip(detail, room)}</tspan> : null;
                    })()}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>
      </div>
      )}

      <ul className="graphmap-legend" aria-label="Legend">
        <li><span className="lg is-visited" />Visited</li>
        <li><span className="lg is-recorded" />Procedure recorded</li>
        <li><span className="lg is-reported" />Code reported</li>
        <li><span className="lg is-removed" />Removed by a rule</li>
        <li><span className="lg is-ask">?</span>Asks the surgeon</li>
      </ul>
    </div>
  );
}
