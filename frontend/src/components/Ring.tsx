/**
 * Ring: the one spinner in MedNav. 16px, two-pixel stroke. Rotates while active,
 * becomes a check when done, a small dot when pending.
 */
interface Props {
  status: "pending" | "active" | "done";
}

export function Ring({ status }: Props) {
  if (status === "done") {
    return (
      <svg className="ring ring-done" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
        <circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--rule-2)" strokeWidth="1.5" />
        <path d="M5 8.2 7.2 10.4 11.2 6" fill="none" stroke="var(--accent)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  if (status === "pending") {
    return (
      <svg className="ring ring-pending" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
        <circle cx="8" cy="8" r="2.2" fill="var(--rule-2)" />
      </svg>
    );
  }
  return (
    <svg className="ring ring-active" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--rule-2)" strokeWidth="2" />
      <circle
        className="ring-arc"
        cx="8"
        cy="8"
        r="6.5"
        fill="none"
        stroke="var(--accent)"
        strokeWidth="2"
        strokeLinecap="round"
        strokeDasharray="13 28"
      />
    </svg>
  );
}
