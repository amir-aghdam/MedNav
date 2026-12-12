"""FastAPI app: POST /api/v1/runs streams a coding run; POST /api/v1/runs/{id}/answers re-executes it;
POST /api/v1/runs/{id}/whatif previews the codes for a set of answers; GET /api/v1/health reports the graph
and prompt versions; GET /api/v1/models describes the server's model and whether users may bring their own.

Bring your own key: when the server allows it (UserModelPolicy), a run request may name a provider, a model and
an API key. The key is passed to that run's model client and nowhere else: it is not stored with the run, not
written to the audit log, and not echoed in the stream. The client is closed when the run's stream ends.
Answers and what-if previews never call the model, so they need no key. Custom base URLs are refused unless
the policy allows them, so a public server cannot be pointed at addresses inside its own network.

Runs are kept in memory (the last MAX_RUNS) so answers need no model call; an evicted or unknown run
answers HTTP 410. Every run and revision is appended to an audit log (audit_dir/YYYY-MM-DD.jsonl): run id,
time, model, versions, final codes, question and referral counts, duration, and the SHA-256 of the note.
The note text itself is never logged.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator, Callable

from dataclasses import dataclass

from collections import deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, SecretStr

from mednav.agent.client import ChatClient
from mednav.agent.providers import PROVIDERS, ModelConfig, make_chat
from mednav.agent.prompt import PROMPT_VERSION
from mednav.api.events import Envelope
from mednav.api.run import answer_run, code_note, whatif
from mednav.demo import NOTICE as DEMO_NOTICE, Demo
from mednav.report import ReportRequest, render_pdf
from mednav.kb.pack import Pack

MAX_RUNS = 64


class UserModel(BaseModel):
    provider: str
    model: str
    api_key: SecretStr | None = None
    base_url: str | None = None


class DemoRun(BaseModel):
    case: str | None = None     # a case id from GET /api/v1/demo; the first case when omitted


class RunRequest(BaseModel):
    note: str
    model: UserModel | None = None


@dataclass(frozen=True)
class RunLimits:
    """Limits on model runs for a public server; None means unlimited. Answers, what-if previews and the demo
    case never call a model and are not limited."""
    runs_per_hour: int | None = None        # per visitor (client address)
    concurrent: int | None = None           # model runs streaming at once, server-wide
    note_chars: int | None = None           # longest note accepted


class RunLimiter:
    """Admits model runs under RunLimits. `admit` raises HTTP 413/429 or returns a release callable that must be
    called when the run's stream ends."""

    def __init__(self, limits: RunLimits, clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = limits
        self.clock = clock
        self.recent: dict[str, deque[float]] = {}
        self.active = 0

    def admit(self, visitor: str, note_chars: int) -> Callable[[], None]:
        lim = self.limits
        if lim.note_chars is not None and note_chars > lim.note_chars:
            raise HTTPException(status_code=413, detail=f"Notes are limited to {lim.note_chars} characters on this "
                                                        "server.")
        if lim.concurrent is not None and self.active >= lim.concurrent:
            raise HTTPException(status_code=429, detail="The server is busy with other runs; try again in a few "
                                                        "minutes.")
        if lim.runs_per_hour is not None:
            now = self.clock()
            times = self.recent.setdefault(visitor, deque())
            while times and now - times[0] >= 3600:
                times.popleft()
            if len(times) >= lim.runs_per_hour:
                raise HTTPException(status_code=429, detail=f"This server allows {lim.runs_per_hour} runs per hour "
                                                            "per visitor; try the demo case or come back later.")
            times.append(now)
        self.active += 1
        released = False

        def release() -> None:
            nonlocal released
            if not released:
                released = True
                self.active -= 1
        return release


async def _releasing(events: AsyncIterator, release: Callable[[], None]) -> AsyncIterator:
    """Yield the run's events, then free its slot in the run limiter."""
    try:
        async for event in events:
            yield event
    finally:
        release()


@dataclass(frozen=True)
class UserModelPolicy:
    """Which user-supplied models the server accepts."""
    providers: tuple[str, ...] = ("openai", "anthropic", "gemini", "openrouter")
    allow_base_url: bool = False        # custom endpoints (including the "compatible" provider)


class AnswerRequest(BaseModel):
    answers: dict[str, str]


class AuditLog:
    def __init__(self, directory: Path | None) -> None:
        self.directory = directory

    def write(self, entry: dict) -> None:
        if self.directory is None:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        with open(self.directory / f"{now:%Y-%m-%d}.jsonl", "a") as f:
            f.write(json.dumps({"at": now.isoformat(timespec="seconds"), **entry}) + "\n")


async def _closing(events: AsyncIterator, chat: ChatClient) -> AsyncIterator:
    """Yield the run's events, then close its model client (and with it any user key it holds)."""
    try:
        async for event in events:
            yield event
    finally:
        close = getattr(chat, "aclose", None)
        if close is not None:
            await close()


async def _sse(events: AsyncIterator, audit: AuditLog, base: dict) -> AsyncIterator[str]:
    started = time.monotonic()
    seq = 0
    summary = {**base, "questions": 0, "referrals": 0}
    async for event in events:
        seq += 1
        env = Envelope(seq=seq, at_ms=int((time.monotonic() - started) * 1000), event=event)
        kind = event.type
        if kind == "run.started":
            summary["model"] = event.model
        elif kind == "question.raised":
            summary["referrals" if (event.id or "").startswith("referral:") else "questions"] += 1
        elif kind == "run.completed":
            summary.update(status="completed", codes={c.code: c.units for c in event.codes},
                           duration_ms=event.duration_ms)
        elif kind == "run.failed":
            summary.update(status="failed", error_class=event.error_class)
        yield f"data: {env.model_dump_json()}\n\n"
    audit.write(summary)


class RunStore(dict):
    """Last MAX_RUNS runs (note, agent outcome) by run id, oldest evicted first."""

    def __setitem__(self, key, value) -> None:
        super().pop(key, None)
        super().__setitem__(key, value)
        while len(self) > MAX_RUNS:
            super().pop(next(iter(self)))


def create_app(pack: Pack, chat_factory: Callable[[], ChatClient] | None, audit_dir: Path | None = None,
               static_dir: Path | None = None, user_models: UserModelPolicy | None = None,
               make_user_chat: Callable[[ModelConfig], ChatClient] = make_chat,
               default_model: ModelConfig | None = None, demo: Demo | None = None,
               limits: RunLimits = RunLimits(), clock: Callable[[], float] = time.monotonic) -> FastAPI:
    """`chat_factory` gives the server's own model (None: users must bring one); `default_model` describes it
    for GET /models; `user_models` allows user-supplied models; `make_user_chat` builds their clients; `demo`
    enables the replayed demo cases (on their own demo graph); `limits` caps model runs."""
    app = FastAPI(title="MedNav")
    runs = RunStore()
    demo_runs = RunStore()          # demo runs, decided on the demo graph
    audit = AuditLog(audit_dir)
    limiter = RunLimiter(limits, clock)

    def find(run_id: str) -> tuple[Pack, str, object]:
        """The graph, note and agent outcome of a stored run; HTTP 410 when it is gone."""
        if run_id in runs:
            return (pack, *runs[run_id])
        if demo is not None and run_id in demo_runs:
            return (demo.pack, *demo_runs[run_id])
        raise HTTPException(status_code=410, detail="Run is no longer available; code the note again.")

    def base(run_id: str, note: str, kind: str) -> dict:
        return {"run_id": run_id, "kind": kind, "pack_version": pack.version, "prompt_version": PROMPT_VERSION,
                "note_sha256": hashlib.sha256(note.encode()).hexdigest()}

    def user_chat(m: UserModel) -> ChatClient:
        if user_models is None:
            raise HTTPException(status_code=403, detail="This server does not accept user-supplied models.")
        if m.provider not in user_models.providers and not (m.provider == "compatible" and user_models.allow_base_url):
            raise HTTPException(status_code=403, detail=f"Provider {m.provider!r} is not enabled on this server.")
        if m.base_url and not user_models.allow_base_url:
            raise HTTPException(status_code=403, detail="This server does not accept custom model endpoints.")
        cfg = ModelConfig(provider=m.provider, model=m.model, base_url=m.base_url,
                          api_key=m.api_key.get_secret_value() if m.api_key else None)
        try:
            return make_user_chat(cfg)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/health")
    async def health() -> dict:
        return {"status": "ok", "pack_version": pack.version, "prompt_version": PROMPT_VERSION,
                "codes": len(pack.codes), "families": len(pack.families)}

    @app.get("/api/v1/models")
    async def models() -> dict:
        default = None
        if chat_factory is not None:
            default = ({"provider": default_model.provider, "model": default_model.model} if default_model
                       else {"provider": "server", "model": getattr(chat_factory, "model", "server default")})
        policy = None
        if user_models is not None:
            names = [n for n in user_models.providers if n in PROVIDERS]
            if user_models.allow_base_url and "compatible" not in names:
                names.append("compatible")
            policy = {"providers": [{"name": n, "label": PROVIDERS[n].label, "needs_key": PROVIDERS[n].needs_key,
                                     "needs_base_url": PROVIDERS[n].base_url is None and n != "anthropic"}
                                    for n in names],
                      "custom_base_url": user_models.allow_base_url}
        return {"default": default, "user_models": policy, "demo": demo is not None}

    @app.get("/api/v1/demo")
    async def demo_cases() -> dict:
        if demo is None:
            raise HTTPException(status_code=404, detail="This server has no demo case.")
        return {"cases": [{"id": c.id, "title": c.title, "note": c.note} for c in demo.cases.values()]}

    @app.post("/api/v1/demo/run")
    async def demo_run(req: DemoRun | None = None) -> StreamingResponse:
        if demo is None:
            raise HTTPException(status_code=404, detail="This server has no demo case.")
        case_id = (req.case if req else None) or next(iter(demo.cases))
        if case_id not in demo.cases:
            raise HTTPException(status_code=404, detail=f"No demo case {case_id!r}.")
        note = demo.cases[case_id].note
        run_id = uuid.uuid4().hex[:12]
        stream = code_note(demo.pack, note, demo.chat(case_id), run_id, store=demo_runs, notice=DEMO_NOTICE)
        return StreamingResponse(_sse(stream, audit, {**base(run_id, note, "demo"), "provider": "demo"}),
                                 media_type="text/event-stream")

    @app.post("/api/v1/report")
    async def report(req: ReportRequest) -> Response:
        """The case report as a PDF, rendered from the audit packet (and the note only if the request includes
        it). Nothing is stored or logged."""
        name = f"mednav-report-{req.packet.case.run_id or 'case'}.pdf"
        return Response(render_pdf(req), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/v1/runs")
    async def start(req: RunRequest, request: Request) -> StreamingResponse:
        if req.model is None and chat_factory is None:
            raise HTTPException(status_code=400, detail="This server has no model of its own; choose a model and "
                                                        "enter an API key.")
        release = limiter.admit(request.client.host if request.client else "unknown", len(req.note))
        try:
            if req.model is not None:
                chat = user_chat(req.model)
                provider = req.model.provider
            else:
                chat = chat_factory()
                provider = default_model.provider if default_model else "server"
        except BaseException:
            release()       # the run never started; free its slot before the error reaches the client
            raise
        run_id = uuid.uuid4().hex[:12]
        stream = _releasing(_closing(code_note(pack, req.note, chat, run_id, store=runs), chat), release)
        return StreamingResponse(_sse(stream, audit, {**base(run_id, req.note, "run"), "provider": provider}),
                                 media_type="text/event-stream")

    @app.post("/api/v1/runs/{run_id}/answers")
    async def answer(run_id: str, req: AnswerRequest) -> StreamingResponse:
        run_pack, note, outcome = find(run_id)
        return StreamingResponse(_sse(answer_run(run_pack, note, outcome, run_id, req.answers), audit,
                                      {**base(run_id, note, "answers"), "answered": len(req.answers)}),
                                 media_type="text/event-stream")

    @app.post("/api/v1/runs/{run_id}/whatif")
    async def preview(run_id: str, req: AnswerRequest) -> dict:
        """Codes a set of answers would give. Nothing is stored or audited; committing goes through /answers."""
        run_pack, _, outcome = find(run_id)
        try:
            return whatif(run_pack, outcome, req.answers)
        except (KeyError, ValueError) as exc:     # an answer naming an unknown procedure or an invalid value
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    if static_dir is not None:      # the built interface (frontend/dist), mounted last so /api routes win
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    return app
