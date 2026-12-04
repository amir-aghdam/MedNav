"""Demo cases: recorded navigations of synthetic notes, replayed on the public demo graph.

Lets anyone see the workspace without a model or API key. Each case (kb/demo/cases/*.yaml) holds a synthetic note
and the agent actions recorded for it; only those actions are replayed. The executor, questions, answers and
what-if previews are the real ones. Every replayed run says so in its notice.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import yaml

from mednav.agent.client import ModelError, StepResult
from mednav.config import REPO_ROOT
from mednav.kb.compile import compile_graph
from mednav.kb.pack import Pack

DEMO_KB = REPO_ROOT / "kb" / "demo"
CASES_DIR = DEMO_KB / "cases"
NOTICE = ("Demo case: the agent's navigation is recorded and replayed, so no model is called. The codes, questions, answers "
          "and what-if previews are computed live by the executor.")


@dataclass(frozen=True)
class Case:
    """One demo case: a synthetic note and the agent actions recorded for it."""
    id: str
    title: str
    note: str
    actions: tuple[dict, ...]


def load_cases(directory: Path = CASES_DIR) -> dict[str, Case]:
    """Cases from `<n>-<id>.yaml` files, in file-name order."""
    cases = {}
    for path in sorted(directory.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text())
        actions = tuple({"thought": a.pop("thought", ""), "action": a} for a in doc["actions"])
        case_id = path.stem.split("-", 1)[-1]
        cases[case_id] = Case(case_id, doc["title"], doc["note"], actions)
    return cases


class ShowcaseChat:
    """Replays a case's recorded actions for its own note; refuses any other note."""

    model = "replay:showcase"

    def __init__(self, case: Case, delay: float = 0.0) -> None:
        self.case = case
        self.delay = delay      # seconds per step; a pause makes the navigation visible in screenshots and recordings
        self._left = list(case.actions)

    async def step(self, messages: list[dict], schema: dict) -> StepResult:
        if not any(self.case.note.strip()[:200] in str(m.get("content", "")) for m in messages):
            raise ModelError("The demo replays only its own synthetic notes; choose a model to code other notes.",
                             retryable=False)
        if not self._left:
            raise ModelError("The recorded navigation ended before the agent finished.", retryable=False)
        if self.delay:
            await asyncio.sleep(self.delay)
        return StepResult(self._left.pop(0), 0, 0)


@dataclass(frozen=True)
class Demo:
    """The demo cases, the demo graph they were recorded on, and a factory for their replaying clients."""
    cases: dict[str, Case]
    pack: Pack
    step_delay: float

    @classmethod
    def load(cls, build_dir: Path, step_delay: float = 0.6) -> "Demo":
        return cls(cases=load_cases(), pack=compile_graph(DEMO_KB, build_dir), step_delay=step_delay)

    def chat(self, case_id: str) -> ShowcaseChat:
        return ShowcaseChat(self.cases[case_id], self.step_delay)
