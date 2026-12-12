/**
 * Addendum: the surgeon's answers drafted as an addendum to the operative note, to edit and sign.
 *
 * The draft follows the answers until the surgeon edits it; after an edit, new answers offer a refresh rather
 * than overwriting the surgeon's text. Signing records the name and time (both go into the audit packet).
 */
import { useEffect, useState } from "react";
import type { SignedAddendum } from "../stream/audit";
import { useClipboard } from "./useClipboard";
import "./Addendum.css";

interface Props {
  draft: string;
  signed: SignedAddendum | null;
  onSign: (signed: SignedAddendum | null) => void;
}

export function Addendum({ draft, signed, onSign }: Props) {
  const [text, setText] = useState(draft);
  const [edited, setEdited] = useState(false);
  // No default signer: the surgeon types their own name to sign.
  const [name, setName] = useState("");
  const clip = useClipboard();

  useEffect(() => {
    if (!edited) setText(draft);
  }, [draft, edited]);

  if (!draft && !signed) {
    return (
      <div className="addendum is-empty">
        <p>When the surgeon answers MedNav's questions, the answers are drafted here as an addendum to the note.</p>
      </div>
    );
  }

  if (signed) {
    return (
      <div className="addendum">
        <article className="addendum-signed">
          <pre className="addendum-text">{signed.text}</pre>
          <footer className="addendum-sig">
            <span className="addendum-check" aria-hidden="true">✓</span>
            Signed by <strong>{signed.signedBy}</strong> · {new Date(signed.signedAt).toLocaleString()}
          </footer>
        </article>
        <div className="addendum-actions">
          <button type="button" className={`btn btn-secondary${clip.status === "done" ? " is-done" : ""}`}
            onClick={() => clip.copy(`${signed.text}\n\nSigned: ${signed.signedBy}, ${new Date(signed.signedAt).toLocaleString()}`)}>
            {clip.status === "done" ? "Copied" : "Copy to the note"}
          </button>
          <button type="button" className="btn btn-text" onClick={() => onSign(null)}>Revise</button>
        </div>
      </div>
    );
  }

  return (
    <div className="addendum">
      <p className="addendum-intro">Drafted from your answers. Edit it if needed, then sign.</p>
      {edited && text !== draft && (
        <button type="button" className="addendum-refresh" onClick={() => { setEdited(false); setText(draft); }}>
          Answers changed: refresh the draft
        </button>
      )}
      <textarea className="addendum-edit" value={text} rows={Math.max(6, text.split("\n").length + 1)}
        aria-label="Addendum text" onChange={(e) => { setText(e.target.value); setEdited(true); }} />
      <div className="addendum-signrow">
        <label>
          <span>Surgeon's name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} required aria-required="true"
            placeholder="Type your full name to sign" autoComplete="name" />
        </label>
        <button type="button" className="btn btn-primary" disabled={!text.trim() || !name.trim()}
          onClick={() => onSign({ text, signedBy: name.trim(), signedAt: new Date().toISOString() })}>
          Sign addendum
        </button>
      </div>
    </div>
  );
}
