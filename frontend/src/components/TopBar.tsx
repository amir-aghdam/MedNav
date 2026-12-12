/**
 * TopBar: the product mark, the case and its status, the coder/surgeon switch, and the case menu.
 *
 * The bar carries only the product, the case status, the role switch and the menu; everything secondary sits
 * behind the menu so the bar stays calm: export the audit packet, start a new case,
 * switch the theme. The status pill tells both roles where the case stands.
 */
import { useEffect, useRef, useState } from "react";
import mark from "../assets/mednav-mark.svg";
import "./TopBar.css";

export type Role = "coder" | "surgeon";
export type CaseStatus = "empty" | "running" | "waiting" | "review" | "signed" | "failed" | "stopped";

const STATUS_TEXT: Record<CaseStatus, string> = {
  empty: "",
  running: "Navigating",
  waiting: "Awaiting surgeon",
  review: "Ready for review",
  signed: "Signed",
  failed: "Run failed",
  stopped: "Stopped",
};

interface Props {
  status: CaseStatus;
  waitingCount: number;
  role: Role;
  onRole: (role: Role) => void;
  canExport: boolean;
  onExport: () => void;
  onNewCase: () => void;
  theme: "light" | "dark";
  onTheme: (theme: "light" | "dark") => void;
  /** The model that codes the next note, shown in the menu; with onModel, the menu offers to change it. */
  modelLabel?: string;
  onModel?: () => void;
}

function Mark() {
  return <img className="topbar-mark" src={mark} alt="" width={26} height={26} />;
}

export function TopBar({ status, waitingCount, role, onRole, canExport, onExport, onNewCase, theme, onTheme, modelLabel, onModel }: Props) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!menu.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", close); window.removeEventListener("keydown", esc); };
  }, [open]);

  const statusText = status === "waiting" && waitingCount ? `${STATUS_TEXT.waiting} · ${waitingCount}` : STATUS_TEXT[status];

  return (
    <header className={`topbar${status === "running" ? " is-running" : ""}`}>
      <div className="topbar-left">
        <span className="topbar-brand"><Mark /><span>MedNav</span></span>
        {onModel && (
          <button type="button" className="topbar-model" aria-label={`Model settings: ${modelLabel ?? "none chosen"}`}
            title="Model settings" onClick={onModel}>
            <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
              <path fill="currentColor" d="M19.4 13a7.7 7.7 0 0 0 0-2l2.1-1.6-2-3.5-2.5 1a7.6 7.6 0 0 0-1.7-1l-.4-2.7h-4l-.4 2.7a7.6 7.6 0 0 0-1.7 1l-2.5-1-2 3.5L4.6 11a7.7 7.7 0 0 0 0 2l-2.1 1.6 2 3.5 2.5-1a7.6 7.6 0 0 0 1.7 1l.4 2.7h4l.4-2.7a7.6 7.6 0 0 0 1.7-1l2.5 1 2-3.5L19.4 13ZM12 15.5A3.5 3.5 0 1 1 12 8.5a3.5 3.5 0 0 1 0 7Z" />
            </svg>
            <span>{modelLabel ?? "Choose a model"}</span>
          </button>
        )}
        {status !== "empty" && (
          <>
            <span className="topbar-sep" aria-hidden="true" />
            <span className={`topbar-status is-${status}`} role="status"><span className="dot" aria-hidden="true" />{statusText}</span>
          </>
        )}
      </div>

      <div className="topbar-right">
        <div className="topbar-roles" role="radiogroup" aria-label="View as">
          {(["coder", "surgeon"] as Role[]).map((r) => (
            <button key={r} type="button" role="radio" aria-checked={role === r} onClick={() => onRole(r)}>
              {r === "coder" ? "Coder" : "Surgeon"}
              {r === "surgeon" && waitingCount > 0 && <span className="topbar-badge">{waitingCount}</span>}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-secondary topbar-export" disabled={!canExport} onClick={onExport}>
          Audit packet
        </button>
        <div className="topbar-menu" ref={menu}>
          <button type="button" className="topbar-more" aria-haspopup="menu" aria-expanded={open} aria-label="More"
            onClick={() => setOpen((v) => !v)}>
            <span /><span /><span />
          </button>
          {open && (
            <div className="topbar-pop" role="menu">
              <button type="button" role="menuitem" onClick={() => { setOpen(false); onNewCase(); }}>New case</button>
              <button type="button" role="menuitem" disabled={!canExport} onClick={() => { setOpen(false); onExport(); }}>Export audit packet</button>
              <hr />
              <button type="button" role="menuitem" onClick={() => { setOpen(false); onTheme(theme === "light" ? "dark" : "light"); }}>
                {theme === "light" ? "Dark theme" : "Light theme"}
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
