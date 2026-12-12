"""The demo page's server, running in the browser (Pyodide).

Answers the interface's /api/v1 requests with MedNav's own functions, on the demo graph and the demo cases:
the recorded navigation is replayed and the executor decides the codes, answers, what-if previews and the PDF
report live, exactly as `mednav serve` does. Coding other notes needs a model, so it is not offered here.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from mednav.api.events import Envelope
from mednav.api.run import answer_run, code_note, whatif
from mednav.demo import NOTICE, ShowcaseChat, load_cases
from mednav.kb.pack import Pack
from mednav.report import ReportRequest, render_pdf

STEP_DELAY = 0.6                    # seconds between replayed navigation steps, as on the server

pack = Pack.load(Path("/demo/pack.json"))
cases = load_cases(Path("/demo/cases"))
runs: dict[str, tuple[str, object]] = {}    # run id -> (note, agent outcome), filled by code_note


def models() -> str:
    return json.dumps({"default": None, "user_models": None, "demo": True})


def demo_cases() -> str:
    return json.dumps({"cases": [{"id": c.id, "title": c.title, "note": c.note} for c in cases.values()]})


async def _stream(events, push) -> None:
    started = time.monotonic()
    seq = 0
    async for event in events:
        seq += 1
        env = Envelope(seq=seq, at_ms=int((time.monotonic() - started) * 1000), event=event)
        push(f"data: {env.model_dump_json()}\n\n")


async def demo_run(body: str, push) -> None:
    case = cases.get(json.loads(body).get("case") or "") or next(iter(cases.values()))
    chat = ShowcaseChat(case, STEP_DELAY)
    await _stream(code_note(pack, case.note, chat, uuid.uuid4().hex[:12], store=runs, notice=NOTICE), push)


async def answers(run_id: str, body: str, push) -> None:
    run_note, outcome = runs[run_id]
    await _stream(answer_run(pack, run_note, outcome, run_id, json.loads(body)["answers"]), push)


def preview(run_id: str, body: str) -> str:
    return json.dumps(whatif(pack, runs[run_id][1], json.loads(body)["answers"]))


def report(body: str) -> bytes:
    return render_pdf(ReportRequest.model_validate_json(body))
