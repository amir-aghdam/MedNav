/**
 * ResultsPane: everything on the right of the note, ordered by what the
 * surgeon needs first.
 *
 *   while running   stepper (with Stop), code cards as they land, reasoning
 *   when complete   claim strip (replaces the stepper), questions that need
 *                   an answer, code cards, codes not reported, reasoning
 *
 * Codes not reported: rule removals (NCCI, add-on, frequency) stay visible
 * with their reason; sibling codes of a resolved family fold into one line.
 *
 * States: running, completed, stopped (partial results kept, "Run again"),
 * failed (message, "Try again" when retryable, "New note").
 */
import { useMemo, useState, type ReactNode } from "react";
import type { RunState } from "../stream/reducer";
import { codeKey, hues, splitRejected } from "../stream/present";
import type { CodeRejected } from "../contracts/events";
import type { CommittedAnswer } from "../app/useRun";
import { ClaimStrip } from "./ClaimStrip";
import { CodeCard } from "./CodeCard";
import { Disclosure } from "./Disclosure";
import { PhaseStepper } from "./PhaseStepper";
import { Reasoning } from "./Reasoning";
import { Questions } from "./Questions";
import "./ResultsPane.css";

interface Props {
  state: RunState;
  pinnedIds: string[];
  onLink: (ids: string[]) => void;
  onPin: (ids: string[]) => void;
  onStop: () => void;
  onRunAgain: () => void;
  onNewNote: () => void;
  answers: Record<string, CommittedAnswer>;
  onAnswer: (id: string, value: string, label: string, question: string) => void;
  onClearAnswer: (id: string) => void;
  /** Replaces the built-in question list (the coder sees questions as awaiting the surgeon). */
  questionsSlot?: ReactNode;
  /** A code's path labels in the guideline graph, and a way to show it there. */
  pathOf?: (code: string) => string[];
  onShowInGraph?: (code: string) => void;
  /** Replace the summary tiles with a one-line header (the cards below already list every code). */
  compact?: boolean;
}

function RejectedRow({ r }: { r: CodeRejected }) {
  return (
    <li className="rejected-row">
      <span className="rejected-code">{r.code}</span>
      <span className="rejected-body">
        <span className="rejected-desc">{r.descriptor}</span>
        <span className="rejected-reason">{r.reason}</span>
      </span>
    </li>
  );
}

export function ResultsPane({ state, pinnedIds, onLink, onPin, onStop, onRunAgain, onNewNote,
  answers, onAnswer, onClearAnswer, questionsSlot, pathOf, onShowInGraph, compact = false }: Props) {
  const [siblingsOpen, setSiblingsOpen] = useState(false);
  const running = state.status === "running" || state.status === "idle";
  const completed = state.status === "completed" && state.summary !== null;
  const hueOf = useMemo(() => hues(state.codes), [state.codes]);
  const { shown, siblings } = useMemo(() => splitRejected(state.rejected), [state.rejected]);
  const isPinned = (ids: string[]) => ids.length > 0 && ids.every((id) => pinnedIds.includes(id));

  return (
    <section className="results" aria-label="Coding result">
      {completed && compact ? (
        <p className="results-line">
          <span className="results-line-mark" aria-hidden="true">✓</span>
          <span className="results-line-state">Coded</span>
          <span className="results-line-meta">{state.codes.length} code{state.codes.length === 1 ? "" : "s"} · {
            state.summary!.duration_ms < 1000 ? "updated without a model call" : `${(state.summary!.duration_ms / 1000).toFixed(1)} s`}</span>
        </p>
      ) : completed ? (
        <ClaimStrip
          codes={state.codes}
          hueOf={hueOf}
          durationMs={state.summary!.duration_ms}
          pinnedIds={pinnedIds}
          onLink={onLink}
          onPin={onPin}
        />
      ) : (
        <div className="results-top">
          <PhaseStepper phases={state.phases} />
          {running && (
            <button type="button" className="btn btn-secondary results-stop" onClick={onStop} title="Escape">
              Stop
            </button>
          )}
        </div>
      )}

      {state.notice && (
        <p className="notice" role="status">
          {state.notice}
        </p>
      )}

      {state.status === "failed" && state.error && (
        <div className="failure" role="alert">
          <h2 className="failure-title">MedNav could not finish this run</h2>
          <p className="failure-message">{state.error.message}</p>
          <div className="failure-actions">
            {state.error.retryable && (
              <button type="button" className="btn btn-primary" onClick={onRunAgain}>
                Try again
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={onNewNote}>
              New note
            </button>
          </div>
        </div>
      )}

      {state.status === "stopped" && (
        <div className="stopped">
          <p className="stopped-text">Stopped before the codes were final.</p>
          <button type="button" className="btn btn-primary" onClick={onRunAgain}>
            Run again
          </button>
        </div>
      )}

      {(completed || (state.status === "running" && Object.keys(answers).length > 0)) && (questionsSlot ??
        <Questions questions={state.questions} answers={answers} updating={state.status === "running"}
          onAnswer={onAnswer} onClearAnswer={onClearAnswer} />)}

      {state.codes.length > 0 && (
        <section className="codes" aria-label="Codes and evidence">
          {completed && !compact && <h2 className="caption">Codes and evidence</h2>}
          {state.codes.map((code, i) => (
            <CodeCard
              key={codeKey(code)}
              code={code}
              hue={hueOf[codeKey(code)] ?? 0}
              evidence={state.evidence}
              pinned={isPinned(code.evidence_ids)}
              onLink={onLink}
              onPin={onPin}
              index={i}
              path={pathOf?.(code.code)}
              onShowInGraph={onShowInGraph ? () => onShowInGraph(code.code) : undefined}
            />
          ))}
        </section>
      )}

      {state.rejected.length > 0 && (
        <section className="rejected" aria-label="Not reported">
          <h2 className="caption">Not reported</h2>
          {shown.length > 0 && (
            <ul className="rejected-list">
              {shown.map((r) => (
                <RejectedRow key={r.code} r={r} />
              ))}
            </ul>
          )}
          {siblings.length > 0 && (
            <Disclosure
              className="siblings"
              open={siblingsOpen}
              onToggle={() => setSiblingsOpen((v) => !v)}
              summary={
                <>
                  <span className="siblings-count">
                    {siblings.length} sibling code{siblings.length === 1 ? "" : "s"} ruled out
                  </span>
                  <span className="siblings-codes">{siblings.map((r) => r.code).join(", ")}</span>
                </>
              }
            >
              <ul className="rejected-list is-siblings">
                {siblings.map((r) => (
                  <RejectedRow key={r.code} r={r} />
                ))}
              </ul>
            </Disclosure>
          )}
        </section>
      )}

      <Reasoning entries={state.reasoning} live={running} />
    </section>
  );
}
