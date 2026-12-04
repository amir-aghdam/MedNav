/**
 * Purpose: the audit packet for a finished case, as plain data for JSON export and the printable view.
 * It records the case (run, model, prompt and graph versions, note hash; never note text), each reported code
 * with its graph path, evidence, rules and sources, the codes not reported and why, the surgeon's answers with
 * their times, and the signed addendum.
 */
import type { CommittedAnswer } from "./answers";
import { pathTo } from "./graph";
import type { RunState } from "./reducer";

export interface SignedAddendum {
  text: string;
  signedBy: string;
  signedAt: string;
}

export interface AuditInput {
  state: RunState;
  answers: Record<string, CommittedAnswer>;
  addendum: SignedAddendum | null;
  noteSha256: string;
  exportedAt: string;
}

export function auditPacket({ state, answers, addendum, noteSha256, exportedAt }: AuditInput) {
  const nodes = state.graph?.nodes ?? [];
  const labelOf = Object.fromEntries(nodes.map((n) => [n.id, n.label]));
  return {
    tool: "MedNav",
    exported_at: exportedAt,
    case: {
      run_id: state.runId,
      model: state.model,
      prompt_version: state.promptVersion,
      graph_version: state.graph?.version ?? null,
      note_sha256: noteSha256,
      procedures: state.summary?.procedure_summary ?? "",
      navigation_steps: state.steps.length,
    },
    codes: state.codes.map((c) => ({
      code: c.code,
      descriptor: c.descriptor,
      units: c.units,
      modifiers: c.modifiers,
      confidence: c.confidence,
      rationale: c.rationale,
      path: pathTo(nodes, `code:${c.code}`).slice(1, -1).map((id) => labelOf[id]),
      evidence: c.evidence_ids.map((id) => state.evidence[id]?.quote).filter((q): q is string => Boolean(q)),
      rules: c.rules ?? [],
      sources: (c.sources ?? []).map((s) => s.label),
    })),
    not_reported: state.rejected.map((r) => ({ code: r.code, descriptor: r.descriptor, reason: r.reason, kind: r.kind ?? null })),
    answers: Object.entries(answers).map(([id, a]) => ({ id, question: a.question, answer: a.label, value: a.value, answered_at: a.at })),
    // Raised but not answered yet: the affected codes are withheld until the surgeon answers.
    open_questions: state.questions.filter((q) => q.kind !== "info" && q.id && !(q.id in answers))
      .map((q) => ({ id: q.id as string, question: q.text })),
    addendum: addendum ? { text: addendum.text, signed_by: addendum.signedBy, signed_at: addendum.signedAt } : null,
  };
}

export type AuditPacket = ReturnType<typeof auditPacket>;
