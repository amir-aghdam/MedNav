/**
 * Purpose: own a coding run, its answer revisions and stream cancellation.
 * Inputs: note text and surgeon answers. Outputs: RunState and controls.
 * Dependents: App and ResultsPane.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { fail, initialState, reduce, revise, stop as stopState, type RunState } from "../stream/reducer";
import { postAnswers, postDemoRun, postRun, RunTransportError } from "../stream/client";
import type { ModelChoice } from "../stream/models";

import type { CommittedAnswer } from "../stream/answers";

export type { CommittedAnswer };

export interface RunControls {
  state: RunState;
  answers: Record<string, CommittedAnswer>;
  start: (note: string, model?: ModelChoice | null) => void;
  /** Replay one of the server's recorded demo cases (no model call). */
  startDemo: (caseId: string) => void;
  answer: (id: string, value: string, label: string, question: string) => void;
  /** Commit several answers in one revision (what-if changes applied together). */
  answerMany: (entries: { id: string; value: string; label: string; question: string }[]) => void;
  clearAnswer: (id: string) => void;
  stop: () => void;
  reset: () => void;
}

export function useRun(): RunControls {
  const [state, setState] = useState<RunState>(initialState);
  const [answers, setAnswers] = useState<Record<string, CommittedAnswer>>({});
  const answersRef = useRef<Record<string, CommittedAnswer>>({});
  const runIdRef = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);

  const abort = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
  }, []);

  useEffect(() => abort, [abort]);

  const stream = useCallback((send: (signal: AbortSignal, onEnvelope: (envelope: Parameters<typeof reduce>[1]) => void) => Promise<void>) => {
    abort();
    const current = new AbortController();
    controller.current = current;
    void send(current.signal, (envelope) => {
      if (current.signal.aborted) return;
      setState((s) => reduce(s, envelope));
    }).catch((error: unknown) => {
      if (current.signal.aborted) return;
      const message = error instanceof RunTransportError
        ? error.message
        : "MedNav could not reach the server. Check that the backend is running and try again.";
      setState((s) => fail(s, message));
    }).then(() => {
      if (current.signal.aborted) return;
      setState((s) => s.status === "running" || s.status === "idle"
        ? fail(s, "The connection to MedNav ended before the run finished.") : s);
    });
  }, [abort]);

  const start = useCallback((note: string, model: ModelChoice | null = null) => {
    runIdRef.current = null;
    answersRef.current = {};
    setAnswers({});
    setState(initialState());
    stream((signal, onEnvelope) => postRun(note, {
      signal,
      model,
      onEnvelope: (envelope) => {
        if (envelope.event.type === "run.started") runIdRef.current = envelope.event.run_id;
        onEnvelope(envelope);
      },
    }));
  }, [stream]);

  const startDemo = useCallback((caseId: string) => {
    runIdRef.current = null;
    answersRef.current = {};
    setAnswers({});
    setState(initialState());
    stream((signal, onEnvelope) => postDemoRun(caseId, {
      signal,
      onEnvelope: (envelope) => {
        if (envelope.event.type === "run.started") runIdRef.current = envelope.event.run_id;
        onEnvelope(envelope);
      },
    }));
  }, [stream]);

  const submit = useCallback((next: Record<string, CommittedAnswer>) => {
    const runId = runIdRef.current;
    if (!runId) return;
    answersRef.current = next;
    setAnswers(next);
    setState((s) => revise(s));
    const values = Object.fromEntries(Object.entries(next).map(([id, answer]) => [id, answer.value]));
    stream((signal, onEnvelope) => postAnswers(runId, values, { signal, onEnvelope }));
  }, [stream]);

  const answer = useCallback((id: string, value: string, label: string, question: string) => {
    submit({ ...answersRef.current, [id]: { value, label, question, at: new Date().toISOString() } });
  }, [submit]);

  const answerMany = useCallback((entries: { id: string; value: string; label: string; question: string }[]) => {
    const at = new Date().toISOString();
    const next = { ...answersRef.current };
    for (const e of entries) next[e.id] = { value: e.value, label: e.label, question: e.question, at };
    submit(next);
  }, [submit]);

  const clearAnswer = useCallback((id: string) => {
    const next = { ...answersRef.current };
    delete next[id];
    submit(next);
  }, [submit]);

  const stop = useCallback(() => {
    abort();
    setState((s) => stopState(s));
  }, [abort]);

  const reset = useCallback(() => {
    abort();
    runIdRef.current = null;
    answersRef.current = {};
    setAnswers({});
    setState(initialState());
  }, [abort]);

  return { state, answers, start, startDemo, answer, answerMany, clearAnswer, stop, reset };
}
