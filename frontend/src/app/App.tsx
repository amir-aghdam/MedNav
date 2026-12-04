/**
 * Application root: the entry prompt, then the case workspace.
 *
 *   entry      the surgeon or coder pastes a note
 *   workspace  the note on the left; on the right one panel with tabs that depend on the role:
 *                coder    Codes · Graph · What-if
 *                surgeon  Questions · Codes · Graph · Addendum
 *
 * Features stay on demand: while the model navigates, the panel shows the live graph; when the codes are
 * decided it moves to what that role needs next (the coder's codes, the surgeon's questions). The audit packet
 * and the theme sit behind the top bar's menu. The run itself is owned by useRun; this component owns the note,
 * the role, the tab, evidence linking, the selected code, the signed addendum and the theme.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AuditDialog } from "../components/AuditDialog";
import { ModelDialog } from "../components/ModelDialog";
import { fetchModels, forgetChoice, isComplete, recallChoice, rememberChoice, type ModelChoice, type ModelsInfo } from "../stream/models";
import { Addendum } from "../components/Addendum";
import { EntryStage } from "../components/EntryStage";
import { Footer } from "../components/Footer";
import { GraphMap } from "../components/GraphMap";
import { NotePane } from "../components/NotePane";
import { Questions } from "../components/Questions";
import { ResultsPane } from "../components/ResultsPane";
import { TopBar, type CaseStatus, type Role } from "../components/TopBar";
import { WhatIf } from "../components/WhatIf";
import { addendumLines, addendumText } from "../stream/addendum";
import { auditPacket, type AuditPacket, type SignedAddendum } from "../stream/audit";
import { highlightsFor } from "../stream/pdfReport";
import { fetchDemoCases, type DemoCaseInfo } from "../stream/client";
import { pathTo } from "../stream/graph";
import { hues } from "../stream/present";
import { useRun } from "./useRun";
import "./App.css";

type Stage = "entry" | "run";
type Tab = "codes" | "graph" | "whatif" | "questions" | "addendum";
/** Palettes in styles/tokens.css; light and dark are the defaults, the others are candidates. */
const THEMES = ["light", "dark", "ocean", "nebula", "graphite", "ivory"] as const;
type Theme = (typeof THEMES)[number];
const LIGHT_THEMES: ReadonlySet<Theme> = new Set(["light", "ivory"]);

const TABS: Record<Role, Tab[]> = {
  coder: ["codes", "graph", "whatif"],
  surgeon: ["questions", "codes", "graph", "addendum"],
};
const TAB_LABEL: Record<Tab, string> = {
  codes: "Codes",
  graph: "Graph",
  whatif: "What-if",
  questions: "Questions",
  addendum: "Addendum",
};
const LEAVE_MS = 160;
const THEME_KEY = "mednav.theme";

function savedTheme(): Theme {
  try {
    const t = window.localStorage.getItem(THEME_KEY);
    return (THEMES as readonly string[]).includes(t ?? "") ? (t as Theme) : "ivory";
  } catch {
    return "ivory"; // storage blocked (private window, preview): the default theme is fine
  }
}

export function App() {
  const [stage, setStage] = useState<Stage>("entry");
  const [leaving, setLeaving] = useState(false);
  const [note, setNote] = useState("");
  const [linkedIds, setLinkedIds] = useState<string[]>([]);
  const [pinnedIds, setPinnedIds] = useState<string[]>([]);
  const [role, setRole] = useState<Role>("surgeon");
  const [tab, setTab] = useState<Tab>("graph");
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [signed, setSigned] = useState<SignedAddendum | null>(null);
  const [audit, setAudit] = useState<AuditPacket | null>(null);
  const [theme, setTheme] = useState<Theme>(savedTheme);
  const run = useRun();
  const { state } = run;
  const [models, setModels] = useState<ModelsInfo | null>(null);
  const [choice, setChoice] = useState<ModelChoice | null>(recallChoice);
  const [modelOpen, setModelOpen] = useState(false);
  const pendingRun = useRef(false);
  // Demo cases: the note is typed in, then a recorded run replays (no model or key). `demoCase` is the id of
  // the demo on screen, so "run again" replays it rather than calling a model.
  const [demoCases, setDemoCases] = useState<DemoCaseInfo[]>([]);
  const [demoCase, setDemoCase] = useState<string | null>(null);
  const [filling, setFilling] = useState(false);
  const [entryError, setEntryError] = useState<string | null>(null);

  useEffect(() => {
    fetchModels().then(setModels).catch((error: unknown) => {
      // An older server without /models: runs use its own model and the Model menu stays hidden.
      console.warn("MedNav: model list unavailable; using the server model.", error);
    });
  }, []);

  useEffect(() => {
    if (!models?.demo) return;
    fetchDemoCases().then(setDemoCases).catch((error: unknown) => {
      setEntryError(error instanceof Error ? error.message : String(error));
    });
  }, [models?.demo]);

  const providers = models?.user_models?.providers ?? [];
  // The model for the next run: the user's choice when complete, else the server's own (null).
  const userModel = choice && isComplete(choice, providers) ? choice : null;
  const needsModel = models !== null && (choice !== null || models.default === null) && userModel === null
    && models.user_models !== null;
  const modelLabel = userModel ? userModel.model : models?.default?.model;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_KEY, theme);
    } catch {
      // storage blocked: the theme still applies for this visit
    }
  }, [theme]);

  const clearCase = useCallback(() => {
    setLinkedIds([]);
    setPinnedIds([]);
    setSelectedCode(null);
    setSigned(null);
    setTab("graph");
  }, []);

  const startRun = useCallback(() => {
    if (!note.trim()) return;
    setDemoCase(null);
    if (needsModel) {
      pendingRun.current = true;
      setModelOpen(true);
      return;
    }
    clearCase();
    setLeaving(true);
    window.setTimeout(() => {
      setLeaving(false);
      setStage("run");
      run.start(note, userModel);
    }, LEAVE_MS);
  }, [note, run, clearCase, needsModel, userModel]);

  const runAgain = useCallback(() => {
    clearCase();
    if (demoCase) run.startDemo(demoCase); else run.start(note, userModel);
  }, [note, run, clearCase, userModel, demoCase]);

  const tryDemo = useCallback(async (caseId: string) => {
    setEntryError(null);
    const text = demoCases.find((c) => c.id === caseId)?.note;
    if (!text) return;
    // Type the note in over about a second and a half, so the case visibly starts from a note.
    setFilling(true);
    const steps = 45;
    for (let i = 1; i <= steps; i += 1) {
      setNote(text.slice(0, Math.ceil((text.length * i) / steps)));
      await new Promise((r) => window.setTimeout(r, 32));
    }
    setFilling(false);
    setDemoCase(caseId);
    clearCase();
    setLeaving(true);
    window.setTimeout(() => {
      setLeaving(false);
      setStage("run");
      run.startDemo(caseId);
    }, LEAVE_MS + 350);
  }, [run, clearCase, demoCases]);

  const saveModel = useCallback((next: ModelChoice | null) => {
    setChoice(next);
    if (next) rememberChoice(next); else forgetChoice();
    setModelOpen(false);
  }, []);

  // A run waiting on the model dialog starts once a usable model is chosen.
  useEffect(() => {
    if (pendingRun.current && !modelOpen) {
      pendingRun.current = false;
      if (!needsModel) startRun();
    }
  }, [modelOpen, needsModel, startRun]);

  const newCase = useCallback(() => {
    run.reset();
    setNote("");
    clearCase();
    setStage("entry");
  }, [run, clearCase]);

  useEffect(() => {
    if (state.status !== "running") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") run.stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state.status, run]);

  const actionable = useMemo(() => state.questions.filter((q) => q.id && q.kind && q.kind !== "info"), [state.questions]);
  const completed = state.status === "completed" && state.summary !== null;
  const navigating = state.status === "running" && !state.summary && state.codes.length === 0 && Object.keys(run.answers).length === 0;

  // Move the panel to what the role needs when the case changes phase.
  const phase = navigating ? "navigating" : completed ? "decided" : "other";
  const lastPhase = useRef(phase);
  useEffect(() => {
    if (phase === lastPhase.current) return;
    lastPhase.current = phase;
    if (phase === "navigating") setTab("graph");
    if (phase === "decided" && tab === "graph") setTab(role === "surgeon" && actionable.length ? "questions" : "codes");
  }, [phase, role, actionable.length, tab]);

  const chooseRole = useCallback((next: Role) => {
    // Switching role is a handoff: open that role's main view.
    setRole(next);
    if (next === "surgeon") setTab(actionable.length || !completed ? "questions" : "addendum");
    else setTab(completed ? "codes" : "graph");
  }, [actionable.length, completed]);

  const togglePin = useCallback((ids: string[]) => {
    setPinnedIds((current) => (ids.every((id) => current.includes(id)) && ids.length ? [] : ids));
  }, []);

  const evidenceList = useMemo(() => Object.values(state.evidence), [state.evidence]);
  const hueOf = useMemo(() => hues(state.codes), [state.codes]);
  const nodes = state.graph?.nodes;
  const pathOf = useCallback((code: string) => {
    if (!nodes) return [];
    // Domain and procedure; the decision table's label mostly repeats the procedure's, so it stays on hover.
    const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
    return pathTo(nodes, `code:${code}`).slice(1, -1).filter((id) => byId[id].kind !== "family").map((id) => byId[id].label);
  }, [nodes]);

  const selectCode = useCallback((code: string | null) => {
    setSelectedCode(code);
    const card = code ? state.codes.find((c) => c.code === code) : undefined;
    setPinnedIds(card ? card.evidence_ids : []);
  }, [state.codes]);

  const showInGraph = useCallback((code: string) => {
    selectCode(code);
    setTab("graph");
  }, [selectCode]);

  const draft = useMemo(() => addendumText(addendumLines(run.answers, state.procedures, state.evidence),
    new Date().toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })),
  [run.answers, state.procedures, state.evidence]);

  // The note's hash comes from the server (run.started), so export works on any origin, including plain HTTP
  // where the browser offers no Web Crypto.
  const openAudit = useCallback(() => {
    if (!state.noteSha256) throw new Error("This run carries no note hash; the audit packet cannot identify the note.");
    setAudit(auditPacket({
      state, answers: run.answers, addendum: signed, noteSha256: state.noteSha256, exportedAt: new Date().toISOString(),
    }));
  }, [state, run.answers, signed]);

  const status: CaseStatus = stage === "entry" ? "empty"
    : state.status === "failed" ? "failed"
    : state.status === "stopped" ? "stopped"
    : !completed ? "running"
    : signed ? "signed"
    : actionable.length ? "waiting" : "review";

  const contextOf = useCallback((id: string) => {
    const proc = state.procedures[id.split(":")[0]];
    if (!proc) return null;
    const quote = proc.evidence_id ? state.evidence[proc.evidence_id]?.quote ?? null : null;
    const words = quote?.split(/\s+/) ?? [];
    return { label: proc.label, quote: quote ? (words.length > 10 ? `${words.slice(0, 10).join(" ")}\u2026` : quote) : null };
  }, [state.procedures, state.evidence]);


  const busy = state.status === "running";
  const answered = Object.keys(run.answers).length;

  const awaiting = (
    <section className="awaiting" aria-label="Questions for the surgeon">
      {actionable.length > 0 ? (
        <>
          <div className="awaiting-head">
            <span className="awaiting-mark" aria-hidden="true">?</span>
            <div>
              <h2>{actionable.length === 1 ? "1 detail is not in the note" : `${actionable.length} details are not in the note`}</h2>
              <p>Sent to the surgeon. The codes update when they answer.</p>
            </div>
            <button type="button" className="btn btn-secondary" onClick={() => chooseRole("surgeon")}>Open surgeon view</button>
          </div>
          <ul className="awaiting-list">{actionable.map((q) => {
            const ctx = contextOf(q.id!);
            return <li key={q.id}>{ctx && <span className="awaiting-proc">{ctx.label}: </span>}{q.text}</li>;
          })}</ul>
        </>
      ) : answered > 0 ? (
        <div className="awaiting-head is-done">
          <span className="awaiting-mark" aria-hidden="true">✓</span>
          <div>
            <h2>The surgeon answered {answered} question{answered === 1 ? "" : "s"}</h2>
            <p>{Object.values(run.answers).map((a) => a.label).join(" · ")}</p>
          </div>
        </div>
      ) : null}
    </section>
  );

  return (
    <div className="app">
      <TopBar status={status}
        waitingCount={completed ? actionable.length : 0} role={role} onRole={chooseRole}
        canExport={completed} onExport={openAudit} onNewCase={newCase} theme={LIGHT_THEMES.has(theme) ? "light" : "dark"} onTheme={(t) => setTheme(t === "light" ? "ivory" : "dark")}
        modelLabel={modelLabel} onModel={models?.user_models ? () => setModelOpen(true) : undefined} />
      <main className="app-main">
        {stage === "entry" ? (
          <EntryStage note={note} onNoteChange={(v) => { setNote(v); setEntryError(null); }} onRun={startRun}
            demoCases={demoCases} onDemo={(id) => void tryDemo(id)} filling={filling} error={entryError}
            leaving={leaving} />
        ) : (
          <div className="ws">
            <NotePane
              note={note}
              evidence={evidenceList}
              codes={state.codes}
              linkedIds={linkedIds}
              pinnedIds={pinnedIds}
              reading={state.phases[0]?.status === "active"}
              withSummary={false}
              onLink={setLinkedIds}
              onPin={togglePin}
            />
            <section className="panel" aria-label="Case">
              <nav className="panel-tabs" role="tablist" aria-label="Case views">
                {TABS[role].map((t) => (
                  <button key={t} type="button" role="tab" aria-selected={tab === t} className="panel-tab" onClick={() => setTab(t)}>
                    {TAB_LABEL[t]}
                    {t === "graph" && navigating && <span className="panel-live" aria-label="live" />}
                    {t === "questions" && completed && actionable.length > 0 && <span className="panel-count">{actionable.length}</span>}
                    {t === "addendum" && signed && <span className="panel-ok" aria-label="signed">✓</span>}
                  </button>
                ))}
              </nav>
              <div className="panel-body" role="tabpanel" key={tab}>
                {tab === "graph" && (state.graph ? (
                  <GraphMap graph={state.graph} steps={state.steps} codes={state.codes} rejected={state.rejected}
                    questions={state.questions} procedures={state.procedures} hueOf={hueOf} running={busy}
                    selectedCode={selectedCode} onSelectCode={selectCode} />
                ) : (
                  <p className="panel-empty">{state.status === "failed" ? state.error?.message : "Loading the guideline graph…"}</p>
                ))}
                {tab === "codes" && (
                  <ResultsPane state={state} onLink={setLinkedIds} onPin={togglePin} pinnedIds={pinnedIds}
                    onStop={run.stop} onRunAgain={runAgain} onNewNote={newCase} answers={run.answers}
                    onAnswer={run.answer} onClearAnswer={run.clearAnswer}
                    questionsSlot={role === "coder" ? awaiting : null} pathOf={pathOf} onShowInGraph={showInGraph} compact />
                )}
                {tab === "questions" && (completed || answered > 0 ? (
                  actionable.length === 0 && answered === 0 ? <p className="panel-empty">The note documents everything the codes need. Nothing to answer.</p> : (
                    <>
                      <Questions questions={state.questions} answers={run.answers} updating={busy}
                        onAnswer={run.answer} onClearAnswer={run.clearAnswer} contextOf={contextOf} />
                      {actionable.length === 0 && answered > 0 && !busy && (
                        <button type="button" className="btn btn-primary panel-next" onClick={() => setTab("addendum")}>Review the addendum</button>
                      )}
                    </>
                  )
                ) : <p className="panel-empty">Questions appear here once MedNav has read the note.</p>)}
                {tab === "whatif" && (completed ? (
                  <WhatIf runId={state.runId} procedures={state.procedures} evidence={state.evidence} codes={state.codes}
                    answers={run.answers} busy={busy} onApply={(entries) => { run.answerMany(entries); setTab("codes"); }} />
                ) : <p className="panel-empty">What-if is available once the codes are decided.</p>)}
                {tab === "addendum" && <Addendum draft={draft} signed={signed} onSign={setSigned} />}
              </div>
            </section>
          </div>
        )}
      </main>
      <Footer />
      {audit && <AuditDialog packet={audit} note={note} highlights={highlightsFor(state)} onClose={() => setAudit(null)} />}
      {modelOpen && models && (
        <ModelDialog info={models} choice={choice} onSave={saveModel}
          onClose={() => { pendingRun.current = false; setModelOpen(false); }} />
      )}
    </div>
  );
}
