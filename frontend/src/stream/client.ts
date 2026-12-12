/**
 * Purpose: stream initial runs and answer revisions over SSE.
 * Inputs: note text or answer values and an AbortSignal.
 * Outputs: parsed envelopes through a callback. Dependents: useRun and tests.
 *
 * Uses fetch with a ReadableStream instead of EventSource because the run is
 * a POST with a JSON body. The parser is a small state machine over the SSE
 * wire format: messages are separated by a blank line, and only `data:` lines
 * carry an envelope. Comments and unknown fields are ignored. A malformed data
 * line is skipped so one bad chunk never kills the run.
 */
import type { Envelope } from "../contracts/events";
import { toRequest, type ModelChoice } from "./models";

export const API_BASE = "/api/v1";

export class RunTransportError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "RunTransportError";
    this.status = status;
  }
}

export class SseParser {
  private buffer = "";

  /** Feed a chunk; returns every complete envelope it contained. */
  push(chunk: string): Envelope[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const out: Envelope[] = [];
    let boundary = this.buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = this.buffer.slice(0, boundary);
      this.buffer = this.buffer.slice(boundary + 2);
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (data) {
        try {
          out.push(JSON.parse(data) as Envelope);
        } catch {
          // Skip the malformed message; the next one is still readable.
        }
      }
      boundary = this.buffer.indexOf("\n\n");
    }
    return out;
  }
}

export interface PostRunOptions {
  signal: AbortSignal;
  onEnvelope: (envelope: Envelope) => void;
  /** Overrides the API base; used by tests and screenshots. */
  base?: string;
  /** A user-supplied model (bring your own key); omitted to use the server's model. */
  model?: ModelChoice | null;
}

/**
 * Start a run and deliver envelopes as they arrive. Resolves when the stream
 * ends. Resolves (not rejects) on abort. Rejects with RunTransportError when
 * the server cannot be reached or answers with a non-2xx status.
 */
export async function postRun(note: string, { signal, onEnvelope, base = API_BASE, model }: PostRunOptions): Promise<void> {
  const body = model ? { note, model: toRequest(model) } : { note };
  return postStream(`${base}/runs`, body, { signal, onEnvelope });
}

/** A demo case offered by the server: its id, a short title and its synthetic note. */
export interface DemoCaseInfo {
  id: string;
  title: string;
  note: string;
}

/** The demo cases (GET /api/v1/demo); throws with the server's reason when there are none. */
export async function fetchDemoCases(base = API_BASE): Promise<DemoCaseInfo[]> {
  let response: Response;
  try {
    response = await fetch(`${base}/demo`);
  } catch {
    throw new RunTransportError("MedNav could not reach the server. Check that the backend is running and try again.");
  }
  const body = (await response.json()) as { cases?: DemoCaseInfo[]; detail?: unknown };
  if (!response.ok || !Array.isArray(body.cases)) {
    const detail = typeof body.detail === "string" ? body.detail : "";
    throw new RunTransportError(detail || `The demo cases are unavailable (HTTP ${response.status}).`, response.status);
  }
  return body.cases;
}

/** Replay a recorded demo run: the navigation is recorded, the executor's decisions are live. */
export async function postDemoRun(caseId: string, { signal, onEnvelope, base = API_BASE }: PostRunOptions): Promise<void> {
  return postStream(`${base}/demo/run`, { case: caseId }, { signal, onEnvelope });
}

export async function postAnswers(
  runId: string, answers: Record<string, string>, opts: PostRunOptions,
): Promise<void> {
  return postStream(`${opts.base ?? API_BASE}/runs/${encodeURIComponent(runId)}/answers`, { answers }, opts);
}

export interface WhatIfCode {
  code: string;
  descriptor: string;
  units: number;
  modifiers: string[];
  confidence: "high" | "moderate" | "low";
}

export interface WhatIfResult {
  codes: WhatIfCode[];
  rejected: { code: string; descriptor: string; reason: string; kind: "rule" | "sibling" | null }[];
  /** Questions that would remain open. */
  questions: number;
}

/** Preview the codes a set of answers would give. Nothing is committed or audited on the server. */
export async function postWhatIf(runId: string, answers: Record<string, string>, base = API_BASE): Promise<WhatIfResult> {
  let response: Response;
  try {
    response = await fetch(`${base}/runs/${encodeURIComponent(runId)}/whatif`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
  } catch {
    throw new RunTransportError("MedNav could not reach the server. Check that the backend is running and try again.");
  }
  const body = (await response.json()) as WhatIfResult & { detail?: unknown };
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "";
    throw new RunTransportError(detail || `The server answered with status ${response.status}.`, response.status);
  }
  return body;
}

async function postStream(url: string, body: object, { signal, onEnvelope }: PostRunOptions): Promise<void> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (signal.aborted) return;
    throw new RunTransportError("MedNav could not reach the server. Check that the backend is running and try again.");
  }

  if (!response.ok) {
    let detail = "";
    try {
      const body = (await response.json()) as { detail?: string };
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      // No JSON body; the status alone will do.
    }
    throw new RunTransportError(detail || `The server answered with status ${response.status}.`, response.status);
  }
  if (!response.body) {
    throw new RunTransportError("The server sent an empty response.", response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const envelope of parser.push(decoder.decode(value, { stream: true }))) {
        onEnvelope(envelope);
      }
    }
  } catch (error) {
    if (signal.aborted) return;
    throw new RunTransportError("The connection to MedNav dropped before the run finished.");
  } finally {
    reader.releaseLock();
  }
}
