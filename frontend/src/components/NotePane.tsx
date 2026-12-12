/**
 * NotePane: the surgeon's note, with evidence highlighted in place.
 *
 * The note is split into segments by the pure segmenter; segments covered by
 * evidence render as <mark> elements. A mark strokes in like a highlighter
 * when it mounts, in a neutral slate; when a code is reported that rests on
 * it, the mark takes that code's hue (a passage two codes share gets a
 * striped underline in both). Once codes exist a legend replaces the passage
 * count, and it links and pins like the cards do. Linking or pinning raises
 * those passages and dims the rest. While the engine is in the reading phase
 * a scanline sweeps down the pane.
 *
 * On desktop the pane is sticky and scrolls on its own so the note stays in
 * view while results grow. Below 900px it is a short preview from the moment
 * the run starts, so the stepper, Stop and the reasoning stay within reach,
 * with a button to expand it.
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import type { CodeProposed, EvidenceFound } from "../contracts/events";
import { codeKey, evidenceHues, HUE_COUNT } from "../stream/present";
import { segmentNote } from "../stream/segments";
import "./NotePane.css";

interface Props {
  note: string;
  evidence: EvidenceFound[];
  codes: CodeProposed[];
  linkedIds: string[];
  pinnedIds: string[];
  reading: boolean;
  withSummary: boolean;
  onLink: (ids: string[]) => void;
  onPin: (ids: string[]) => void;
}

function markStyle(hueList: number[] | undefined): CSSProperties | undefined {
  if (!hueList?.length) return undefined;
  const style: Record<string, string> = { "--mk": `var(--code-${hueList[0]})`, "--mk-delay": `${hueList[0] * 140}ms` };
  if (hueList.length > 1) style["--mk2"] = `var(--code-${hueList[1]})`;
  return style as CSSProperties;
}

export function NotePane({ note, evidence, codes, linkedIds, pinnedIds, reading, withSummary, onLink, onPin }: Props) {
  const segments = useMemo(() => segmentNote(note, evidence), [note, evidence]);
  const hueMap = useMemo(() => evidenceHues(codes), [codes]);
  const uncoded = evidence.filter((e) => e.grounded && !hueMap[e.evidence_id]).map((e) => e.evidence_id);
  const focused = linkedIds.length > 0 || pinnedIds.length > 0;
  const scroller = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const grounded = evidence.filter((e) => e.grounded).length;
  // Below 900px the note is a preview unless expanded (CSS decides the width).
  const collapsed = !expanded;

  // Bring the first linked or pinned sentence into view inside the pane.
  // A collapsed preview never scrolls; it always shows the top of the note.
  useEffect(() => {
    const target = linkedIds[0] ?? pinnedIds[0];
    if (!target || !scroller.current || collapsed) return;
    const el = scroller.current.querySelector<HTMLElement>(`[data-first-of~="${target}"]`);
    if (!el) return;
    const box = scroller.current.getBoundingClientRect();
    const rect = el.getBoundingClientRect();
    if (rect.top < box.top + 24 || rect.bottom > box.bottom - 24) {
      el.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [linkedIds, pinnedIds, collapsed]);

  useEffect(() => {
    if (collapsed && scroller.current) scroller.current.scrollTop = 0;
  }, [collapsed]);

  const seen = new Set<string>();

  return (
    <section
      className={`note${withSummary ? " with-summary" : ""}${collapsed ? " is-collapsed" : ""}${focused ? " has-focus" : ""}`}
      aria-label="Operative note"
    >
      <div className="note-frame">
        {reading && <div className="note-scan" aria-hidden="true" />}
        <div className="note-scroll" ref={scroller}>
          <div className="note-caption">
            <span>Operative note</span>
            {codes.length > 0 ? (
              <ul className="note-legend" aria-label="Highlight colors">
                {codes.map((c, i) => (
                  <li key={codeKey(c)}>
                    <button
                      type="button"
                      className="legend-item"
                      onMouseEnter={() => onLink(c.evidence_ids)}
                      onMouseLeave={() => onLink([])}
                      onClick={() => onPin(c.evidence_ids)}
                    >
                      <span
                        className="legend-swatch"
                        style={{ "--mk": `var(--code-${i % HUE_COUNT})` } as CSSProperties}
                        aria-hidden="true"
                      />
                      {codeKey(c)}
                    </button>
                  </li>
                ))}
                {uncoded.length > 0 && (
                  <li>
                    <button
                      type="button"
                      className="legend-item"
                      onMouseEnter={() => onLink(uncoded)}
                      onMouseLeave={() => onLink([])}
                      onClick={() => onPin(uncoded)}
                    >
                      <span className="legend-swatch" aria-hidden="true" />
                      not coded
                    </button>
                  </li>
                )}
              </ul>
            ) : (
              <span>
                {grounded > 0 ? `${grounded} passage${grounded === 1 ? "" : "s"} cited` : `${note.length.toLocaleString()} characters`}
              </span>
            )}
          </div>
          <div className="note-body">
            {segments.map((seg) => {
              if (seg.evidenceIds.length === 0) return <span key={seg.start}>{seg.text}</span>;
              const firstOf = seg.evidenceIds.filter((id) => !seen.has(id));
              seg.evidenceIds.forEach((id) => seen.add(id));
              const linked = seg.evidenceIds.some((id) => linkedIds.includes(id));
              const pinned = seg.evidenceIds.some((id) => pinnedIds.includes(id));
              const segHues = [...new Set(seg.evidenceIds.flatMap((id) => hueMap[id] ?? []))];
              return (
                <mark
                  key={seg.start}
                  style={markStyle(segHues)}
                  className={`ev${seg.startsHere ? " is-start" : ""}${linked ? " is-linked" : ""}${pinned ? " is-pinned" : ""}${segHues.length > 1 ? " is-multi" : ""}${segHues.length === 0 ? " is-neutral" : ""}`}
                  data-ids={seg.evidenceIds.join(" ")}
                  data-first-of={firstOf.join(" ") || undefined}
                >
                  {seg.text}
                </mark>
              );
            })}
          </div>
        </div>
      </div>
      <button type="button" className="note-toggle btn btn-text" onClick={() => setExpanded((v) => !v)}>
        {expanded ? "Hide note" : "Show full note"}
      </button>
    </section>
  );
}
