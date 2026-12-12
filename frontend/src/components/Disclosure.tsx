/**
 * Disclosure: a header button that opens and closes the content below it.
 * Used for long text only: the reasoning panels, sibling codes, extra
 * passages. The body animates its height with a 0fr -> 1fr grid row so
 * nothing jumps; the closed body stays in the DOM but is inert.
 */
import { useId, type ReactNode } from "react";
import "./Disclosure.css";

interface Props {
  open: boolean;
  onToggle: () => void;
  summary: ReactNode;
  children: ReactNode;
  className?: string;
}

export function Disclosure({ open, onToggle, summary, children, className }: Props) {
  const id = useId();
  return (
    <div className={`disclosure${open ? " is-open" : ""}${className ? ` ${className}` : ""}`}>
      <button
        type="button"
        className="disclosure-head"
        aria-expanded={open}
        aria-controls={id}
        onClick={(e) => {
          e.stopPropagation();
          onToggle();
        }}
        onKeyDown={(e) => e.stopPropagation()}
      >
        <svg className="disclosure-chevron" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
          <path d="M4 2.5 7.5 6 4 9.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span className="disclosure-summary">{summary}</span>
      </button>
      <div className="disclosure-body" id={id} inert={!open}>
        <div className="disclosure-inner">{children}</div>
      </div>
    </div>
  );
}
