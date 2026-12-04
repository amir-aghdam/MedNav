/**
 * Entry stage: a title, one text area, one button.
 *
 * The text area has a fixed height and scrolls, so pasting a long note never
 * pushes the run button off screen. Cmd/Ctrl+Enter runs. The button is
 * disabled while the note is empty.
 */
import { useRef } from "react";
import "./EntryStage.css";
import mark from "../assets/mednav-mark.svg";

export const MAX_NOTE_CHARS = 40_000;
const COUNT_FROM = 30_000;

interface Props {
  note: string;
  onNoteChange: (note: string) => void;
  onRun: () => void;
  /** The server's demo cases, shown as chips; empty when it offers none. */
  demoCases?: { id: string; title: string }[];
  /** Fills a demo case's note and replays its recorded run. */
  onDemo?: (caseId: string) => void;
  /** True while the demo note is being typed in. */
  filling?: boolean;
  /** Why the demo case could not start, shown under the editor. */
  error?: string | null;
  leaving: boolean;
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

export function EntryStage({ note, onNoteChange, onRun, demoCases = [], onDemo, filling = false, error = null, leaving }: Props) {
  const textarea = useRef<HTMLTextAreaElement>(null);
  const canRun = note.trim().length > 0 && note.length <= MAX_NOTE_CHARS;

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && canRun) {
      e.preventDefault();
      onRun();
    }
  }

  const tooLong = note.length > MAX_NOTE_CHARS;

  return (
    <section className={`entry${leaving ? " is-leaving" : ""}`} aria-labelledby="entry-title">
      <div className="entry-brand" aria-hidden="true">
        <img src={mark} alt="" width={64} height={64} />
        <span className="entry-wordmark">Med<span>Nav</span></span>
      </div>
      <h1 id="entry-title" className="entry-title">
        Your operative note, <span className="entry-title-end">coded</span>.
      </h1>

      <div className="entry-editor">
        <textarea
          id="note"
          ref={textarea}
          className="entry-textarea"
          value={note}
          onChange={(e) => onNoteChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Operative report, procedure note, or a brief description of what was done"
          spellCheck={false}
          aria-label="Operative note"
          aria-invalid={tooLong || undefined}
        />
      </div>

      <div className="entry-row">
        <span className="entry-hint">
          <kbd>{isMac ? "⌘" : "Ctrl"}</kbd> <kbd>Enter</kbd> to run
          {(note.length > COUNT_FROM || tooLong) && (
            <span className={`entry-count${tooLong ? " is-over" : ""}`}>
              {note.length.toLocaleString()} of {MAX_NOTE_CHARS.toLocaleString()} characters
              {tooLong ? ". Shorten the note to run." : ""}
            </span>
          )}
        </span>
        <span className="entry-actions">
          <button type="button" className="btn btn-primary" onClick={onRun} disabled={!canRun || filling}>
            Code this note
          </button>
        </span>
      </div>
      {onDemo && demoCases.length > 0 && (
        <div className="entry-demos" role="group" aria-label="Demo cases"
          title="Fills in a synthetic note and replays a recorded run; no model or API key needed">
          <span className="entry-demos-label"><span aria-hidden="true">▶</span> Try a demo case</span>
          {demoCases.map((c) => (
            <button key={c.id} type="button" className="entry-chip" onClick={() => onDemo(c.id)} disabled={filling}>
              {c.title}
            </button>
          ))}
        </div>
      )}
      {error && <p className="entry-error" role="alert">{error}</p>}
    </section>
  );
}
