/**
 * ClaimStrip: the verdict, the moment a run completes.
 *
 * Replaces the phase stepper at the top of the results. One tile per
 * reported code, in the code's hue: the number large, units, a short name
 * (the descriptor without its parentheticals) and confidence. A tile behaves
 * like its code card: hover links its passages in the note, click pins them.
 *
 * The entrance is one orchestrated sequence of about a second: the strip
 * opens its height, tiles settle in order, each hue bar draws across and the
 * number glows once. Nothing loops. Reduced motion collapses it (base.css).
 */
import type { CSSProperties } from "react";
import type { CodeProposed } from "../contracts/events";
import { codeKey, shortDescriptor } from "../stream/present";
import { Confidence } from "./Confidence";
import { Ring } from "./Ring";
import "./ClaimStrip.css";

interface Props {
  codes: CodeProposed[];
  hueOf: Record<string, number>;
  durationMs: number;
  pinnedIds: string[];
  onLink: (ids: string[]) => void;
  onPin: (ids: string[]) => void;
}

function seconds(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function ClaimStrip({ codes, hueOf, durationMs, pinnedIds, onLink, onPin }: Props) {
  const count = codes.length;
  return (
    <section className="claim" aria-label="Verdict">
      <div className="claim-open">
        <div className="claim-inner">
          <p className="claim-head">
            <Ring status="done" />
            <span className="claim-state">{count ? "Coded" : "No code supported yet"}</span>
            <span className="claim-meta">
              {count ? `${count} code${count === 1 ? "" : "s"} · ` : ""}
              {seconds(durationMs)}
            </span>
          </p>
          {count > 0 && (
            <ul className="claim-tiles">
              {codes.map((c, i) => {
                const key = codeKey(c);
                const ids = c.evidence_ids;
                const pinned = ids.length > 0 && ids.every((id) => pinnedIds.includes(id));
                const style = { "--hue": `var(--code-${hueOf[key] ?? 0})`, "--i": i } as CSSProperties;
                return (
                  <li key={key} style={style}>
                    <button
                      type="button"
                      className={`claim-tile${pinned ? " is-pinned" : ""}`}
                      aria-pressed={pinned}
                      aria-label={`${key}, ${c.units} unit${c.units === 1 ? "" : "s"}, ${c.descriptor}. Show evidence in the note.`}
                      onMouseEnter={() => onLink(ids)}
                      onMouseLeave={() => onLink([])}
                      onFocus={() => onLink(ids)}
                      onBlur={() => onLink([])}
                      onClick={() => onPin(ids)}
                    >
                      <span className="claim-bar" aria-hidden="true" />
                      <span className="claim-line">
                        <span className="claim-code">{c.code}</span>
                        {c.modifiers.map((m) => (
                          <span key={m} className="claim-mod">
                            -{m}
                          </span>
                        ))}
                        <span className="claim-units">×{c.units}</span>
                      </span>
                      <span className="claim-name">{shortDescriptor(c.descriptor)}</span>
                      <Confidence level={c.confidence} />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
