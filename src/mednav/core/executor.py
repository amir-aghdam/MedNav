"""The executor E(G, alpha): from facts to codes, questions and referrals.

1. Answers become facts (origin "answer").
2. For every performed procedure and every family of its concept: the unique satisfied code is proposed
   when no member is open; an open family yields one question (worst-case split, ties by facet id); a
   family whose members are all excluded, and a concept with no family, is referred to a coder.
3. Lines: one per proposed code; repeats add units; counted add-ons take units from a count rule.
4. Removal rules until nothing changes (each pass only removes): Medicare status B, add-on without an
   admissible primary, excluded_by (a more comprehensive code is present), excludes_if, documentation
   requirements the surgeon denied (an undocumented requirement keeps the code at low confidence and asks), NCCI pairs
   (indicator 0 removes column 2; indicator 1 asks whether the service was distinct).
5. Unit caps: frequency rules, then MUE.
Every reported code carries its provenance: the facts that satisfied it, the rules applied, the sources.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from mednav.core.facts import Fact, Procedure
from mednav.core.logic import Tri, code_status, evaluate, leaves, resolve_facet
from mednav.kb.pack import Cond, FacetSpec, Pack

EXCLUDED_STATUS = {"B"}
NUMERIC = ("count", "measure", "levels", "interspaces")


@dataclass
class Question:
    id: str                 # "<pid>:<facet>" or "<pid>:distinct_service:<code>"
    pid: str
    facet: str
    text: str
    choices: list[str]      # empty for a number
    codes: list[str]


@dataclass
class Line:
    code: str
    units: int
    pid: str
    basis: list[str]
    confidence: str
    modifiers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    family: str | None = None


@dataclass
class Rejection:
    code: str
    reason: str
    source: str | None
    kind: Literal["sibling", "rule"]


@dataclass
class Referral:
    pid: str | None
    quote: str
    reason: str


@dataclass
class Provenance:
    facts: dict[str, Fact]
    rules: list[str]
    sources: list[str]


@dataclass
class Decision:
    lines: list[Line]
    rejections: list[Rejection]
    questions: list[Question]
    referrals: list[Referral]
    provenance: dict[str, Provenance]
    proposed: list[str]
    iterations: int


# ---------------------------------------------------------------- answers

def parse_answer(spec: FacetSpec, raw: Any) -> Any:
    """A surgeon's answer as a facet value; raises ValueError when it is not a value of the facet."""
    if spec.type == "bool":
        if raw in (True, "yes"):
            return True
        if raw in (False, "no"):
            return False
    elif spec.type == "enum":
        if raw in spec.values:
            return raw
    elif spec.type == "count":
        value = int(raw)
        if value >= 0:
            return value
    elif spec.type == "measure":
        value = float(raw)
        if math.isfinite(value) and value >= 0:
            return value
    elif spec.type in ("levels", "interspaces"):
        items = raw if isinstance(raw, list) else [x.strip() for x in str(raw).split(",") if x.strip()]
        if items and all(x in spec.values for x in items):
            return items
    raise ValueError(f"{raw!r} is not a value of facet {spec.id}")


def _apply_answers(pack: Pack, procs: list[Procedure], answers: dict[str, Any]) -> dict[str, bool]:
    """Writes facet answers into the procedures; returns distinct-service answers {code: bool}."""
    by_pid = {p.pid: p for p in procs}
    distinct: dict[str, bool] = {}
    for qid, raw in answers.items():
        pid, _, facet = qid.partition(":")
        if pid not in by_pid:
            raise KeyError(f"answer {qid}: unknown procedure {pid}")
        if facet == "performed":                     # the surgeon says the procedure was not done
            if raw not in (False, "no"):
                raise ValueError(f"answer {qid}: only 'no' denies a procedure, got {raw!r}")
            by_pid[pid].status = "not_performed"
            continue
        if facet.startswith("distinct_service:"):
            distinct[facet.partition(":")[2]] = raw in (True, "yes")
            continue
        spec = pack.facets[facet]
        by_pid[pid].facts[facet] = Fact(facet, parse_answer(spec, raw), "answer")
    return distinct


def _implied(pack: Pack, procs: list[Procedure]) -> list[Procedure]:
    """Steps that implied_by rules add: when a performed procedure can produce one of the rule's primaries and
    no procedure of the rule code's concept was recorded, add that concept's step with the rule's facet fixed.
    The step's other facets stay unresolved, so its family asks a question instead of reporting a code."""
    out: list[Procedure] = []
    for rule in pack.rules:
        if rule.type != "implied_by":
            continue
        concept = next(f.concept for f in pack.families.values() if rule.code in f.members)
        if any(p.concept == concept for p in procs):
            continue
        primaries = set(rule.primaries)
        trigger = next((p for p in procs if p.status == "performed" and any(
            primaries & set(pack.families[f].members) for f in pack.concepts[p.concept].families)), None)
        if trigger is None:
            continue
        w = rule.when
        out.append(Procedure(f"implied-{rule.id}", concept, "performed", trigger.quote, trigger.span,
                             {w.facet: Fact(w.facet, w.value, "rule")}))
    return out


# ---------------------------------------------------------------- questions

def _probes(spec: FacetSpec, conds: list[Cond]) -> list[Any]:
    """Representative values of a facet: its domain, or the thresholds the family's conditions use."""
    if spec.type == "enum":
        return list(spec.values)
    if spec.type == "bool":
        return [True, False]
    step = 0.5 if spec.type == "measure" else 1
    points = {0}
    for c in conds:
        for t in (c.value if c.op == "between" else [c.value]):
            if isinstance(t, (int, float)) and not isinstance(t, bool):
                points |= {t - step, t, t + step}
    points = sorted(p for p in points if p >= 0)
    if spec.type in ("levels", "interspaces"):          # an empty list means "not documented"
        return [[f"_{i}" for i in range(int(n))] for n in points if n >= 1]
    return points


def _family_conds(pack: Pack, family_id: str, facet: str) -> list[Cond]:
    out: list[Cond] = []
    for reqs in pack.families[family_id].members.values():
        for c in reqs.values():
            spec = pack.facets[c.facet]
            out += [c] if c.facet == facet else [d for d in spec.derive_any_of if d.facet == facet]
    return out


def choose_question(pack: Pack, family_id: str, proc: Procedure, status: dict[str, Tri]) -> Question:
    """Worst-case split: the unresolved facet whose least informative answer leaves the
    fewest candidate codes; ties broken by facet id."""
    candidates = [c for c, s in status.items() if s is not Tri.F]
    unresolved: set[str] = set()
    for code in candidates:
        for cond in pack.families[family_id].members[code].values():
            for leaf in leaves(cond, pack):
                if resolve_facet(pack.facets[leaf], proc.facts.get(leaf))[0] is None:
                    unresolved.add(leaf)
    if not unresolved:
        raise RuntimeError(f"family {family_id} is open but has no unresolved facet")
    best: tuple[int, str] | None = None
    for facet in sorted(unresolved):
        spec = pack.facets[facet]
        worst = 0
        for value in _probes(spec, _family_conds(pack, family_id, facet)):
            trial = {**proc.facts, facet: Fact(facet, value, "answer")}
            left = sum(1 for s in code_status(pack, family_id, trial).values() if s is not Tri.F)
            worst = max(worst, left)
        if best is None or (worst, facet) < best:
            best = (worst, facet)
    facet = best[1]
    spec = pack.facets[facet]
    choices = list(spec.values) if spec.type == "enum" else (["yes", "no"] if spec.type == "bool" else [])
    return Question(f"{proc.pid}:{facet}", proc.pid, facet, spec.question, choices, sorted(candidates))


# ---------------------------------------------------------------- lines

def _used_facts(pack: Pack, conds: list[Cond], proc: Procedure) -> dict[str, Fact]:
    used: dict[str, Fact] = {}
    for cond in conds:
        for leaf in leaves(cond, pack):
            value, origin = resolve_facet(pack.facets[leaf], proc.facts.get(leaf))
            if value is None:
                continue
            used[leaf] = proc.facts[leaf] if origin in ("quote", "answer", "rule") else Fact(leaf, value, "default")
    return used


def _confidence(facts: dict[str, Fact]) -> str:
    return "moderate" if any(f.origin in ("default", "rule") or f.partial for f in facts.values()) else "high"


def _count(pack: Pack, rule, group: list[Procedure]) -> tuple[int | None, Fact | None]:
    """The count a counts rule uses: the largest documented count, or the number of levels named."""
    best: tuple[int, Fact] | None = None
    for proc in group:
        value, origin = resolve_facet(pack.facets[rule.facet], proc.facts.get(rule.facet))
        if value is None:
            continue
        n = len(value) if isinstance(value, list) else int(value)
        fact = proc.facts[rule.facet] if origin in ("quote", "answer", "rule") else Fact(rule.facet, value, "default")
        if best is None or n > best[0]:
            best = (n, fact)
    return (best[0], best[1]) if best else (None, None)


def _counted(pack: Pack, code: str, rule, group: list[Procedure], questions: list[Question],
             prov: dict[str, Provenance]) -> Line | None:
    first = group[0]
    if rule.when and evaluate(rule.when, first.facts, pack) is not Tri.T:
        return None
    stated, fact = _count(pack, rule, group)
    total = max(stated or 0, len(group))
    if stated is None and len(group) == 1:
        spec = pack.facets[rule.facet]
        questions.append(Question(f"{first.pid}:{rule.facet}", first.pid, rule.facet, spec.question, [], [code]))
        return None
    minus = rule.minus
    facts = {rule.facet: fact} if fact else {}
    if isinstance(minus, str):
        value, origin = resolve_facet(pack.facets[minus], first.facts.get(minus))
        if value is None:
            if total > 1:
                spec = pack.facets[minus]
                questions.append(Question(f"{first.pid}:{minus}", first.pid, minus, spec.question, [], [code]))
            return None
        facts[minus] = first.facts[minus] if origin in ("quote", "answer", "rule") else Fact(minus, value, "default")
        minus = int(value)
    units = (total - minus) // rule.per
    if units <= 0:
        return None
    prov[code] = Provenance(facts, [rule.id], [rule.source])
    return Line(code, units, first.pid, sorted(facts), _confidence(facts), sources=[rule.source])


# ---------------------------------------------------------------- removal rules

def constrain(pack: Pack, lines: list[Line], procs: dict[str, Procedure], distinct: dict[str, bool]
              ) -> tuple[list[Line], list[Rejection], list[Question], int]:
    """Removal rules to a fixed point, then unit caps. Returns kept lines, rejections, questions and the
    number of passes (at most |lines| + 1, since every pass that changes the set removes a line)."""
    active = sorted(lines, key=lambda l: l.code)
    rejections: list[Rejection] = []
    questions: list[Question] = []
    flagged: set[tuple[str, str]] = set()

    def drop(line: Line, reason: str, source: str | None) -> None:
        active.remove(line)
        rejections.append(Rejection(line.code, reason, source, "rule"))

    passes = 0
    changed = True
    while changed:
        passes += 1
        changed = False
        for line in list(active):
            if pack.codes[line.code].status in EXCLUDED_STATUS:
                drop(line, "Medicare status B: always bundled into another service.", None)
                changed = True
        present = {l.code for l in active}
        for line in list(active):
            for rule in pack.rules_of(line.code, "addon_of"):
                eligible = ({c for c in present if not pack.codes[c].is_addon} if rule.any_primary
                            else set(rule.primaries) & present)
                if not eligible:
                    drop(line, "Add-on code without an admissible primary procedure.", rule.source)
                    changed = True
                    break
        present = {l.code for l in active}
        for line in list(active):
            for rule in pack.rules_of(line.code, "excluded_by"):
                covering = sorted(set(rule.primaries) & present)
                if covering:
                    drop(line, rule.reason or f"Included in {covering[0]}.", rule.source)
                    changed = True
                    break
        for line in list(active):
            proc = procs.get(line.pid)
            for rule in pack.rules_of(line.code, "excludes_if"):
                if rule.when and proc and evaluate(rule.when, proc.facts, pack) is Tri.T:
                    drop(line, rule.reason, rule.source)
                    changed = True
                    break
        for line in list(active):
            proc = procs.get(line.pid)
            for rule in pack.rules_of(line.code, "requires_doc"):
                if not rule.when or proc is None:
                    continue
                verdict = evaluate(rule.when, proc.facts, pack)
                if verdict is Tri.T:
                    continue
                if verdict is Tri.U:
                    # Undocumented requirement: keep the code at low confidence and ask (a flag, not a removal).
                    if (line.code, rule.id) not in flagged:
                        flagged.add((line.code, rule.id))
                        line.confidence = "low"
                        line.notes.append(rule.reason or "A documentation requirement is not confirmed.")
                        spec = pack.facets[rule.when.facet]
                        choices = ["yes", "no"] if spec.type == "bool" else list(spec.values)
                        questions.append(Question(f"{line.pid}:{rule.when.facet}", line.pid, rule.when.facet,
                                                  spec.question, choices, [line.code]))
                    continue
                drop(line, rule.reason or "A documentation requirement is not met.", rule.source)
                changed = True
                break
        for c1 in sorted({l.code for l in active}):
            if c1 not in {l.code for l in active}:
                continue
            for line in list(active):
                edge = pack.ncci_indicator(c1, line.code) if line.code != c1 else None
                if edge is None:
                    continue
                indicator, src = edge
                if indicator == 1 and distinct.get(line.code) is True:
                    if "59" not in line.modifiers:
                        line.modifiers.append("59")
                    continue
                if indicator == 0:
                    drop(line, f"NCCI pairs {c1} with {line.code}; no modifier may override it.", src)
                elif distinct.get(line.code) is False:
                    drop(line, f"NCCI pairs {c1} with {line.code}; the surgeon confirmed it was not a distinct service.", src)
                else:
                    drop(line, f"NCCI pairs {c1} with {line.code}; it is reportable only as a distinct service.", src)
                    questions.append(Question(f"{line.pid}:distinct_service:{line.code}", line.pid,
                                              f"distinct_service:{line.code}",
                                              f"Was {line.code} a distinct service from {c1} (separate site, session or lesion)?",
                                              ["yes", "no"], [line.code]))
                changed = True

    for line in active:
        for rule in pack.rules_of(line.code, "frequency"):
            if rule.max is not None and line.units > rule.max:
                line.units = rule.max
                line.notes.append(f"limited to {rule.max} per session")
        mue = pack.codes[line.code].mue
        if mue and line.units > mue:
            line.units = mue
            line.notes.append(f"units capped at the Medicare limit of {mue}")
    return active, rejections, questions, passes


# ---------------------------------------------------------------- executor

def resolved_procedures(pack: Pack, procs: list[Procedure], answers: dict[str, Any] | None = None
                        ) -> tuple[list[Procedure], dict[str, bool]]:
    """The procedures the executor decides from: a copy of the recorded ones plus implied steps, with the
    surgeon's answers written in. Returns them and the distinct-service answers {code: bool}."""
    import copy

    procs = copy.deepcopy(procs)
    procs += _implied(pack, procs)
    return procs, _apply_answers(pack, procs, answers or {})


def execute(pack: Pack, procs: list[Procedure], answers: dict[str, Any] | None = None) -> Decision:
    procs, distinct = resolved_procedures(pack, procs, answers)
    questions: list[Question] = []
    referrals: list[Referral] = []
    rejections: list[Rejection] = []
    prov: dict[str, Provenance] = {}
    resolved: dict[str, list[tuple[Procedure, str]]] = {}     # code -> [(procedure, family)]

    for proc in procs:
        if proc.status != "performed":
            continue
        concept = pack.concepts[proc.concept]
        if not concept.families:
            if concept.surgeon_service:
                referrals.append(Referral(proc.pid, proc.quote, f"{concept.label} has no codes in the guideline graph."))
            continue
        for fam_id in concept.families:
            status = code_status(pack, fam_id, proc.facts)
            satisfied = [c for c, s in status.items() if s is Tri.T]
            open_ = [c for c, s in status.items() if s is Tri.U]
            if open_:
                questions.append(choose_question(pack, fam_id, proc, status))
            elif len(satisfied) == 1:
                resolved.setdefault(satisfied[0], []).append((proc, fam_id))
                for code, s in status.items():
                    if s is Tri.F:
                        rejections.append(Rejection(code, "A sibling code's requirements are not met.", None, "sibling"))
            elif not satisfied:
                fam = pack.families[fam_id]
                hit = next((nr for nr in fam.not_reported
                            if resolve_facet(pack.facets[nr.facet], proc.facts.get(nr.facet))[0] == nr.value), None)
                if hit is not None:      # performed, but the graph says it is not separately reported
                    rejections += [Rejection(code, hit.reason, None, "rule") for code in fam.members]
                else:
                    referrals.append(Referral(proc.pid, proc.quote, f"No code of {fam.label} matches the documented facts."))
            else:
                raise RuntimeError(f"family {fam_id}: {satisfied} satisfied together (mutual exclusion violated)")

    by_pid = {p.pid: p for p in procs}
    lines: list[Line] = []
    for code, group in sorted(resolved.items()):
        group_procs = [p for p, _ in group]
        family = group[0][1]
        conds = list(pack.families[family].members[code].values())
        facts = _used_facts(pack, conds, group_procs[0])
        counting = [(addon, rule) for addon in pack.addons_by_family.get(family, [])
                    for rule in pack.rules_of(addon, "counts")
                    if code in {p for a in pack.rules_of(addon, "addon_of") for p in a.primaries}]
        own = next((ln for rule in pack.rules_of(code, "counts")
                    if (ln := _counted(pack, code, rule, group_procs, questions, {})) is not None), None)
        units = own.units if own else (1 if counting else len(group_procs))
        sources = [s for s in [pack.codes[code].descriptor_src] if s]
        prov[code] = Provenance(facts, [], sources)
        lines.append(Line(code, units, group_procs[0].pid, sorted(facts), _confidence(facts), sources=sources, family=family))
        for addon, rule in counting:
            line = _counted(pack, addon, rule, group_procs, questions, prov)
            if line is not None:
                line.family = family
                lines.append(line)

    proposed = [l.code for l in lines]
    kept, removed, rule_questions, passes = constrain(pack, lines, by_pid, distinct)
    for line in kept:
        prov[line.code].rules += [n for n in line.notes]
    kept_codes = {l.code for l in kept}
    rejections = [r for r in rejections if r.code not in kept_codes and r.code not in resolved] + removed
    return Decision(kept, rejections, questions + rule_questions, referrals,
                    {c: p for c, p in prov.items() if c in kept_codes}, proposed, passes)
