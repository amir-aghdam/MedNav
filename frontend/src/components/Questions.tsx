/**
 * Purpose: collect surgeon answers and show information for the coder.
 * Inputs: question events, committed answers and revision state.
 * Outputs: choice, multi-select and number controls, and a not-performed option. Dependents: ResultsPane.
 */
import { useState } from "react";
import type { QuestionRaised } from "../contracts/events";
import type { CommittedAnswer } from "../app/useRun";
import "./Questions.css";

interface Props {
  questions: QuestionRaised[];
  answers: Record<string, CommittedAnswer>;
  updating: boolean;
  onAnswer: (id: string, value: string, label: string, question: string) => void;
  onClearAnswer: (id: string) => void;
  /** The procedure a question is about and the start of its passage in the note, when known. */
  contextOf?: (id: string) => { label: string; quote: string | null } | null;
}

function NumberQuestion({ q, disabled, onAnswer }: {
  q: QuestionRaised;
  disabled: boolean;
  onAnswer: Props["onAnswer"];
}) {
  const [value, setValue] = useState("");
  return (
    <form className="question-number" onSubmit={(event) => {
      event.preventDefault();
      if (q.id && value !== "" && Number.isFinite(Number(value)) &&
          (q.unit ? true : Number.isInteger(Number(value)) && Number(value) >= 0)) {
        onAnswer(q.id, value, `${value}${q.unit ? ` ${q.unit}` : ""}`, q.text);
      }
    }}>
      <input aria-label={q.text} type="number" min={q.unit ? undefined : "0"} step={q.unit ? "any" : "1"}
        value={value} onChange={(event) => setValue(event.target.value)} disabled={disabled} />
      {q.unit && <span>{q.unit}</span>}
      <button type="submit" disabled={disabled || value === ""}>Use</button>
    </form>
  );
}

function MultiQuestion({ q, disabled, onAnswer }: {
  q: QuestionRaised;
  disabled: boolean;
  onAnswer: Props["onAnswer"];
}) {
  const [picked, setPicked] = useState<string[]>([]);
  const options = q.options ?? [];
  const toggle = (value: string) =>
    setPicked((now) => (now.includes(value) ? now.filter((v) => v !== value) : [...now, value]));
  const ordered = options.filter((o) => picked.includes(o.value));
  return (
    <form className="question-multi" onSubmit={(event) => {
      event.preventDefault();
      if (q.id && ordered.length) {
        onAnswer(q.id, ordered.map((o) => o.value).join(","), ordered.map((o) => o.label).join(", "), q.text);
      }
    }}>
      <div className="question-options" role="group" aria-label={q.text}>
        {options.map((option) => (
          <button key={option.value} type="button" role="checkbox" aria-checked={picked.includes(option.value)}
            disabled={disabled} onClick={() => toggle(option.value)}>{option.label}</button>
        ))}
      </div>
      <button type="submit" disabled={disabled || !ordered.length}>Use</button>
    </form>
  );
}

export function Questions({ questions, answers, updating, onAnswer, onClearAnswer, contextOf }: Props) {
  const actionable = questions.filter((q) => q.id && (q.kind === "choice" || q.kind === "multi" || q.kind === "number"));
  const info = questions.filter((q) => !q.id || !q.kind || q.kind === "info");
  const answerEntries = Object.entries(answers);
  if (!questions.length && !answerEntries.length) return null;
  return (
    <section className="questions" aria-label="Needs your answer">
      {actionable.length > 0 && (
        <>
          <h2 className="questions-title"><span className="questions-mark" aria-hidden="true">?</span>
            {actionable.length === 1 ? "1 question needs your answer" : `${actionable.length} questions need your answer`}
          </h2>
          <div className="questions-cards">
            {actionable.map((q) => (
              <div className="question-card" key={q.id}>
                {(() => {
                  const ctx = contextOf?.(q.id!);
                  return ctx ? (
                    <p className="question-context">
                      <span className="question-proc">{ctx.label}</span>
                      {ctx.quote && <span className="question-quote">“{ctx.quote}”</span>}
                    </p>
                  ) : null;
                })()}
                <p className="question-prompt">{q.text}</p>
                {(q.codes?.length ?? 0) > 1 && <p className="question-decides">Decides between {q.codes!.join(" and ")}</p>}
                {q.kind === "choice" && (
                  <div className="question-options" role="radiogroup" aria-label={q.text}>
                    {(q.options ?? []).map((option) => (
                      <button key={option.value} type="button" role="radio"
                        aria-checked={answers[q.id!]?.value === option.value}
                        disabled={updating}
                        onClick={() => onAnswer(q.id!, option.value, option.label, q.text)}>{option.label}</button>
                    ))}
                  </div>
                )}
                {q.kind === "multi" && <MultiQuestion q={q} disabled={updating} onAnswer={onAnswer} />}
                {q.kind === "number" && <NumberQuestion q={q} disabled={updating} onAnswer={onAnswer} />}
                {q.deny_id && (
                  <button type="button" className="question-deny" disabled={updating}
                    onClick={() => onAnswer(q.deny_id!, "no", "Not performed", q.text)}>Not performed</button>
                )}
              </div>
            ))}
          </div>
        </>
      )}
      {updating && <p role="status">Updating codes…</p>}
      {info.length > 0 && (
        <div className="questions-info"><h3>For the coder</h3>
          <ul>{info.map((q, i) => <li key={q.id ?? `${q.text}:${i}`}>{q.text}</li>)}</ul>
        </div>
      )}
      {answerEntries.length > 0 && (
        <div className="questions-answers"><h3>Your answers</h3>
          <ul>{answerEntries.map(([id, answer]) => <li key={id}>
            <span>{answer.question} <strong>{answer.label}</strong></span>
            <button type="button" disabled={updating} onClick={() => onClearAnswer(id)}>Change</button>
          </li>)}</ul>
        </div>
      )}
    </section>
  );
}
