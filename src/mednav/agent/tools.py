"""The toolbox: executes one agent action against the note and the guideline graph.

Every action returns an Observation (text for the model, ok flag). Nothing the model says becomes a fact
until it passes these checks:
- vocabulary: the procedure id exists, the facet is one this procedure's families use, the value is in
  the facet's domain;
- grounding: the quote is located in the note (core.evidence.locate). A fact quote that fails twice is
  recorded as not documented; a procedure quote that fails is refused;
- support: a measure's quote must state its number; levels must be named in the quote (ranges such as
  "L3-L5" expand); a count whose number is not stated is kept but marked partial.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from mednav.core.evidence import locate
from mednav.core.facts import Fact, Procedure
from mednav.core.logic import Tri, code_status, leaves
from mednav.kb.pack import FacetSpec, Pack


def relevant_facets(pack: Pack, concept: str) -> list[str]:
    """Facets the families of a concept use: their conditions (through derived facets) and count rules."""
    out: list[str] = []
    for fam_id in pack.concepts[concept].families:
        for reqs in pack.families[fam_id].members.values():
            for cond in reqs.values():
                out += leaves(cond, pack)
        for addon in pack.addons_by_family.get(fam_id, []):
            for rule in pack.rules_of(addon, "counts"):
                out.append(rule.facet)
                if isinstance(rule.minus, str):
                    out.append(rule.minus)
        for code in pack.families[fam_id].members:
            for rule in pack.rules_of(code, "counts") + pack.rules_of(code, "requires_doc") + \
                    pack.rules_of(code, "excludes_if"):
                if rule.facet:
                    out.append(rule.facet)
                if rule.when:
                    out += leaves(rule.when, pack)
    return [f for f in dict.fromkeys(out) if pack.facets[f].extractable]

MAX_QUOTE_FAILURES = 2
_LEVEL = re.compile(r"\b([CTLS])(\d{1,2})(?:\s*[-–/]\s*([CTLS])?(\d{1,2}))?\b")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_COUNT_WORDS = {0: ["zero", "none", "no"], 1: ["one", "single"], 2: ["two", "both"], 3: ["three"], 4: ["four"],
                5: ["five"], 6: ["six"], 7: ["seven"], 8: ["eight"], 9: ["nine"], 10: ["ten"]}
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")


def levels_named(quote: str) -> set[str]:
    """Levels and interspaces a quote names. 'L4-5' yields L4, L5 and L4-L5; 'L3-L5' also yields L4."""
    out: set[str] = set()
    for m in _LEVEL.finditer(quote):
        prefix, first = m.group(1), int(m.group(2))
        out.add(f"{prefix}{first}")
        if m.group(4):
            lower_prefix, last = m.group(3) or prefix, int(m.group(4))
            out |= {f"{lower_prefix}{last}", f"{prefix}{first}-{lower_prefix}{last}"}
            if lower_prefix == prefix and last > first:
                out |= {f"{prefix}{n}" for n in range(first, last + 1)}
    return out


def count_stated(n: int, quote: str) -> bool:
    low = quote.lower()
    return str(n) in _NUMBER.findall(low) or any(re.search(rf"\b{w}\b", low) for w in _COUNT_WORDS.get(n, []))


def parse_value(spec: FacetSpec, value):
    """The value in the facet's domain; raises ValueError with a message for the model."""
    if spec.type == "enum":
        if value in spec.values:
            return value
        raise ValueError(f"{value!r} is not one of {spec.values}")
    if spec.type == "bool":
        if value in (True, "yes", "true"):
            return True
        if value in (False, "no", "false"):
            return False
        raise ValueError(f"{value!r} is not one of [true, false]")
    if spec.type == "count":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0 or value != int(value):
            raise ValueError(f"{value!r} is not one of the non-negative whole numbers")
        return int(value)
    if spec.type == "measure":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"{value!r} is not one of the non-negative numbers (in {spec.unit})")
        return float(value)
    if spec.type in ("levels", "interspaces"):
        items = value if isinstance(value, list) else [value]
        bad = [v for v in items if v not in spec.values]
        if bad or not items:
            raise ValueError(f"{bad or items!r} is not one of the {spec.type} (e.g. {spec.values[:3]})")
        return list(dict.fromkeys(items))
    raise ValueError(f"facet {spec.id} cannot be submitted")


@dataclass
class Observation:
    text: str
    ok: bool
    done: bool = False


class Toolbox:
    def __init__(self, pack: Pack, note: str) -> None:
        self.pack, self.note = pack, note
        self.procs: dict[str, Procedure] = {}
        self.outside: list[str] = []
        self.accepted_spans: list[tuple[int, int]] = []
        self.quote_failures: dict[tuple[str, str], int] = {}

    # ---- dispatch
    def apply(self, action: dict) -> Observation:
        handler = getattr(self, f"_{action.get('tool')}", None)
        if handler is None:
            return Observation(f"Unknown tool {action.get('tool')!r}.", False)
        args = {k: v for k, v in action.items() if k != "tool"}
        try:
            return handler(**args)
        except TypeError as exc:
            return Observation(f"Wrong arguments for {action.get('tool')}: {exc}", False)

    # ---- graph
    def relevant_facets(self, concept: str) -> list[str]:
        return relevant_facets(self.pack, concept)

    def _open_node(self, node: str) -> Observation:
        p = self.pack
        if node == "root":
            lines = [f"- {d.id}: {d.label}. {d.describe}" for d in p.domains.values()]
            return Observation("Domains:\n" + "\n".join(lines), True)
        if node in p.domains:
            d = p.domains[node]
            lines = [f"- {c}: {p.concepts[c].label}. {p.concepts[c].describe}" for c in d.concepts]
            return Observation(f"{d.label}. Procedures:\n" + "\n".join(lines), True)
        if node in p.concepts:
            c = p.concepts[node]
            if not c.families:
                return Observation(f"{c.label}. {c.describe} No codes for it in the guideline graph; "
                                   "start it anyway if it was performed so it is referred to a coder.", True)
            facets = ", ".join(self.relevant_facets(node))
            return Observation(f"{c.label}. {c.describe} Facts that decide its codes: {facets}. "
                               "If it was done, call start_procedure once per instance.", True)
        return Observation(f"Unknown node {node!r}.", False)

    # ---- procedures and facts
    def _start_procedure(self, concept: str, status: str, quote: str) -> Observation:
        if concept not in self.pack.concepts:
            return Observation(f"Unknown concept {concept!r}.", False)
        span = locate(self.note, quote)
        if span is None:
            return Observation("That quote is not in the note. Quote the note verbatim.", False)
        pid = f"p{len(self.procs) + 1}"
        self.procs[pid] = Procedure(pid, concept, status, quote, span)
        self.accepted_spans.append(span)
        if status != "performed":
            return Observation(f"Recorded {pid} ({concept}) as {status}; it will not be coded.", True)
        return Observation(f"Started {pid} ({concept}). Call get_facets for {pid}.", True)

    def _get_facets(self, pid: str) -> Observation:
        proc = self.procs.get(pid)
        if proc is None:
            return Observation(f"Unknown procedure {pid!r}.", False)
        needed: list[str] = []
        for fam_id in self.pack.concepts[proc.concept].families:
            status = code_status(self.pack, fam_id, proc.facts)
            for code, s in status.items():
                if s is Tri.F:
                    continue
                for cond in self.pack.families[fam_id].members[code].values():
                    needed += leaves(cond, self.pack)
        needed += [f for f in self.relevant_facets(proc.concept) if f not in needed]
        open_ = [f for f in dict.fromkeys(needed) if self.pack.facets[f].extractable and f not in proc.facts]
        if not open_:
            return Observation(f"{pid}: every deciding fact is recorded. Start the next procedure or finish.", True)
        lines = []
        for f in open_:
            spec = self.pack.facets[f]
            domain = spec.values if spec.type in ("enum",) else (
                "true/false" if spec.type == "bool" else f"{spec.type}{' in ' + spec.unit if spec.unit else ''}")
            hint = f" {spec.instruction}" if spec.instruction else ""
            lines.append(f"- {f} ({domain}): {spec.question}{hint}")
        return Observation(f"{pid} needs:\n" + "\n".join(lines) +
                           "\nSubmit each with a verbatim quote, or the value \"not_documented\".", True)

    def _submit_fact(self, pid: str, facet: str, value, quote: str) -> Observation:
        proc = self.procs.get(pid)
        if proc is None:
            return Observation(f"Unknown procedure {pid!r}.", False)
        if facet not in self.pack.facets or facet not in self.relevant_facets(proc.concept):
            return Observation(f"{facet!r} does not decide any code of {proc.concept}.", False)
        spec = self.pack.facets[facet]
        if value == "not_documented":
            proc.facts[facet] = Fact(facet, None, "not_documented")
            return Observation(f"{pid}.{facet}: recorded as not documented.", True)
        try:
            parsed = parse_value(spec, value)
        except ValueError as exc:
            return Observation(f"{pid}.{facet}: {exc}.", False)
        span = locate(self.note, quote)
        if span is None:
            key = (pid, facet)
            self.quote_failures[key] = self.quote_failures.get(key, 0) + 1
            if self.quote_failures[key] >= MAX_QUOTE_FAILURES:
                proc.facts[facet] = Fact(facet, None, "not_documented")
                return Observation(f"{pid}.{facet}: quote not found again; recorded as not documented.", False)
            return Observation(f"{pid}.{facet}: that quote is not in the note. Quote it verbatim.", False)
        partial = False
        if spec.type == "measure" and not any(float(n) in (parsed, parsed / 10) for n in _NUMBER.findall(quote)):
            return Observation(f"{pid}.{facet}: the quote does not state {parsed:g}.", False)
        if spec.type in ("levels", "interspaces"):
            named = levels_named(quote)
            kept = [v for v in parsed if v in named]
            if not kept:
                return Observation(f"{pid}.{facet}: the quote names none of {parsed}.", False)
            partial, parsed = len(kept) < len(parsed), kept
        if spec.type == "count":
            partial = not count_stated(parsed, quote)
        proc.facts[facet] = Fact(facet, parsed, "quote", quote=quote, span=span, partial=partial)
        self.accepted_spans.append(span)
        return Observation(f"{pid}.{facet} = {parsed}.", True)

    def _link(self, pid: str, quote: str) -> Observation:
        """Attach a sentence that is a step of an already recorded procedure (access, navigation, injection,
        closure) to it, so the coverage check counts it; adds no fact and no code."""
        if pid not in self.procs:
            return Observation(f"Unknown procedure {pid!r}.", False)
        span = locate(self.note, quote)
        if span is None:
            return Observation("That quote is not in the note. Quote it verbatim.", False)
        self.accepted_spans.append(span)
        return Observation(f"Linked to {pid}.", True)

    # ---- note
    def _search_note(self, query: str) -> Observation:
        words = [w.lower() for w in re.findall(r"\w+", query)]
        hits = [s.strip() for s in _SENTENCE.findall(self.note) if words and all(w in s.lower() for w in words)]
        if not hits:
            return Observation(f"No sentence contains {query!r}.", True)
        return Observation("\n".join(f"- {h}" for h in hits[:5]), True)

    def _finish(self, outside_guideline: list[str]) -> Observation:
        located = [q for q in outside_guideline if locate(self.note, q) is not None]
        self.outside = located
        return Observation("Finished.", True, done=True)
