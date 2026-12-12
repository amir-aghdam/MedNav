/**
 * Split a note into segments so evidence spans can be rendered as marks.
 *
 * Offsets in the contract are Unicode code-point offsets (Python string
 * indices), not UTF-16 units, so the note is worked on as an array of code
 * points. Overlapping or nested spans become separate segments that carry
 * every covering evidence id, which lets two codes cite one sentence without
 * duplicating text. Segments concatenate back to the original note exactly.
 */
import type { EvidenceFound } from "../contracts/events";

export interface Segment {
  text: string;
  evidenceIds: string[];
  /** Code-point offset of the segment's first character in the note. */
  start: number;
  /** True when at least one covering span begins at this segment, so the
   *  highlight's leading edge is drawn here and nowhere inside the passage. */
  startsHere: boolean;
}

export function segmentNote(note: string, evidence: EvidenceFound[]): Segment[] {
  const chars = Array.from(note);
  const length = chars.length;

  const spans = evidence
    .filter(
      (e): e is EvidenceFound & { start: number; end: number } =>
        e.grounded && e.start !== null && e.end !== null && e.start >= 0 && e.end <= length && e.start < e.end,
    )
    .map((e) => ({ id: e.evidence_id, start: e.start, end: e.end }));

  if (spans.length === 0) {
    return [{ text: note, evidenceIds: [], start: 0, startsHere: false }];
  }

  const cuts = new Set<number>([0, length]);
  for (const s of spans) {
    cuts.add(s.start);
    cuts.add(s.end);
  }
  const points = [...cuts].sort((a, b) => a - b);

  const segments: Segment[] = [];
  for (let i = 0; i < points.length - 1; i += 1) {
    const start = points[i];
    const end = points[i + 1];
    const covering = spans.filter((s) => s.start <= start && s.end >= end);
    segments.push({
      text: chars.slice(start, end).join(""),
      evidenceIds: covering.map((s) => s.id),
      start,
      startsHere: covering.some((s) => s.start === start),
    });
  }
  return segments;
}
