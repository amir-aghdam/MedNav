/**
 * Purpose: shape the guideline graph for the live map. Pure functions, no DOM.
 *
 * - layoutGraph: a left-to-right tidy tree (root, domains, concepts, families, codes). Every visible leaf takes
 *   its own row; a parent sits halfway between its first and last child. Domains not in `expanded` are leaves.
 * - expandedDomains: a small graph is shown whole; a large one opens only the domains the model visited or the
 *   reported codes belong to, so the map stays readable on the full guideline graph.
 * - pathTo: the chain of node ids from the root to a node (a code card's path).
 * - visits: how often the model touched each node (ancestors included), the latest node, and the concepts it
 *   recorded a procedure for.
 */
import type { GraphNode, NavigationStep } from "../contracts/events";

export const COL_W = 168;
export const ROW_H = 38;

export interface NodePos {
  x: number;
  y: number;
  depth: number;
}

export interface Layout {
  positions: Record<string, NodePos>;
  visible: GraphNode[];
  width: number;
  height: number;
}

function childrenOf(nodes: GraphNode[]): Record<string, GraphNode[]> {
  const out: Record<string, GraphNode[]> = {};
  for (const n of nodes) if (n.parent) (out[n.parent] ??= []).push(n);
  return out;
}

/** `columns` optionally gives each depth's x position (default: COL_W apart). */
export function layoutGraph(nodes: GraphNode[], expanded: Set<string>, columns?: number[]): Layout {
  const xAt = (depth: number) => columns?.[depth] ?? depth * COL_W;
  const kids = childrenOf(nodes);
  const root = nodes.find((n) => n.kind === "root");
  const positions: Record<string, NodePos> = {};
  const visible: GraphNode[] = [];
  if (!root) return { positions, visible, width: 0, height: 0 };
  let row = 0;
  let maxDepth = 0;
  const place = (node: GraphNode, depth: number): number => {
    visible.push(node);
    maxDepth = Math.max(maxDepth, depth);
    const open = node.kind !== "domain" || expanded.has(node.id);
    const children = open ? kids[node.id] ?? [] : [];
    let y: number;
    if (children.length === 0) {
      y = row * ROW_H;
      row += 1;
    } else {
      const ys = children.map((c) => place(c, depth + 1));
      y = (ys[0] + ys[ys.length - 1]) / 2;
    }
    positions[node.id] = { x: xAt(depth), y, depth };
    return y;
  };
  place(root, 0);
  return { positions, visible, width: xAt(maxDepth), height: Math.max(row - 1, 0) * ROW_H };
}

function domainOf(byId: Record<string, GraphNode>, id: string | null): string | null {
  let cur = id ? byId[id] : undefined;
  while (cur && cur.kind !== "domain") cur = cur.parent ? byId[cur.parent] : undefined;
  return cur ? cur.id : null;
}

export function expandedDomains(nodes: GraphNode[], steps: NavigationStep[], codes: string[], maxNodes = 90): Set<string> {
  const domains = nodes.filter((n) => n.kind === "domain").map((n) => n.id);
  if (nodes.length <= maxNodes) return new Set(domains);
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const out = new Set<string>();
  for (const s of steps) {
    const d = domainOf(byId, s.node);
    if (d) out.add(d);
  }
  for (const c of codes) {
    const d = domainOf(byId, `code:${c}`);
    if (d) out.add(d);
  }
  return out;
}

export function pathTo(nodes: GraphNode[], id: string): string[] {
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const chain: string[] = [];
  for (let cur: GraphNode | undefined = byId[id]; cur; cur = cur.parent ? byId[cur.parent] : undefined) {
    chain.unshift(cur.id);
  }
  return chain;
}

export interface Visits {
  count: Record<string, number>;
  active: string | null;
  recorded: Set<string>;
}

export function visits(nodes: GraphNode[], steps: NavigationStep[]): Visits {
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const count: Record<string, number> = {};
  const recorded = new Set<string>();
  let active: string | null = null;
  for (const s of steps) {
    if (!s.node || !byId[s.node]) continue;
    active = s.node;
    if (s.tool === "start_procedure" && s.ok) recorded.add(s.node);
    for (let cur: GraphNode | undefined = byId[s.node]; cur; cur = cur.parent ? byId[cur.parent] : undefined) {
      count[cur.id] = (count[cur.id] ?? 0) + 1;
    }
  }
  return { count, active, recorded };
}

/** The graph without its decision-table level: each code hangs directly under its procedure concept. */
export function withoutFamilies(nodes: GraphNode[]): GraphNode[] {
  const parentOf = Object.fromEntries(nodes.filter((n) => n.kind === "family").map((n) => [n.id, n.parent]));
  return nodes.filter((n) => n.kind !== "family")
    .map((n) => (n.parent && n.parent in parentOf ? { ...n, parent: parentOf[n.parent] ?? null } : n));
}

// ---------------------------------------------------------------- whole-graph overview

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface RadialPos {
  x: number;
  y: number;
  depth: number;
  angle: number;
}

export interface RadialLayout {
  positions: Record<string, RadialPos>;
  /** Ring radius per depth: root, domains, concepts, codes. */
  rings: [number, number, number, number];
  bounds: Box;
}

const RING_OF: Record<string, number> = { root: 0, domain: 1, concept: 2, code: 3 };
const LEAF_GAP = 7;          // arc length between neighbouring codes on the outer ring
const LABEL_MARGIN = 150;    // room around the outer ring for labels

/**
 * The whole graph (without the family level) as a radial tree: the root at the centre, domains, concepts and
 * codes on rings. Every leaf gets its own angle; a parent sits at the middle of its children's arc. The rings
 * grow with the number of leaves, so neighbouring codes stay at least LEAF_GAP apart.
 */
export function radialLayout(nodes: GraphNode[]): RadialLayout {
  const kids = childrenOf(nodes);
  const root = nodes.find((n) => n.kind === "root");
  const positions: Record<string, RadialPos> = {};
  if (!root) return { positions, rings: [0, 0, 0, 0], bounds: { x: 0, y: 0, w: 0, h: 0 } };
  const leaves: GraphNode[] = [];
  const collect = (node: GraphNode) => {
    const children = kids[node.id] ?? [];
    if (children.length === 0) leaves.push(node);
    for (const c of children) collect(c);
  };
  collect(root);
  const outer = Math.max(240, (leaves.length * LEAF_GAP) / (2 * Math.PI));
  const rings: [number, number, number, number] = [0, outer * 0.36, outer * 0.7, outer];
  const angleOf: Record<string, number> = {};
  leaves.forEach((leaf, i) => { angleOf[leaf.id] = (2 * Math.PI * i) / leaves.length - Math.PI / 2; });
  const place = (node: GraphNode): number => {
    const children = kids[node.id] ?? [];
    const angle = children.length === 0 ? angleOf[node.id]
      : (() => { const as = children.map(place); return (as[0] + as[as.length - 1]) / 2; })();
    const depth = RING_OF[node.kind] ?? 3;
    const r = rings[depth];
    positions[node.id] = { x: depth === 0 ? 0 : r * Math.cos(angle), y: depth === 0 ? 0 : r * Math.sin(angle), depth, angle };
    return angle;
  };
  place(root);
  const half = outer + LABEL_MARGIN;
  return { positions, rings, bounds: { x: -half, y: -half, w: 2 * half, h: 2 * half } };
}

function boxAround(points: { x: number; y: number }[], pad: number, minSide: number): Box {
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  let x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad;
  let y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
  if (x1 - x0 < minSide) { const c = (x0 + x1) / 2; x0 = c - minSide / 2; x1 = c + minSide / 2; }
  if (y1 - y0 < minSide) { const c = (y0 + y1) / 2; y0 = c - minSide / 2; y1 = c + minSide / 2; }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

/**
 * Where the overview camera should look: the whole graph before the model starts; the domain of the node it is
 * working on while it navigates; the reported codes and their paths once the run has settled.
 */
export function cameraTarget(L: RadialLayout, nodes: GraphNode[], steps: NavigationStep[], codes: string[],
  settled: boolean): Box {
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const pad = 110;
  const minSide = L.bounds.w * 0.2;
  const ancestors = (id: string): string[] => pathTo(nodes, id);
  if (settled && codes.length > 0) {
    const ids = codes.flatMap((c) => ancestors(`code:${c}`)).filter((id) => id !== "root" && L.positions[id]);
    if (ids.length > 0) return boxAround(ids.map((id) => L.positions[id]), pad, minSide);
  }
  const last = [...steps].reverse().find((s) => s.node && byId[s.node]);
  if (!last) return L.bounds;
  const domain = domainOf(byId, last.node);
  if (!domain) return L.bounds;
  const kids = childrenOf(nodes);
  const ids: string[] = [];
  const walk = (id: string) => { ids.push(id); for (const c of kids[id] ?? []) walk(c.id); };
  walk(domain);
  return boxAround(ids.map((id) => L.positions[id]).filter(Boolean), pad, minSide);
}
