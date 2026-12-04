/**
 * Purpose: draft the operative-note addendum from the surgeon's answers. Pure functions.
 *
 * One sentence per answer, in the order given, against the procedure it concerns. When two procedures share a
 * name (two carotid studies), each is identified by the start of its passage in the note. A "not performed"
 * answer says the procedure was not a separate service. The surgeon edits and signs the draft in the interface.
 */
import type { EvidenceFound, ProcedureFound } from "../contracts/events";
import type { CommittedAnswer } from "./answers";

const QUOTE_WORDS = 9;

function passage(quote: string): string {
  const words = quote.trim().split(/\s+/);
  return words.length > QUOTE_WORDS ? `${words.slice(0, QUOTE_WORDS).join(" ")}…` : words.join(" ");
}

function lower(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

export function addendumLines(answers: Record<string, CommittedAnswer>, procedures: Record<string, ProcedureFound>,
  evidence: Record<string, EvidenceFound>): string[] {
  const sameName = (label: string) => Object.values(procedures).filter((p) => p.label === label).length > 1;
  return Object.entries(answers).map(([id, answer]) => {
    const [pid, ...rest] = id.split(":");
    const facet = rest.join(":");
    const proc = procedures[pid];
    const quote = proc?.evidence_id ? evidence[proc.evidence_id]?.quote : undefined;
    const name = proc ? proc.label + (sameName(proc.label) && quote ? ` (“${passage(quote)}”)` : "") : "Procedure";
    if (facet === "performed") return `${name}: not performed as a separate service.`;
    if (facet.startsWith("distinct_service:")) {
      return `${name}: ${facet.split(":")[1]} ${answer.value === "yes" ? "was" : "was not"} a distinct service.`;
    }
    // The graph's clinical sentence for the answered value when it has one, otherwise the fact and the answer.
    const fact = proc?.facts.find((f) => f.facet === facet);
    const statement = fact?.statements?.[answer.value];
    if (statement) return `${name}: ${lower(statement)}`;
    const factLabel = fact?.label ?? facet.replace(/_/g, " ");
    return `${name}: ${lower(factLabel)} — ${lower(answer.label)}.`;
  });
}

export function addendumText(lines: string[], date: string): string {
  if (lines.length === 0) return "";
  return [
    "Addendum to operative note",
    "",
    `Details confirmed by the operating surgeon, ${date}:`,
    ...lines.map((line, i) => `${i + 1}. ${line}`),
  ].join("\n");
}
