"""One coding run as a stream of events: navigate, execute, explain.

The same function serves answers: given stored procedures and the surgeon's answers it re-executes
without a model call. Event shapes are those of mednav.api.events.
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any, AsyncIterator

from mednav.agent.client import ChatClient, ModelError
from mednav.agent.loop import AgentOutcome, Budget, navigate
from mednav.agent.prompt import PROMPT_VERSION
from mednav.agent.tools import relevant_facets
from mednav.api.events import (PHASE_LABELS, AnswerOption, CodeLine, CodeProposed, CodeRejected, EvidenceFound, FactView,
                               GraphNode, GraphSnapshot, NavigationStep, PhaseStarted, ProcedureFound, QuestionRaised,
                               ReasoningDelta, RunCompleted, RunFailed, RunStarted, SourceRef, Usage)
from mednav.core.executor import Decision, execute, resolved_procedures
from mednav.core.facts import Fact, Procedure
from mednav.kb.pack import Pack


def _evidence(note: str, procs: list[Procedure]) -> tuple[list[EvidenceFound], dict[tuple[int, int], str]]:
    ids: dict[tuple[int, int], str] = {}
    events: list[EvidenceFound] = []
    spans = [p.span for p in procs] + [f.span for p in procs for f in p.facts.values()]
    for span in spans:
        if span and span not in ids:
            ids[span] = f"e{len(ids) + 1}"
            events.append(EvidenceFound(evidence_id=ids[span], quote=note[span[0]:span[1]], start=span[0],
                                        end=span[1], grounded=True))
    return events, ids


def _words(value) -> str:
    """A facet name or value as plain words (internal_carotid -> internal carotid; lists joined)."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_words(v) for v in value)
    return str(value).replace("_", " ")


def _label(value: str) -> str:
    words = _words(value)
    return words[:1].upper() + words[1:]


_SYMBOL = {"gt": ">", "ge": "\u2265", "lt": "<", "le": "\u2264"}


def condition_words(conds) -> str:
    """A family member's requirements in plain words: a category by its value, a flag by its name ("no ..." when
    false), a number with its comparison; several joined by a middle dot."""
    parts = []
    for c in conds:
        if c.op in ("is", "eq") and isinstance(c.value, bool):
            parts.append(_words(c.facet) if c.value else f"no {_words(c.facet)}")
        elif c.op in ("is", "eq"):
            parts.append(_words(c.value))
        elif c.op == "in":
            parts.append(" or ".join(_words(v) for v in c.value))
        elif c.op == "between":
            parts.append(f"{_words(c.facet)} {c.value[0]}\u2013{c.value[1]}")
        else:
            parts.append(f"{_words(c.facet)} {_SYMBOL.get(c.op, c.op)} {c.value}")
    return " \u00b7 ".join(parts)


def graph_snapshot(pack: Pack) -> GraphSnapshot:
    """The navigable graph as a tree: root, domains, concepts, families (decision tables), codes. Add-on codes
    generated from a family's facts hang under that family."""
    nodes = [GraphNode(id="root", kind="root", label="Guideline graph")]
    seen: set[str] = set()
    for d in pack.domains.values():
        nodes.append(GraphNode(id=f"domain:{d.id}", kind="domain", label=d.label, parent="root"))
    for c in pack.concepts.values():
        nodes.append(GraphNode(id=f"concept:{c.id}", kind="concept", label=c.label, parent=f"domain:{c.domain}"))
    for f in pack.families.values():
        nodes.append(GraphNode(id=f"family:{f.id}", kind="family", label=f.label, parent=f"concept:{f.concept}"))
        for code in list(f.members) + pack.addons_by_family.get(f.id, []):
            if code in seen or code not in pack.codes:
                continue
            seen.add(code)
            reqs = f.members.get(code, {})
            nodes.append(GraphNode(id=f"code:{code}", kind="code", label=code, parent=f"family:{f.id}",
                                   detail=pack.codes[code].descriptor,
                                   condition=condition_words(reqs.values()) if reqs else None))
    return GraphSnapshot(version=pack.version, nodes=nodes)


def _node_id(pack: Pack, name: str | None) -> str | None:
    if not name:
        return None
    if name == "root":
        return "root"
    if name in pack.domains:
        return f"domain:{name}"
    if name in pack.concepts:
        return f"concept:{name}"
    return None


def navigation_step(pack: Pack, entry: dict, concept_of: dict[str, str]) -> NavigationStep:
    """A trace entry as the interface shows it. `concept_of` maps the pids started so far to their concepts."""
    action = entry["action"]
    tool = str(action.get("tool", ""))
    pid = entry.get("pid") or action.get("pid")
    concept = action.get("concept") if tool == "start_procedure" else concept_of.get(pid or "")
    if tool == "start_procedure" and entry.get("pid") and concept:
        concept_of[entry["pid"]] = concept
    if tool == "open_node":      # resolved as the toolbox resolves it: domains before concepts
        node = _node_id(pack, action.get("node"))
    else:
        node = f"concept:{concept}" if concept in pack.concepts else None
    value = action.get("value")
    return NavigationStep(step=entry["step"], tool=tool, ok=bool(entry["ok"]), node=node, concept=concept,
                          pid=pid, facet=action.get("facet"),
                          value=None if value is None else _answer_form(value), thought=entry.get("thought", ""))


def _answer_form(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ",".join(str(v) for v in value)
    return str(value)


def _fact_view(pack: Pack, facet: str, fact: Fact | None, ids: dict) -> FactView:
    spec = pack.facets[facet]
    if spec.type == "bool":
        kind, values = "choice", ["yes", "no"]
    elif spec.type == "enum":
        kind, values = "choice", list(spec.values)
    elif spec.type in ("levels", "interspaces"):
        kind, values = "multi", list(spec.values)
    else:
        kind, values = "number", []
    known = fact is not None and fact.origin != "not_documented"
    return FactView(facet=facet, label=_label(facet), value=_answer_form(fact.value) if known else None,
                    origin=fact.origin if known else None,
                    evidence_id=ids.get(fact.span) if known and fact.span else None, kind=kind,
                    options=[AnswerOption(value=v, label=_label(v)) for v in values], unit=spec.unit,
                    statements=dict(spec.statements))


def procedure_events(pack: Pack, procs: list[Procedure], ids: dict) -> list[ProcedureFound]:
    """Every recorded or implied procedure with each facet its families use, resolved or not."""
    out = []
    for p in procs:
        if p.concept not in pack.concepts:
            continue
        facets = list(dict.fromkeys(relevant_facets(pack, p.concept) + [f for f in p.facts if f in pack.facets]))
        out.append(ProcedureFound(pid=p.pid, concept=p.concept, label=pack.concepts[p.concept].label, status=p.status,
                                  evidence_id=ids.get(p.span) if p.span else None,
                                  facts=[_fact_view(pack, f, p.facts.get(f), ids) for f in facets]))
    return out


_SOURCE_KINDS = {"curated": "Guideline graph", "ncci": "NCCI policy manual", "mue": "MUE table"}


def _source_ref(pack: Pack, sid: str) -> SourceRef:
    src = pack.sources.get(sid)
    if src is None:
        return SourceRef(id=sid, label=sid)
    kind = _SOURCE_KINDS.get(src.kind, src.kind.replace("_", " ").capitalize())
    if src.kind == "curated":       # authored in the graph itself: name the record, not a page of a book
        what = f"{src.section} of {src.code}" if src.section and src.code else src.section or src.code
        return SourceRef(id=sid, label=" · ".join(x for x in (kind, what) if x), text=src.text[:280])
    parts = [kind, src.section, src.code, f"p. {src.page}" if src.page else None]
    return SourceRef(id=sid, label=" · ".join(str(x) for x in parts if x), text=src.text[:280])


def _rule_text(pack: Pack, rule_ref: str, reported: set[str]) -> str:
    rule = next((r for r in pack.rules if r.id == rule_ref), None)
    if rule is None:
        return rule_ref
    if rule.type == "addon_of":
        primaries = sorted(reported & set(rule.primaries)) if not rule.any_primary else []
        return "Add-on code, reported with its primary" + (f" {', '.join(primaries)}" if primaries else "") + "."
    return rule.reason or _words(rule.type).capitalize() + "."


def procedure_summary(pack: Pack, procs: list[Procedure]) -> str:
    """The performed procedures by their guideline names, in note order, each name once."""
    names = [pack.concepts[p.concept].label for p in procs if p.status == "performed" and p.concept in pack.concepts]
    return "; ".join(dict.fromkeys(names))


def decision_events(pack: Pack, procs: list[Procedure], decision: Decision, ids: dict) -> list:
    out: list = [PhaseStarted(phase="codes", label=PHASE_LABELS["codes"])]
    resolved, _ = resolved_procedures(pack, procs)
    by_pid = {p.pid: p for p in resolved}
    reported = {l.code for l in decision.lines}
    for line in decision.lines:
        prov = decision.provenance[line.code]
        family = line.family or pack.family_of.get(line.code)
        concept = pack.families[family].concept if family in pack.families else by_pid[line.pid].concept
        addons = [r for r in pack.rules_of(line.code, "addon_of")]
        rule_refs = list(dict.fromkeys([r.id for r in addons] + list(prov.rules)))
        source_ids = list(dict.fromkeys(list(prov.sources) + list(line.sources) + [r.source for r in addons]))
        facts = "; ".join(f"{_label(f.facet)}: {_words(f.value)}" + (" (surgeon's answer)" if f.origin == "answer" else
                                                       " (not documented, taken as not done)" if f.origin == "default" else "")
                          for f in prov.facts.values())
        evidence = [ids[s] for s in [by_pid[line.pid].span] + [f.span for f in prov.facts.values()] if s in ids]
        out.append(CodeProposed(code=line.code, descriptor=pack.codes[line.code].descriptor, units=line.units,
                                modifiers=line.modifiers, confidence=line.confidence,
                                rationale=f"Decided from: {facts}." if facts else "Decided from the procedure's documentation.",
                                evidence_ids=list(dict.fromkeys(evidence)), pid=line.pid, concept=concept,
                                family=family, rules=[_rule_text(pack, r, reported) for r in rule_refs],
                                sources=[_source_ref(pack, sid) for sid in source_ids]))
    seen = {l.code for l in decision.lines}
    for r in decision.rejections:
        if r.code not in seen and r.code in pack.codes:
            seen.add(r.code)
            out.append(CodeRejected(code=r.code, descriptor=pack.codes[r.code].descriptor, reason=r.reason, kind=r.kind))
    asked: dict[str, QuestionRaised] = {}     # one question per fact, even when several codes wait on it
    for q in decision.questions:
        if q.id in asked:
            asked[q.id].codes = list(dict.fromkeys(asked[q.id].codes + list(q.codes)))
            continue
        spec = pack.facets.get(q.facet)
        if spec is not None and spec.type in ("levels", "interspaces"):
            kind, values = "multi", list(spec.values)
        else:
            kind, values = ("choice" if q.choices else "number"), list(q.choices)
        asked[q.id] = QuestionRaised(text=q.text, id=q.id, kind=kind,
                                     options=[AnswerOption(value=c, label=_label(c)) for c in values],
                                     unit=spec.unit if spec else None, codes=list(q.codes), deny_id=f"{q.pid}:performed")
        out.append(asked[q.id])
    for i, ref in enumerate(decision.referrals):
        out.append(QuestionRaised(text=f"Code manually: {ref.reason} \"{ref.quote[:120]}\"", id=f"referral:{i}", kind="info"))
    return out


async def code_note(pack: Pack, note: str, chat: ChatClient, run_id: str, budget: Budget = Budget(),
                    store: dict[str, Any] | None = None, notice: str | None = None) -> AsyncIterator:
    started = time.monotonic()
    yield RunStarted(run_id=run_id, engine="mednav-agent", model=chat.model,
                     prompt_version=f"{PROMPT_VERSION}+pack:{pack.version}", note_length=len(note),
                     note_sha256=hashlib.sha256(note.encode()).hexdigest(), notice=notice)
    yield graph_snapshot(pack)
    yield PhaseStarted(phase="reading", label=PHASE_LABELS["reading"])
    steps: asyncio.Queue = asyncio.Queue()
    concept_of: dict[str, str] = {}
    task = asyncio.create_task(navigate(pack, note, chat, budget, on_step=steps.put_nowait))
    try:
        while not task.done() or not steps.empty():
            if steps.empty():
                getter = asyncio.ensure_future(steps.get())
                await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
                if not getter.done():
                    getter.cancel()
                    continue
                entry = getter.result()
            else:
                entry = steps.get_nowait()
            yield navigation_step(pack, entry, concept_of)
        outcome: AgentOutcome = task.result()
    except ModelError as exc:
        yield RunFailed(error_class="model", message=str(exc), retryable=exc.retryable)
        return
    finally:
        if not task.done():      # the client went away mid-run: stop the model calls too
            task.cancel()
    if store is not None:
        store[run_id] = (note, outcome)
    async for event in _decide(pack, note, outcome, {}, started):
        yield event


async def _decide(pack: Pack, note: str, outcome: AgentOutcome, answers: dict, started: float) -> AsyncIterator:
    evidence, ids = _evidence(note, outcome.procs)
    for e in evidence:
        yield e
    for e in procedure_events(pack, resolved_procedures(pack, outcome.procs, answers)[0], ids):
        yield e
    yield PhaseStarted(phase="procedures", label=PHASE_LABELS["procedures"])
    summary = procedure_summary(pack, outcome.procs)
    yield ReasoningDelta(phase="procedures", text="Procedures found: " + (summary or "none") +
                         f". Navigation finished after {len(outcome.trace)} steps.")
    decision = execute(pack, outcome.procs, answers)
    for e in decision_events(pack, outcome.procs, decision, ids):
        yield e
    yield RunCompleted(procedure_summary=summary,
                       codes=[CodeLine(code=l.code, units=l.units, modifiers=l.modifiers) for l in decision.lines],
                       duration_ms=int((time.monotonic() - started) * 1000),
                       usage=Usage(input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens))


async def answer_run(pack: Pack, note: str, outcome: AgentOutcome, run_id: str, answers: dict) -> AsyncIterator:
    started = time.monotonic()
    yield RunStarted(run_id=run_id, engine="mednav-agent", model=None,
                     prompt_version=f"{PROMPT_VERSION}+pack:{pack.version}", note_length=len(note),
                     note_sha256=hashlib.sha256(note.encode()).hexdigest())
    async for event in _decide(pack, note, outcome, answers, started):
        yield event


def whatif(pack: Pack, outcome: AgentOutcome, answers: dict) -> dict:
    """The codes a set of answers would give, without streaming, storing or auditing anything."""
    decision = execute(pack, outcome.procs, answers)
    return {"codes": [{"code": l.code, "descriptor": pack.codes[l.code].descriptor, "units": l.units,
                       "modifiers": l.modifiers, "confidence": l.confidence} for l in decision.lines],
            "rejected": [{"code": r.code, "descriptor": pack.codes[r.code].descriptor if r.code in pack.codes else "",
                          "reason": r.reason, "kind": r.kind} for r in decision.rejections],
            "questions": len(decision.questions)}
