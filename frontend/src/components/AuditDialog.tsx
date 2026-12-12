/**
 * AuditDialog: the case at a glance, and the designed PDF report (rendered by the server).
 *
 * The pop-up stays minimal: codes with their key evidence, the surgeon's answers and signed addendum.
 * Rules and sources, codes not reported, and provenance (run, model, graph and prompt versions, note hash) fold
 * away. The note is never in the packet; the PDF includes it, with each code's evidence highlighted, only when the
 * user ticks the box.
 */
import { useEffect, useRef, useState } from "react";
import type { AuditPacket } from "../stream/audit";
import { fetchReportPdf, type Highlight } from "../stream/pdfReport";
import "./AuditDialog.css";

interface Props {
  packet: AuditPacket;
  /** The note and its evidence spans, sent to the report only if the user opts in. */
  note: string;
  highlights: Highlight[];
  onClose: () => void;
}

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** The case's title: the guideline area most codes belong to, else the summary's first clause (as in the PDF). */
export function caseTitle(packet: AuditPacket): string {
  const areas = packet.codes.map((c) => c.path[0]).filter((a): a is string => Boolean(a));
  if (!areas.length) return shortTitle(packet.case.procedures);
  const count = (a: string) => areas.filter((x) => x === a).length;
  return areas.reduce((best, a) => (count(a) > count(best) ? a : best));
}

/** The procedure's name without its qualifiers (mirrors the PDF title). */
export function shortTitle(summary: string, limit = 48): string {
  const text = summary.split(/\s+/).join(" ").trim() || "Coding case";
  let first = text.split(";")[0].split(":")[0].trim();
  const heads = [",", " of the ", " with ", " via ", " and "].map((s) => first.split(s)[0].trim())
    .filter((h) => h.length >= 12 && h.length < first.length);
  if (heads.length) first = heads.reduce((a, b) => (b.length < a.length ? b : a));
  if (first.length <= limit) return first;
  return `${first.slice(0, limit - 1).replace(/\s+\S*$/, "").replace(/,$/, "")}…`;
}

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function AuditDialog({ packet, note, highlights, onClose }: Props) {
  const [includeNote, setIncludeNote] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = packet.case.run_id ?? "case";
  const c = packet.case;
  const title = caseTitle(packet);

  async function downloadPdf() {
    setBusy(true);
    setError(null);
    try {
      save(await fetchReportPdf(packet, includeNote ? note : null, includeNote ? highlights : []),
        `mednav-report-${id}.pdf`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="audit-backdrop" onClick={onClose}>
      <div className="audit" role="dialog" aria-modal="true" aria-label="Audit packet" tabIndex={-1} ref={ref}
        onClick={(e) => e.stopPropagation()}>
        <header className="audit-head">
          <div className="audit-titles">
            <p className="audit-kicker">Audit packet</p>
            <h2>{title}</h2>
            {c.procedures && c.procedures !== title && <p className="audit-sub" title={c.procedures}>{c.procedures}</p>}
          </div>
          <button type="button" className="audit-close" aria-label="Close" onClick={onClose}>×</button>
        </header>

        <div className="audit-chips">
          <span className="audit-chip"><b>{packet.codes.length}</b> codes</span>
          <span className="audit-chip"><b>{packet.answers.length}</b> surgeon answers</span>
          {packet.open_questions.length > 0 && (
            <span className="audit-chip is-warn">{packet.open_questions.length} awaiting the surgeon</span>
          )}
          {packet.addendum
            ? <span className="audit-chip is-ok">Signed by {packet.addendum.signed_by}</span>
            : <span className="audit-chip is-warn">Addendum not signed</span>}
        </div>

        <div className="audit-body">
          <section>
            <h3>Codes</h3>
            <ul className="audit-codes">
              {packet.codes.map((code) => (
                <li key={code.code} className="audit-codecard">
                  <div className="audit-coderow">
                    <span className="mono audit-code">{code.code}</span>
                    <span className="audit-desc">{code.descriptor}</span>
                    <span className={`audit-conf is-${code.confidence}`}>{code.confidence}</span>
                  </div>
                  {code.evidence[0] && <q className="audit-quote">{code.evidence[0]}</q>}
                  {(code.rules.length > 0 || code.sources.length > 0 || code.path.length > 0 || code.evidence.length > 1) && (
                    <details className="audit-more">
                      <summary>Why this code</summary>
                      {code.rationale && <p>{code.rationale}</p>}
                      {code.path.length > 0 && <p className="audit-path">{code.path.join(" › ")}</p>}
                      {code.evidence.slice(1).map((q) => <q key={q} className="audit-quote">{q}</q>)}
                      {code.rules.map((r) => <p key={r} className="audit-rule">{r}</p>)}
                      {code.sources.length > 0 && <p className="audit-src">Sources: {code.sources.join("; ")}</p>}
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section>
            <h3>Surgeon answers</h3>
            {packet.open_questions.length > 0 && (
              <div className="audit-open">
                <p><strong>Awaiting the surgeon.</strong> The affected codes are withheld until these are answered.</p>
                <ul>{packet.open_questions.map((q) => <li key={q.id}>{q.question}</li>)}</ul>
              </div>
            )}
            {packet.answers.length ? (
              <ol className="audit-answers">
                {packet.answers.map((a) => (
                  <li key={a.id}>
                    <span className="audit-q">{a.question}</span>
                    <span className="audit-a">{a.answer}</span>
                    <span className="audit-time">{when(a.answered_at)}</span>
                  </li>
                ))}
              </ol>
            ) : packet.open_questions.length === 0 && <p className="audit-none">No questions were needed.</p>}
          </section>

          <section>
            <h3>Addendum</h3>
            {packet.addendum ? (
              <div className="audit-addendum">
                <p>{packet.addendum.text}</p>
                <p className="audit-sig"><strong>{packet.addendum.signed_by}</strong> · {when(packet.addendum.signed_at)}</p>
              </div>
            ) : <p className="audit-none">Not signed yet.</p>}
          </section>

          {packet.not_reported.length > 0 && (
            <details className="audit-fold">
              <summary>Considered, not reported <span>{packet.not_reported.length}</span></summary>
              <ul className="audit-list">
                {packet.not_reported.map((r) => <li key={r.code}><span className="mono">{r.code}</span> {r.reason}</li>)}
              </ul>
            </details>
          )}

          <details className="audit-fold">
            <summary>Provenance</summary>
            <dl className="audit-meta">
              <div><dt>Run</dt><dd className="mono">{c.run_id}</dd></div>
              <div><dt>Model</dt><dd className="mono">{c.model ?? "—"}</dd></div>
              <div><dt>Graph version</dt><dd className="mono">{c.graph_version ?? "—"}</dd></div>
              <div><dt>Prompt</dt><dd className="mono">{c.prompt_version ?? "—"}</dd></div>
              <div><dt>Navigation</dt><dd>{c.navigation_steps} steps</dd></div>
              <div><dt>Exported</dt><dd>{when(packet.exported_at)}</dd></div>
              <div className="is-wide"><dt>Note SHA-256</dt><dd className="mono audit-hash">{c.note_sha256}</dd></div>
            </dl>
          </details>
        </div>

        <footer className="audit-foot">
          <label className="audit-optin">
            <input type="checkbox" checked={includeNote} onChange={(e) => setIncludeNote(e.target.checked)} />
            <span>Include the note, with evidence highlighted <em>May contain patient information</em></span>
          </label>
          {error && <p className="audit-error" role="alert">{error}</p>}
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void downloadPdf()}>
            {busy ? "Building PDF…" : "Download PDF report"}
          </button>
        </footer>
      </div>
    </div>
  );
}
