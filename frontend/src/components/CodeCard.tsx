/**
 * CodeCard: one reportable code with everything a surgeon needs to trust it.
 *
 * The code's hue runs down the left edge and colors the number, matching its
 * tile in the claim strip and its passages in the note. Line one: code,
 * units, modifiers, confidence. Then the full descriptor, the rationale, and
 * the strongest passage; further passages fold behind "Show N more".
 * Hovering links the card to its passages in the note; clicking pins them.
 * Keyboard: Enter or Space pins.
 */
import { useState, type CSSProperties } from "react";
import type { CodeProposed, EvidenceFound } from "../contracts/events";
import { Confidence } from "./Confidence";
import { Disclosure } from "./Disclosure";
import "./CodeCard.css";

interface Props {
  code: CodeProposed;
  hue: number;
  evidence: Record<string, EvidenceFound>;
  pinned: boolean;
  onLink: (ids: string[]) => void;
  onPin: (ids: string[]) => void;
  index: number;
  /** Labels of the graph nodes from the domain down to the code's decision table. */
  path?: string[];
  /** Show this code's path on the graph map. */
  onShowInGraph?: () => void;
}

function Quote({ q }: { q: EvidenceFound }) {
  return (
    <li className="card-quote">
      <span className="card-quote-text">“{q.quote}”</span>
      {!q.grounded && <span className="card-quote-tag">not found in note</span>}
    </li>
  );
}

export function CodeCard({ code, hue, evidence, pinned, onLink, onPin, index, path = [], onShowInGraph }: Props) {
  const [open, setOpen] = useState(false);
  const rules = code.rules ?? [];
  const sources = code.sources ?? [];
  const ids = code.evidence_ids;
  const quotes = ids.map((id) => evidence[id]).filter((e): e is EvidenceFound => Boolean(e));
  const style = { "--hue": `var(--code-${hue})`, animationDelay: `${Math.min(index, 4) * 60}ms` } as CSSProperties;

  return (
    <article
      className={`card${pinned ? " is-pinned" : ""}`}
      style={style}
      tabIndex={0}
      role="button"
      aria-pressed={pinned}
      aria-label={`${code.code}, ${code.descriptor}. Show evidence in the note.`}
      onMouseEnter={() => onLink(ids)}
      onMouseLeave={() => onLink([])}
      onFocus={() => onLink(ids)}
      onBlur={() => onLink([])}
      onClick={() => onPin(ids)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onPin(ids);
        }
      }}
    >
      <div className="card-head">
        <span className="card-code">{code.code}</span>
        <span className="card-units">×{code.units}</span>
        {code.modifiers.map((m) => (
          <span key={m} className="card-mod" title={`Modifier ${m}`}>
            -{m}
          </span>
        ))}
        <span className="card-conf">
          <Confidence level={code.confidence} long />
        </span>
      </div>
      <p className="card-desc">{code.descriptor}</p>
      {path.length > 0 && (
        <p className="card-path">
          {path.map((step, i) => <span key={`${step}-${i}`}>{step}</span>)}
          {onShowInGraph && (
            <button type="button" className="card-path-link" onClick={(e) => { e.stopPropagation(); onShowInGraph(); }}>
              Show in graph
            </button>
          )}
        </p>
      )}
      <div onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
        <Disclosure className="card-details" open={open} onToggle={() => setOpen((v) => !v)}
          summary={open ? "Hide evidence and rules"
            : `Evidence and rules: ${[[quotes.length, "passage"], [rules.length, "rule"], [sources.length, "source"]]
              .filter(([n]) => Number(n) > 0).map(([n, w]) => `${n} ${w}${n === 1 ? "" : "s"}`).join(", ")}`}>
          <p className="card-why">{code.rationale}</p>
          {quotes.length > 0 && (
            <ul className="card-quotes">
              {quotes.map((q) => <Quote key={q.evidence_id} q={q} />)}
            </ul>
          )}
          {(rules.length > 0 || sources.length > 0) && (
            <ul className="card-rule-list">
              {rules.map((r) => <li key={r} className="card-rule"><span className="card-rule-tag">Rule</span>{r}</li>)}
              {sources.map((src) => <li key={src.id} className="card-rule"><span className="card-rule-tag is-src">Source</span>{src.label}</li>)}
            </ul>
          )}
        </Disclosure>
      </div>
    </article>
  );
}
