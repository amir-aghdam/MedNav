/**
 * Confidence: three bars and a word. The number of filled bars carries the
 * level in form as well as color, so it reads at a glance and without color.
 */
import type { Confidence as Level } from "../contracts/events";
import "./Confidence.css";

const FILLED: Record<Level, number> = { high: 3, moderate: 2, low: 1 };
const WORD: Record<Level, string> = { high: "High", moderate: "Moderate", low: "Low" };

export function Confidence({ level, long = false }: { level: Level; long?: boolean }) {
  return (
    <span className={`conf is-${level}`}>
      <span className="conf-bars" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <span key={i} className={i < FILLED[level] ? "is-on" : undefined} />
        ))}
      </span>
      <span className="conf-word">
        {WORD[level]}
        {long ? " confidence" : ""}
      </span>
    </span>
  );
}
