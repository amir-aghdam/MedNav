/**
 * Presentation helpers: pure functions that shape RunState for the results view.
 *
 * - hues / evidenceHues: each reported code gets one hue (an index into the
 *   code palette in tokens.css, --code-0 .. --code-4) and every passage in the
 *   note takes the hues of the codes that cite it.
 * - shortDescriptor: the CPT descriptor without parentheticals and bracketed
 *   examples, for the claim strip. When that is still long, the clause after
 *   the last semicolon is what separates a code from its siblings (CPT writes
 *   the shared stem first), so it stands alone if it is substantial. The card
 *   keeps the full descriptor.
 * - splitRejected: sibling codes fold away; rule removals stay visible.
 * - groupReasoning / preview: the narrative as one panel per phase with a
 *   one-sentence preview.
 */
import { formatCode, PHASE_LABELS, PHASE_ORDER, type CodeProposed, type CodeRejected, type PhaseId } from "../contracts/events";
import type { ReasoningEntry } from "./reducer";

export const HUE_COUNT = 5;

export function codeKey(code: CodeProposed): string {
  return formatCode(code.code, code.modifiers);
}

export function hues(codes: CodeProposed[]): Record<string, number> {
  const out: Record<string, number> = {};
  codes.forEach((c, i) => {
    out[codeKey(c)] = i % HUE_COUNT;
  });
  return out;
}

export function evidenceHues(codes: CodeProposed[]): Record<string, number[]> {
  const out: Record<string, number[]> = {};
  codes.forEach((c, i) => {
    for (const id of c.evidence_ids) {
      const list = (out[id] ??= []);
      if (!list.includes(i % HUE_COUNT)) list.push(i % HUE_COUNT);
    }
  });
  return out;
}

export function shortDescriptor(descriptor: string): string {
  let s = descriptor;
  // Remove innermost groups first so nested brackets collapse cleanly.
  for (let prev = ""; prev !== s; ) {
    prev = s;
    s = s.replace(/\s*[([][^()[\]]*[)\]]/g, "");
  }
  s = s.replace(/\s+,/g, ",").replace(/\s{2,}/g, " ").trim();
  const clause = s.slice(s.lastIndexOf(";") + 1).trim();
  if (s.length > SHORT_MAX && s.includes(";") && clause.length >= CLAUSE_MIN) {
    return clause.charAt(0).toUpperCase() + clause.slice(1);
  }
  return s;
}

const SHORT_MAX = 64;
const CLAUSE_MIN = 24;

export function splitRejected(rejected: CodeRejected[]): { shown: CodeRejected[]; siblings: CodeRejected[] } {
  return {
    shown: rejected.filter((r) => r.kind !== "sibling"),
    siblings: rejected.filter((r) => r.kind === "sibling"),
  };
}

export interface ReasoningGroup {
  phase: PhaseId;
  label: string;
  paragraphs: string[];
}

export function groupReasoning(entries: ReasoningEntry[]): ReasoningGroup[] {
  return PHASE_ORDER.map((phase) => ({
    phase,
    label: PHASE_LABELS[phase],
    paragraphs: entries.filter((e) => e.phase === phase).map((e) => e.text),
  })).filter((g) => g.paragraphs.length > 0);
}

/** The first sentence: ends at ". " unless the period sits in a number or an abbreviation like "p.". */
export function preview(text: string): string {
  const match = /^.*?[^\s.]{2,}[.!?](?=\s|$)/s.exec(text.trim());
  return (match ? match[0] : text).trim();
}
