/**
 * The MedNav event contract, TypeScript side.
 *
 * Mirrors src/mednav/api/events.py field for field. contracts.test.ts compares
 * EVENT_TYPES with the event names in envelope.schema.json, and
 * tests/api/test_contract.py compares that schema with the backend's, so the
 * three cannot drift silently. When the backend adds an event: write
 * Envelope.model_json_schema() to envelope.schema.json, add the interface here,
 * and add its name to EVENT_TYPES.
 *
 * The frontend ignores envelopes whose event type it does not know, so a
 * richer engine can ship new events before the UI renders them.
 */

export type PhaseId = "reading" | "procedures" | "codes" | "bundling" | "summary";
export type Confidence = "high" | "moderate" | "low";

export const PHASE_ORDER: readonly PhaseId[] = ["reading", "procedures", "codes", "bundling", "summary"];

export const PHASE_LABELS: Record<PhaseId, string> = {
  reading: "Reading",
  procedures: "Procedures",
  codes: "Codes",
  bundling: "Bundling",
  summary: "Summary",
};

export const EVENT_TYPES = [
  "run.started",
  "graph.snapshot",
  "navigation.step",
  "procedure.found",
  "phase.started",
  "reasoning.delta",
  "evidence.found",
  "code.proposed",
  "code.rejected",
  "question.raised",
  "run.completed",
  "run.failed",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

export interface CodeLine {
  code: string;
  units: number;
  modifiers: string[];
}

export interface Usage {
  input_tokens: number;
  output_tokens: number;
}

export interface RunStarted {
  type: "run.started";
  run_id: string;
  engine: string;
  model: string | null;
  prompt_version: string | null;
  note_length: number;
  /** SHA-256 of the note, computed by the server; identifies the note in the audit packet without its text. */
  note_sha256: string;
  /** A user-facing statement about how this run is produced; shown above the results. */
  notice: string | null;
}

export interface PhaseStarted {
  type: "phase.started";
  phase: PhaseId;
  label: string;
}

export interface ReasoningDelta {
  type: "reasoning.delta";
  phase: PhaseId;
  text: string;
}

export interface EvidenceFound {
  type: "evidence.found";
  evidence_id: string;
  quote: string;
  /** Unicode code-point offsets into the note, end exclusive; null when ungrounded. */
  start: number | null;
  end: number | null;
  grounded: boolean;
}

export type GraphNodeKind = "root" | "domain" | "concept" | "family" | "code";

/** One node of the guideline graph. Ids: "root", "domain:<id>", "concept:<id>", "family:<id>", "code:<code>". */
export interface GraphNode {
  id: string;
  kind: GraphNodeKind;
  label: string;
  parent: string | null;
  /** A code's descriptor. */
  detail: string | null;
  /** A code's deciding facet values within its family, in plain words. */
  condition: string | null;
}

/** The whole navigable graph, sent once after run.started. */
export interface GraphSnapshot {
  type: "graph.snapshot";
  version: string;
  nodes: GraphNode[];
}

/** One action of the model in the graph, streamed as it happens. */
export interface NavigationStep {
  type: "navigation.step";
  step: number;
  tool: string;
  ok: boolean;
  node: string | null;
  concept: string | null;
  pid: string | null;
  facet: string | null;
  value: string | null;
  thought: string;
}

export type FactOrigin = "quote" | "answer" | "default" | "rule" | "derived";

/** A facet of a procedure; `value` is in answer form, null when unresolved. */
export interface FactView {
  facet: string;
  label: string;
  value: string | null;
  origin: FactOrigin | null;
  evidence_id: string | null;
  kind: "choice" | "multi" | "number";
  options: AnswerOption[];
  unit: string | null;
  /** Clinical sentence per value, from the graph, for the surgeon's addendum. */
  statements: Record<string, string>;
}

/** A recorded (or rule-implied) procedure with its facts after the surgeon's answers. */
export interface ProcedureFound {
  type: "procedure.found";
  pid: string;
  concept: string;
  label: string;
  status: string;
  evidence_id: string | null;
  facts: FactView[];
}

export interface SourceRef {
  id: string;
  label: string;
  text: string;
}

export interface CodeProposed {
  type: "code.proposed";
  code: string;
  descriptor: string;
  units: number;
  modifiers: string[];
  confidence: Confidence;
  rationale: string;
  evidence_ids: string[];
  /** The procedure it was decided for and its path in the graph. */
  pid?: string | null;
  concept?: string | null;
  family?: string | null;
  /** Coding rules applied to it, in plain words, and the guideline sources behind it. */
  rules?: string[];
  sources?: SourceRef[];
}

export interface CodeRejected {
  type: "code.rejected";
  code: string;
  descriptor: string;
  reason: string;
  /** "rule": removed by a coding rule; "sibling": lost to another code of its
   *  family; null or absent when the engine does not say. */
  kind?: "rule" | "sibling" | null;
}

export interface AnswerOption {
  value: string;
  label: string;
}

export interface QuestionRaised {
  type: "question.raised";
  text: string;
  id?: string | null;
  kind?: "choice" | "multi" | "number" | "info";
  options?: AnswerOption[];
  unit?: string | null;
  codes?: string[];
  /** Answer id meaning "this procedure was not performed" (send the value "no"). */
  deny_id?: string | null;
}

export interface RunCompleted {
  type: "run.completed";
  procedure_summary: string;
  codes: CodeLine[];
  duration_ms: number;
  usage: Usage | null;
}

export type ErrorClass = "transport" | "model" | "timeout" | "cancelled" | "internal";

export interface RunFailed {
  type: "run.failed";
  error_class: ErrorClass;
  message: string;
  retryable: boolean;
}

export type MedNavEvent =
  | RunStarted
  | GraphSnapshot
  | NavigationStep
  | ProcedureFound
  | PhaseStarted
  | ReasoningDelta
  | EvidenceFound
  | CodeProposed
  | CodeRejected
  | QuestionRaised
  | RunCompleted
  | RunFailed;

export interface Envelope {
  seq: number;
  at_ms: number;
  event: MedNavEvent;
}

/** Format a code line the way it is copied and shown in chips: 69990-59. */
export function formatCode(code: string, modifiers: string[]): string {
  return modifiers.length ? `${code}-${modifiers.join("-")}` : code;
}
