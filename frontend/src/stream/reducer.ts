/**
 * Purpose: reduce streamed envelopes into the run view and reset decisions for revisions.
 * Inputs: RunState and Envelope. Outputs: updated RunState.
 * Dependents: useRun, reporting and components.
 *
 * This is the only place that interprets events. Components read RunState;
 * they never look at raw events. Keeping it pure means the whole run can be
 * replayed from a recorded log in tests and in demos.
 *
 * Rules:
 * - An envelope whose seq is not greater than the last one seen is ignored.
 * - Once a run is stopped, failed or completed, further envelopes are ignored,
 *   so a late chunk cannot resurrect a run the user stopped.
 * - reasoning.delta appends to the last reasoning entry when the phase
 *   matches, otherwise starts a new entry.
 * - run.completed marks every phase done.
 * - graph.snapshot and navigation.step survive a revision (answers do not re-navigate); procedures are
 *   re-sent with the answers applied, so a revision clears them.
 */
import {
  PHASE_LABELS,
  PHASE_ORDER,
  type CodeProposed,
  type CodeRejected,
  type Envelope,
  type EvidenceFound,
  type GraphSnapshot,
  type NavigationStep,
  type ProcedureFound,
  type PhaseId,
  type QuestionRaised,
  type RunCompleted,
  type RunFailed,
} from "../contracts/events";

export type RunStatus = "idle" | "running" | "completed" | "stopped" | "failed";
export type PhaseStatus = "pending" | "active" | "done";

export interface PhaseState {
  id: PhaseId;
  label: string;
  status: PhaseStatus;
}

export interface ReasoningEntry {
  phase: PhaseId;
  text: string;
}

export interface RunState {
  status: RunStatus;
  runId: string | null;
  engine: string | null;
  /** The model and prompt version of the run; a revision (no model call) keeps the original ones. */
  model: string | null;
  promptVersion: string | null;
  /** SHA-256 of the note, from the server; identifies the note in the audit packet. */
  noteSha256: string | null;
  notice: string | null;
  phases: PhaseState[];
  reasoning: ReasoningEntry[];
  evidence: Record<string, EvidenceFound>;
  codes: CodeProposed[];
  rejected: CodeRejected[];
  questions: QuestionRaised[];
  summary: RunCompleted | null;
  error: RunFailed | null;
  lastSeq: number;
  /** The guideline graph, the model's steps through it, and the procedures it recorded (by pid). */
  graph: GraphSnapshot | null;
  steps: NavigationStep[];
  procedures: Record<string, ProcedureFound>;
}

export function initialState(): RunState {
  return {
    status: "idle",
    runId: null,
    engine: null,
    model: null,
    promptVersion: null,
    noteSha256: null,
    notice: null,
    phases: PHASE_ORDER.map((id) => ({ id, label: PHASE_LABELS[id], status: "pending" })),
    reasoning: [],
    evidence: {},
    codes: [],
    rejected: [],
    questions: [],
    summary: null,
    error: null,
    lastSeq: 0,
    graph: null,
    steps: [],
    procedures: {},
  };
}

const TERMINAL: ReadonlySet<RunStatus> = new Set(["completed", "stopped", "failed"]);

function withPhaseActive(phases: PhaseState[], active: PhaseId): PhaseState[] {
  const activeIndex = PHASE_ORDER.indexOf(active);
  return phases.map((p, i) => ({
    ...p,
    status: i < activeIndex ? "done" : i === activeIndex ? "active" : "pending",
  }));
}

function withAllDone(phases: PhaseState[]): PhaseState[] {
  return phases.map((p) => ({ ...p, status: "done" }));
}

/** Close out the active phase without completing the run (stop or failure). */
function withActiveClosed(phases: PhaseState[]): PhaseState[] {
  return phases.map((p) => (p.status === "active" ? { ...p, status: "done" } : p));
}

export function reduce(state: RunState, envelope: Envelope): RunState {
  if (envelope.seq <= state.lastSeq) return state;
  if (TERMINAL.has(state.status)) return state;

  const base = { ...state, lastSeq: envelope.seq };
  const event = envelope.event;

  switch (event.type) {
    case "run.started":
      return { ...base, status: "running", runId: event.run_id, engine: event.engine, notice: event.notice ?? null,
        model: event.model ?? state.model, promptVersion: event.prompt_version ?? state.promptVersion,
        noteSha256: event.note_sha256 };

    case "phase.started":
      return {
        ...base,
        phases: withPhaseActive(state.phases, event.phase).map((p) =>
          p.id === event.phase ? { ...p, label: event.label } : p,
        ),
      };

    case "reasoning.delta": {
      const last = state.reasoning[state.reasoning.length - 1];
      if (last && last.phase === event.phase) {
        const reasoning = state.reasoning.slice(0, -1);
        reasoning.push({ phase: last.phase, text: last.text + event.text });
        return { ...base, reasoning };
      }
      return { ...base, reasoning: [...state.reasoning, { phase: event.phase, text: event.text }] };
    }

    case "graph.snapshot":
      return { ...base, graph: event };

    case "navigation.step":
      return { ...base, steps: [...state.steps, event] };

    case "procedure.found":
      return { ...base, procedures: { ...state.procedures, [event.pid]: event } };

    case "evidence.found":
      return { ...base, evidence: { ...state.evidence, [event.evidence_id]: event } };

    case "code.proposed":
      return { ...base, codes: [...state.codes, event] };

    case "code.rejected":
      return { ...base, rejected: [...state.rejected, event] };

    case "question.raised":
      return { ...base, questions: [...state.questions, event] };

    case "run.completed":
      return { ...base, status: "completed", summary: event, phases: withAllDone(state.phases) };

    case "run.failed":
      return { ...base, status: "failed", error: event, phases: withActiveClosed(state.phases) };

    default:
      // Unknown event types from a richer engine are ignored on purpose.
      return base;
  }
}

/** The user pressed Stop. Keeps everything received so far. */
export function stop(state: RunState): RunState {
  if (TERMINAL.has(state.status)) return state;
  return { ...state, status: "stopped", phases: withActiveClosed(state.phases) };
}

/** Start a deterministic revision while retaining extraction and evidence. */
export function revise(state: RunState): RunState {
  return {
    ...state,
    status: "running",
    phases: state.phases.map((p) => ({ ...p, status: p.id === "reading" || p.id === "procedures" ? "done" : "pending" })),
    reasoning: state.reasoning.filter((entry) => entry.phase === "reading" || entry.phase === "procedures"),
    codes: [], rejected: [], questions: [], summary: null, error: null, lastSeq: 0, procedures: {},
  };
}

/** A transport failure that never produced a run.failed event. */
export function fail(state: RunState, message: string): RunState {
  if (TERMINAL.has(state.status)) return state;
  return {
    ...state,
    status: "failed",
    error: { type: "run.failed", error_class: "transport", message, retryable: true },
    phases: withActiveClosed(state.phases),
  };
}
