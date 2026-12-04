/**
 * PhaseStepper: the five phases as a horizontal row with a progress rule.
 * The engine names the phases; this renders whatever labels arrive.
 */
import type { PhaseState } from "../stream/reducer";
import { Ring } from "./Ring";
import "./PhaseStepper.css";

interface Props {
  phases: PhaseState[];
}

export function PhaseStepper({ phases }: Props) {
  const done = phases.filter((p) => p.status === "done").length;
  const active = phases.find((p) => p.status === "active");
  const progress = phases.length ? done / phases.length : 0;

  return (
    <ol className="stepper" aria-label="Progress">
      {phases.map((p) => (
        <li key={p.id} className={`step is-${p.status}`} aria-current={p.status === "active" ? "step" : undefined}>
          <span className="step-icon">
            <Ring status={p.status} />
          </span>
          <span className="step-label">{p.label}</span>
        </li>
      ))}
      <span className="stepper-progress" style={{ width: `${progress * 100}%` }} aria-hidden="true" />
      <span className="sr-only" aria-live="polite">
        {active ? active.label : done === phases.length ? "Finished" : ""}
      </span>
    </ol>
  );
}
