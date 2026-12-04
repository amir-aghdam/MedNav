/**
 * The case report as a PDF, rendered by the server from the audit packet (POST /api/v1/report).
 *
 * The note is sent only when the user ticks "Include the note"; the highlights then mark each code's evidence.
 * Nothing is stored or logged by the server.
 */
import { RunTransportError } from "./client";
import type { AuditPacket } from "./audit";
import type { RunState } from "./reducer";

const API_BASE = "/api/v1";

export interface Highlight {
  start: number;
  end: number;
  code: string;
}

/** Each reported code's grounded evidence spans (code-point offsets into the note). */
export function highlightsFor(state: RunState): Highlight[] {
  const out: Highlight[] = [];
  for (const c of state.codes) {
    for (const id of c.evidence_ids) {
      const e = state.evidence[id];
      if (e && e.grounded && e.start !== null && e.end !== null && e.end > e.start) {
        out.push({ start: e.start, end: e.end, code: c.code });
      }
    }
  }
  return out;
}

export async function fetchReportPdf(packet: AuditPacket, note: string | null, highlights: Highlight[],
  base = API_BASE): Promise<Blob> {
  const body = note === null ? { packet } : { packet, note, highlights };
  let response: Response;
  try {
    response = await fetch(`${base}/report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new RunTransportError("MedNav could not reach the server to build the report. Try again.");
  }
  if (!response.ok) {
    let detail = "";
    try {
      const parsed = (await response.json()) as { detail?: unknown };
      detail = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? "");
    } catch {
      // A non-JSON error body: the status line below still tells the user what happened.
    }
    throw new RunTransportError(detail || `The report could not be built (HTTP ${response.status}).`, response.status);
  }
  return response.blob();
}
