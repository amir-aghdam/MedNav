/**
 * WhatIf: change any fact of any recorded procedure and see at once how the codes would change.
 *
 * Each procedure lists the facts its decision tables use, with where each value came from (quoted from the
 * note, answered by the surgeon, a rule, or not documented). Picking another value asks the executor for a
 * preview (no model call, nothing committed or audited) and shows the codes that would be added or removed,
 * with the time the executor took. "Apply as answers" commits the changes as surgeon answers.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { CodeProposed, EvidenceFound, FactView, ProcedureFound } from "../contracts/events";
import type { CommittedAnswer } from "../stream/answers";
import { postWhatIf, type WhatIfResult } from "../stream/client";
import "./WhatIf.css";

interface Override {
  value: string;
  label: string;
  question: string;
}

interface Props {
  runId: string | null;
  procedures: Record<string, ProcedureFound>;
  evidence: Record<string, EvidenceFound>;
  codes: CodeProposed[];
  answers: Record<string, CommittedAnswer>;
  busy: boolean;
  onApply: (entries: { id: string; value: string; label: string; question: string }[]) => void;
}

const ORIGIN: Record<string, string> = {
  quote: "From the note",
  answer: "Surgeon's answer",
  rule: "Set by a rule",
  default: "Not documented",
  derived: "Derived",
};

function FactRow({ pid, fact, current, onPick }: {
  pid: string;
  fact: FactView;
  current: string | null;
  onPick: (id: string, value: string, label: string) => void;
}) {
  const id = `${pid}:${fact.facet}`;
  const [number, setNumber] = useState(current ?? "");
  const origin = fact.origin ? ORIGIN[fact.origin] : "Not resolved";
  return (
    <div className={`wi-fact${fact.value === null ? " is-open" : ""}`}>
      <div className="wi-fact-head">
        <span className="wi-fact-label">{fact.label}</span>
        <span className={`wi-origin is-${fact.origin ?? "open"}`}>{origin}</span>
      </div>
      {fact.kind === "number" ? (
        <form className="wi-number" onSubmit={(e) => { e.preventDefault(); if (number !== "") onPick(id, number, `${number}${fact.unit ? ` ${fact.unit}` : ""}`); }}>
          <input type="number" min="0" step="any" value={number} aria-label={fact.label} onChange={(e) => setNumber(e.target.value)} />
          {fact.unit && <span>{fact.unit}</span>}
          <button type="submit" className="btn btn-secondary">Try</button>
        </form>
      ) : (
        <div className="wi-options" role="radiogroup" aria-label={fact.label}>
          {fact.options.map((o) => {
            const on = fact.kind === "multi" ? (current ?? "").split(",").includes(o.value) : current === o.value;
            return (
              <button key={o.value} type="button" role="radio" aria-checked={on}
                onClick={() => {
                  if (fact.kind !== "multi") return onPick(id, o.value, o.label);
                  const now = (current ?? "").split(",").filter(Boolean);
                  const next = on ? now.filter((x) => x !== o.value) : [...now, o.value];
                  const ordered = fact.options.filter((x) => next.includes(x.value));
                  if (ordered.length) onPick(id, ordered.map((x) => x.value).join(","), ordered.map((x) => x.label).join(", "));
                }}>{o.label}</button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function WhatIf({ runId, procedures, evidence, codes, answers, busy, onApply }: Props) {
  const [overrides, setOverrides] = useState<Record<string, Override>>({});
  const [result, setResult] = useState<WhatIfResult | null>(null);
  const [elapsed, setElapsed] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = useRef(0);

  const values = useMemo(() => ({
    ...Object.fromEntries(Object.entries(answers).map(([id, a]) => [id, a.value])),
    ...Object.fromEntries(Object.entries(overrides).map(([id, o]) => [id, o.value])),
  }), [answers, overrides]);

  useEffect(() => {
    if (!runId || Object.keys(overrides).length === 0) {
      setResult(null);
      setElapsed(null);
      return;
    }
    const mine = ++request.current;
    const t0 = performance.now();
    postWhatIf(runId, values).then((r) => {
      if (mine !== request.current) return;
      setResult(r);
      setElapsed(performance.now() - t0);
      setError(null);
    }).catch((e: unknown) => {
      if (mine !== request.current) return;
      setError(e instanceof Error ? e.message : "The preview failed.");
    });
  }, [runId, values, overrides]);

  const now = new Set(codes.map((c) => c.code));
  const next = new Set(result?.codes.map((c) => c.code) ?? []);
  const added = result ? result.codes.filter((c) => !now.has(c.code)) : [];
  const removed = result ? codes.filter((c) => !next.has(c.code)) : [];
  // Only rule removals carry a reason worth showing; a sibling that lost to another member speaks for itself.
  const reasonOf = Object.fromEntries((result?.rejected ?? []).filter((r) => r.kind === "rule").map((r) => [r.code, r.reason]));
  const procs = Object.values(procedures);

  const pick = (id: string, value: string, label: string, question: string) =>
    setOverrides((o) => ({ ...o, [id]: { value, label, question } }));

  return (
    <div className="whatif">
      <p className="whatif-intro">Change any fact to preview the codes. Previews run the executor only, take milliseconds, and change nothing until you apply them.</p>

      {Object.keys(overrides).length > 0 && (
        <div className="whatif-diff" role="status">
          <div className="whatif-diff-head">
            <strong>{result ? (added.length || removed.length ? "The codes would change" : "No change to the codes") : error ? "Preview failed" : "Computing…"}</strong>
            {elapsed !== null && <span className="whatif-time mono">{Math.max(1, Math.round(elapsed))} ms · no model call</span>}
          </div>
          {error && <p className="whatif-error">{error}</p>}
          {result && (
            <ul className="whatif-changes">
              {added.map((c) => <li key={`+${c.code}`} className="is-added"><span className="mono">+{c.code}</span> {c.descriptor}</li>)}
              {removed.map((c) => <li key={`-${c.code}`} className="is-removed"><span className="mono">−{c.code}</span> {c.descriptor}
                {reasonOf[c.code] && <span className="whatif-why"> {reasonOf[c.code]}</span>}</li>)}
              {result.questions > 0 && <li className="is-open">{result.questions} question{result.questions === 1 ? "" : "s"} would remain</li>}
            </ul>
          )}
          <div className="whatif-actions">
            <button type="button" className="btn btn-primary" disabled={busy || !result}
              onClick={() => { onApply(Object.entries(overrides).map(([id, o]) => ({ id, ...o }))); setOverrides({}); }}>
              Apply as answers
            </button>
            <button type="button" className="btn btn-text" onClick={() => setOverrides({})}>Reset</button>
          </div>
        </div>
      )}

      <div className="whatif-procs">
        {procs.map((p) => {
          const denied = overrides[`${p.pid}:performed`] !== undefined || p.status === "not_performed";
          const quote = p.evidence_id ? evidence[p.evidence_id]?.quote : undefined;
          return (
            <section key={p.pid} className={`wi-proc${denied ? " is-denied" : ""}`}>
              <header className="wi-proc-head">
                <div>
                  <h3>{p.label}</h3>
                  {quote && <p className="wi-quote">“{quote}”</p>}
                </div>
                {p.status === "performed" && (
                  <button type="button" className={`wi-deny${denied ? " is-on" : ""}`}
                    onClick={() => setOverrides((o) => {
                      const id = `${p.pid}:performed`;
                      if (o[id]) { const { [id]: _, ...rest } = o; return rest; }
                      return { ...o, [id]: { value: "no", label: "Not performed", question: `Was ${p.label.toLowerCase()} performed?` } };
                    })}>{denied ? "Marked not performed" : "Not performed?"}</button>
                )}
              </header>
              {!denied && p.facts.map((f) => (
                <FactRow key={f.facet} pid={p.pid} fact={f}
                  current={overrides[`${p.pid}:${f.facet}`]?.value ?? f.value}
                  onPick={(id, value, label) => pick(id, value, label, `${p.label}: ${f.label}`)} />
              ))}
              {!denied && p.facts.length === 0 && <p className="wi-none">No facts decide this procedure's codes.</p>}
            </section>
          );
        })}
      </div>
    </div>
  );
}
