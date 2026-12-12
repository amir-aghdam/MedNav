"""The navigation loop: one structured action per turn until finish or the step budget.

Messages: the system prompt (developer role), the note (user), then alternating action (assistant, the
JSON the model produced) and observation (user). `finish` is refused at most MAX_FINISH_REFUSALS times
while operative-action sentences are uncovered; then it is accepted. When a procedure descent exceeds
its budget the observation says so; when the note's budget is spent the loop stops and the executor
decides what has been recorded.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable, Literal

from mednav.agent.actions import action_schema
from mednav.agent.client import ChatClient
from mednav.agent.coverage import uncovered
from mednav.agent.prompt import system_prompt
from mednav.agent.tools import Observation, Toolbox
from mednav.core.facts import Procedure
from mednav.kb.pack import Pack

MAX_FINISH_REFUSALS = 2
MAX_UNCOVERED_SHOWN = 5


@dataclass(frozen=True)
class Budget:
    per_procedure: int = 15
    per_note: int = 60


@dataclass
class AgentOutcome:
    procs: list[Procedure]
    outside: list[str]
    trace: list[dict]
    input_tokens: int
    output_tokens: int
    stopped_by: Literal["finish", "budget"]
    accepted_spans: list[tuple[int, int]] = field(default_factory=list)


async def navigate(pack: Pack, note: str, chat: ChatClient, budget: Budget = Budget(),
                   on_step: Callable[[dict], None] | None = None) -> AgentOutcome:
    """`on_step`, when given, receives each trace entry as soon as its step is applied (the live view)."""
    toolbox = Toolbox(pack, note)
    schema = action_schema(pack)
    messages = [{"role": "developer", "content": system_prompt(pack)},
                {"role": "user", "content": f"<note>\n{note}\n</note>\nBegin with open_node."}]
    trace: list[dict] = []
    tokens_in = tokens_out = 0
    refusals = 0
    since_start = 0
    stopped_by: Literal["finish", "budget"] = "budget"
    for step in range(1, budget.per_note + 1):
        started = time.monotonic()
        result = await chat.step(messages, schema)
        tokens_in += result.input_tokens
        tokens_out += result.output_tokens
        action = result.payload["action"]
        before = set(toolbox.procs)
        obs = toolbox.apply(action)
        since_start = 0 if action.get("tool") == "start_procedure" and obs.ok else since_start + 1
        if obs.done:
            left = uncovered(note, toolbox.accepted_spans, toolbox.outside)
            if left and refusals < MAX_FINISH_REFUSALS:
                refusals += 1
                shown = "\n".join(f"- {s}" for s in left[:MAX_UNCOVERED_SHOWN])
                obs = Observation("Not finished: these operative sentences are not linked to a procedure or "
                                  f"listed as outside the guideline:\n{shown}\nFor each: link it to the procedure "
                                  "it is a step of, start a procedure only if it is a distinct service that was "
                                  "done, or list it in outside_guideline. Then finish again.", False)
        if since_start > budget.per_procedure:
            obs = Observation(obs.text + "\nThe step budget for this procedure is spent: start the next "
                              "procedure or finish.", obs.ok, obs.done)
        entry = {"step": step, "action": action, "ok": obs.ok, "seconds": round(time.monotonic() - started, 3)}
        new = [pid for pid in toolbox.procs if pid not in before]
        if new:
            entry["pid"] = new[0]
        trace.append(entry)
        if on_step is not None:
            on_step({**entry, "thought": str(result.payload.get("thought") or "")})
        messages += [{"role": "assistant", "content": json.dumps(result.payload)},
                     {"role": "user", "content": obs.text}]
        if obs.done:
            stopped_by = "finish"
            break
    return AgentOutcome(list(toolbox.procs.values()), toolbox.outside, trace, tokens_in, tokens_out,
                        stopped_by, list(toolbox.accepted_spans))
