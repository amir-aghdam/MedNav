/**
 * Reasoning: the engine's narrative as one panel per phase.
 *
 * While the run is live the phase being written is open and typing, with a
 * caret on its last paragraph. When the run ends every panel folds to its
 * header and a one-sentence preview, so the explanation is there on demand
 * without burying the codes. A panel the user opens or closes stays that way
 * until the next run.
 */
import { useEffect, useState } from "react";
import type { PhaseId } from "../contracts/events";
import { groupReasoning, preview } from "../stream/present";
import type { ReasoningEntry } from "../stream/reducer";
import { Disclosure } from "./Disclosure";
import "./Reasoning.css";

interface Props {
  entries: ReasoningEntry[];
  live: boolean;
}

export function Reasoning({ entries, live }: Props) {
  const [manual, setManual] = useState<Partial<Record<PhaseId, boolean>>>({});
  useEffect(() => setManual({}), [live]);

  if (entries.length === 0 && !live) return null;
  const groups = groupReasoning(entries);
  const writing = live ? entries[entries.length - 1]?.phase : undefined;

  return (
    <section className="reasoning" aria-label="How MedNav decided">
      <h2 className="caption">How MedNav decided</h2>
      {groups.length === 0 ? (
        <p className="reasoning-p is-empty">
          <span className="caret" aria-hidden="true" />
        </p>
      ) : (
        <div className="reasoning-panels">
          {groups.map((g) => {
            const open = manual[g.phase] ?? g.phase === writing;
            const text = g.paragraphs.join(" ");
            return (
              <Disclosure
                key={g.phase}
                className="reasoning-panel"
                open={open}
                onToggle={() => setManual((m) => ({ ...m, [g.phase]: !open }))}
                summary={
                  <>
                    <span className="reasoning-label">{g.label}</span>
                    <span className="reasoning-preview" aria-hidden={open}>
                      {open ? "" : preview(text)}
                    </span>
                  </>
                }
              >
                <div className="reasoning-text">
                  {g.paragraphs.map((p, i) => (
                    <p key={i} className="reasoning-p">
                      {p}
                      {g.phase === writing && i === g.paragraphs.length - 1 && <span className="caret" aria-hidden="true" />}
                    </p>
                  ))}
                </div>
              </Disclosure>
            );
          })}
        </div>
      )}
    </section>
  );
}
