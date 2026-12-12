"""Load and validate a graph folder: codes, vocabulary, decision tables and rules.

Layout: external_codes.yaml lists every code; concepts.yaml, facets.yaml, families.yaml and rules.yaml hold the
shared vocabulary; each domains/*.yaml file (one per clinical domain) may add `concepts`, `facets`, `families`
and `rules` in the same shapes. Files merge in name order; an id defined twice is an error.

Validation (any failure raises CurationError listing every problem):
- codes named anywhere exist;
- facets and values referenced by tables and rules exist and fit the facet type;
- no two members of a family can be satisfied by the same facts (numeric comparisons, including between
  [low, high], are checked as ranges, so "le 2" and "gt 2" do not collide);
- comparisons on a levels or interspaces facet compare the count and need a number;
- a counts rule counts a levels, interspaces or count facet, subtracts a number or another count facet
  (`minus`, default 1) and divides by `per` (default 1, rounding down; for timed add-ons such as each additional
  15 minutes);
- concept <-> family references agree;
- every source is `{curated: <text>}`, unless a Guideline is given to resolve other citations.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml



LEVELS = [f"C{i}" for i in range(1, 8)] + [f"T{i}" for i in range(1, 13)] + [f"L{i}" for i in range(1, 6)] + [f"S{i}" for i in range(1, 6)]
INTERSPACES = [f"{a}-{b}" for a, b in zip(LEVELS, LEVELS[1:])]
FACET_TYPES = {"enum", "bool", "levels", "interspaces", "measure", "count", "derived"}
OPS = {"eq", "in", "gt", "ge", "lt", "le", "between", "is"}
COMPARISONS = ("gt", "ge", "lt", "le", "between")   # between: [low, high], both inclusive
RULE_TYPES = {"addon_of", "counts", "frequency", "excludes_if", "requires_doc", "excluded_by", "implied_by"}


class CurationError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Req:
    op: str
    value: Any


@dataclass(frozen=True)
class Cond:
    facet: str
    op: str
    value: Any


@dataclass
class Facet:
    id: str
    type: str
    values: list[str] = field(default_factory=list)
    absent: Any = "unknown"          # "unknown" | False | {"value": v}
    question: str = ""
    instruction: str = ""
    cues: dict[str, list[str]] = field(default_factory=dict)
    statements: dict[str, str] = field(default_factory=dict)   # value -> clinical sentence (surgeon's addendum)
    unit: str | None = None
    derive_any_of: list[Cond] = field(default_factory=list)
    derive_check: str | None = None
    source: dict | None = None
    source_id: str | None = None   # resolved source id

    @property
    def extractable(self) -> bool:
        return self.type != "derived"


@dataclass
class Domain:
    """Top level of the navigation hierarchy: one clinical domain (one domains/*.yaml file)."""
    id: str
    label: str
    describe: str


@dataclass
class Concept:
    id: str
    label: str
    describe: str
    families: list[str]
    domain: str
    surgeon_service: bool = True   # false: another service's work (pathology, monitoring); never prompts manual coding
    detect: list[str] = field(default_factory=list)   # regexes; a matching, non-negated sentence adds the procedure if the model missed it


@dataclass
class Family:
    id: str
    concept: str
    label: str
    members: dict[str, dict[str, Req]]
    not_reported: list[dict] = field(default_factory=list)   # [{facet, value, reason}]: done, not separately reported


@dataclass
class SourceRef:
    """A resolved source: a statement written in the graph (curated) or a passage of a guideline text."""
    id: str
    kind: str                 # "curated" | a guideline kind such as "book"
    text: str
    page: int | None = None
    bbox: tuple[int, int, int, int] | None = None
    code: str | None = None
    section: str | None = None
    status: str = "book"      # "book" | "pending_review" | "reviewed"


@dataclass
class Rule:
    id: str
    type: str
    code: str
    source: SourceRef
    primaries: list[str] = field(default_factory=list)
    any_primary: bool = False
    facet: str | None = None
    max: int | None = None
    when: Cond | None = None
    reason: str = ""
    minus: int | str = 1       # counts: subtract this number, or the value of this count facet
    per: int = 1               # counts: then divide by this and round down


@dataclass
class ExternalCode:
    """A code with its description, from external_codes.yaml."""
    code: str
    descriptor: str
    clinical: str
    is_addon: bool
    mue: int | None
    chapter: str
    pages: list[int]
    source_id: str


@dataclass
class Curated:
    domains: dict[str, Domain]
    concepts: dict[str, Concept]
    facets: dict[str, Facet]
    families: dict[str, Family]
    rules: list[Rule]
    sources: dict[str, SourceRef]
    external: dict[str, ExternalCode] = field(default_factory=dict)


def _req(value: Any) -> Req:
    if isinstance(value, dict):
        return Req(value["op"], value["value"])
    if isinstance(value, list):
        return Req("in", value)
    return Req("eq", value)


def _cond(raw: dict) -> Cond:
    return Cond(raw["facet"], raw["op"], raw["value"])


class Guideline(Protocol):
    """A source text the graph is drawn from (the full build): its codes, citations into it, and each code's
    descriptor as a source. A graph folder alone needs none: every code is in external_codes.yaml and every
    source is `{curated: ...}`."""

    def has(self, code: str) -> bool: ...
    def cite(self, raw: dict, problems: list[str], where: str) -> SourceRef | None: ...
    def descriptor(self, code: str) -> SourceRef: ...


def _source(raw: dict, guideline: Guideline | None, problems: list[str], where: str) -> SourceRef | None:
    if "curated" in raw:
        return SourceRef(id=f"curated:{where}", kind="curated", text=" ".join(str(raw["curated"]).split()),
                         status=raw.get("status", "pending_review"))
    if guideline is None:
        problems.append(f"{where}: a source must be {{curated: <text>}}")
        return None
    return guideline.cite(raw, problems, where)


_INF = float("inf")


def _interval(r: Req) -> tuple[float, bool, float, bool] | None:
    """A comparison as (low, low_inclusive, high, high_inclusive); None if not a comparison."""
    if r.op == "between":
        return float(r.value[0]), True, float(r.value[1]), True
    v = float(r.value) if r.op in ("gt", "ge", "lt", "le") else None
    return {"gt": (v, False, _INF, False), "ge": (v, True, _INF, False),
            "lt": (-_INF, False, v, False), "le": (-_INF, False, v, True)}.get(r.op)


def _compatible(a: Req, b: Req) -> bool:
    """Could one fact value satisfy both requirements?"""
    def as_set(r: Req):
        if r.op in ("eq", "is"):
            return {r.value}
        if r.op == "in":
            return set(r.value)
        return None
    sa, sb = as_set(a), as_set(b)
    if sa is not None and sb is not None:
        return bool(sa & sb)
    ia, ib = _interval(a), _interval(b)
    if ia and ib:
        lo, lo_in = max((ia[0], ia[1]), (ib[0], ib[1]), key=lambda x: (x[0], not x[1]))
        hi, hi_in = min((ia[2], ia[3]), (ib[2], ib[3]), key=lambda x: (x[0], x[1]))
        return lo < hi or (lo == hi and lo_in and hi_in)
    return True  # mixed kinds: assume overlap is possible; resolution still reports conflicts


def _check_value(facet: Facet, req_op: str, value: Any, problems: list[str], where: str) -> None:
    if req_op not in OPS:
        problems.append(f"{where}: unknown operator {req_op}")
        return
    if req_op == "between":
        if not (isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
                and value[0] <= value[1]) or facet.type not in ("measure", "levels", "interspaces", "count"):
            problems.append(f"{where}: between needs [low, high] numbers on a measure or count facet")
        return
    values = value if isinstance(value, list) else [value]
    if facet.type == "enum":
        for v in values:
            if v not in facet.values:
                problems.append(f"{where}: {v!r} is not a value of {facet.id}")
    elif facet.type in ("bool", "derived") and req_op in ("eq", "is"):
        if not all(isinstance(v, bool) for v in values):
            problems.append(f"{where}: {facet.id} needs true/false")
    elif facet.type == "measure" and req_op not in COMPARISONS:
        problems.append(f"{where}: {facet.id} is a measure; use gt/ge/lt/le/between")
    elif facet.type in ("levels", "interspaces", "count"):
        if req_op not in COMPARISONS or not all(isinstance(v, int) and not isinstance(v, bool) for v in values):
            problems.append(f"{where}: {facet.id} is compared by count; use gt/ge/lt/le/between with numbers")


def _read_all(directory: Path, problems: list[str]) -> dict[str, Any]:
    """Base files plus every domains/*.yaml, merged; an id defined twice is a problem."""
    directory = Path(directory)
    base = {key: yaml.safe_load((directory / f"{key}.yaml").read_text())[key]
            for key in ("concepts", "facets", "families", "rules")}
    base["domains"] = []
    for path in sorted((directory / "domains").glob("*.yaml")) if (directory / "domains").is_dir() else []:
        extra = yaml.safe_load(path.read_text()) or {}
        where = f"domains/{path.name}"
        block = extra.get("domain")
        if not block:
            problems.append(f"{where}: no domain block")
        else:
            base["domains"].append(block)
            for item in extra.get("concepts") or []:
                item.setdefault("domain", block["id"])
        for key in ("facets", "families"):
            for k, v in (extra.get(key) or {}).items():
                if k in base[key]:
                    problems.append(f"{where}: {key[:-1]} {k} defined twice")
                base[key][k] = v
        for key in ("concepts", "rules"):
            seen = {item["id"] for item in base[key]}
            for item in extra.get(key) or []:
                if item["id"] in seen:
                    problems.append(f"{where}: {key[:-1]} {item['id']} defined twice")
                seen.add(item["id"])
                base[key].append(item)
    return base


def load_curated(directory: Path, guideline: Guideline | None = None) -> Curated:
    has = guideline.has if guideline else (lambda code: False)
    problems: list[str] = []
    data = _read_all(directory, problems)
    sources: dict[str, SourceRef] = {}
    external: dict[str, ExternalCode] = {}
    ext_path = Path(directory) / "external_codes.yaml"
    for raw in (yaml.safe_load(ext_path.read_text()) or {}).get("codes") or [] if ext_path.exists() else []:
        code = str(raw["code"])
        if has(code):
            problems.append(f"external code {code}: already in the guideline")
            continue
        if code in external:
            problems.append(f"external code {code}: defined twice")
            continue
        src = _source(raw["source"], guideline, problems, f"external code {code}")
        if src is None:
            continue
        sources[src.id] = src
        external[code] = ExternalCode(code=code, descriptor=" ".join(str(raw["descriptor"]).split()),
                                      clinical=" ".join(str(raw.get("clinical", "")).split()),
                                      is_addon=bool(raw["is_addon"]), mue=raw.get("mue"), chapter=raw["chapter"],
                                      pages=[int(p) for p in raw["pages"]], source_id=src.id)
    known = lambda code: code in external or has(code)  # noqa: E731

    facets: dict[str, Facet] = {}
    for fid, raw in data["facets"].items():
        if raw["type"] not in FACET_TYPES:
            problems.append(f"facet {fid}: unknown type {raw['type']}")
        values = list(raw.get("values", []))
        if raw["type"] == "levels":
            values = LEVELS
        elif raw["type"] == "interspaces":
            values = INTERSPACES
        facets[fid] = Facet(
            id=fid, type=raw["type"], values=values, absent=raw.get("absent", "unknown"),
            question=raw.get("question", ""), instruction=" ".join(str(raw.get("instruction", "")).split()), cues={str(k): v for k, v in (raw.get("cues") or {}).items()},
            statements={("yes" if k else "no") if isinstance(k, bool) else str(k): " ".join(str(v).split())   # YAML reads yes/no as booleans
                        for k, v in (raw.get("statements") or {}).items()},
            unit=raw.get("unit"), derive_check=raw.get("derive_check"),
            derive_any_of=[_cond(c) for c in (raw.get("derive") or {}).get("any_of", [])],
            source=raw.get("source"),
        )
    for f in facets.values():
        allowed = {"yes", "no"} if f.type == "bool" else set(f.values) if f.type == "enum" else set()
        for value in f.statements:
            if value not in allowed:
                problems.append(f"facet {f.id}: statement for unknown value {value}")
        for c in f.derive_any_of:
            if c.facet not in facets:
                problems.append(f"facet {f.id}: derives from unknown facet {c.facet}")
            else:
                _check_value(facets[c.facet], c.op, c.value, problems, f"facet {f.id}")

    domains: dict[str, Domain] = {}
    for d in data["domains"]:
        if d["id"] in domains:
            problems.append(f"domain {d['id']} defined twice")
        domains[d["id"]] = Domain(d["id"], d["label"], " ".join(d["describe"].split()))
    for c in data["concepts"]:
        if not c.get("domain"):
            problems.append(f"concept {c['id']}: no domain")
        elif c["domain"] not in domains:
            problems.append(f"concept {c['id']}: unknown domain {c['domain']}")
    concepts = {c["id"]: Concept(c["id"], c["label"], " ".join(c["describe"].split()), list(c.get("families", [])),
                               c.get("domain", ""), bool(c.get("surgeon_service", True)), list(c.get("detect", [])))
                for c in data["concepts"]}

    families: dict[str, Family] = {}
    for fam_id, raw in data["families"].items():
        members: dict[str, dict[str, Req]] = {}
        for code, reqs in raw["members"].items():
            code = str(code)
            if not known(code):
                problems.append(f"family {fam_id}: code {code} is not in external_codes.yaml")
            members[code] = {}
            for fid, value in (reqs or {}).items():
                if fid not in facets:
                    problems.append(f"family {fam_id} / {code}: unknown facet {fid}")
                    continue
                req = _req(value)
                _check_value(facets[fid], req.op, req.value, problems, f"family {fam_id} / {code}")
                members[code][fid] = req
        not_reported = []
        for nr in raw.get("not_reported_when", []):
            if nr.get("facet") not in facets:
                problems.append(f"family {fam_id}: not_reported_when names unknown facet {nr.get('facet')}")
                continue
            _check_value(facets[nr["facet"]], "eq", nr["value"], problems, f"family {fam_id} not_reported_when")
            if not nr.get("reason"):
                problems.append(f"family {fam_id}: not_reported_when needs a reason")
            not_reported.append({"facet": nr["facet"], "value": nr["value"], "reason": nr.get("reason", "")})
        fam = Family(fam_id, raw["concept"], raw.get("label", fam_id), members, not_reported)
        families[fam_id] = fam
        if fam.concept not in concepts:
            problems.append(f"family {fam_id}: unknown concept {fam.concept}")
        elif fam_id not in concepts[fam.concept].families:
            problems.append(f"family {fam_id}: concept {fam.concept} does not list it")
        codes = list(members)
        for i, a in enumerate(codes):
            for b in codes[i + 1:]:
                shared = set(members[a]) & set(members[b])
                if all(_compatible(members[a][f], members[b][f]) for f in shared):
                    problems.append(f"family {fam_id}: {a} and {b} can be satisfied by the same facts")
    for c in concepts.values():
        for fam_id in c.families:
            if fam_id not in families:
                problems.append(f"concept {c.id}: unknown family {fam_id}")

    rules: list[Rule] = []
    for raw in data["rules"]:
        rid = raw["id"]
        if raw["type"] not in RULE_TYPES:
            problems.append(f"rule {rid}: unknown type {raw['type']}")
        code = str(raw["code"])
        if not known(code):
            problems.append(f"rule {rid}: code {code} is not in external_codes.yaml")
        primaries = [str(p) for p in raw.get("primaries", [])]
        for p in primaries:
            if not known(p):
                problems.append(f"rule {rid}: primary {p} is not in external_codes.yaml")
        when = _cond(raw["when"]) if raw.get("when") else None
        if when:
            if when.facet not in facets:
                problems.append(f"rule {rid}: unknown facet {when.facet}")
            else:
                _check_value(facets[when.facet], when.op, when.value, problems, f"rule {rid}")
        if raw["type"] == "implied_by" and (when is None or when.op != "is"):
            problems.append(f"rule {rid}: implied_by needs a when condition (facet is value) that fixes the implied step")
        if raw.get("facet") and raw["facet"] not in facets:
            problems.append(f"rule {rid}: unknown facet {raw['facet']}")
        minus = raw.get("minus", 1)
        if raw["type"] == "counts":
            if facets.get(raw.get("facet")) and facets[raw["facet"]].type not in ("levels", "interspaces", "count"):
                problems.append(f"rule {rid}: counts needs a levels, interspaces or count facet")
            if isinstance(minus, str) and (minus not in facets or facets[minus].type != "count"):
                problems.append(f"rule {rid}: minus must be a number or a count facet")
            if not isinstance(raw.get("per", 1), int) or raw.get("per", 1) < 1:
                problems.append(f"rule {rid}: per must be a whole number of at least 1")
        src = _source(raw["source"], guideline, problems, f"rule {rid}")
        if src is None:
            continue
        sources[src.id] = src
        rules.append(Rule(rid, raw["type"], code, src, primaries, bool(raw.get("any_primary")),
                          raw.get("facet"), raw.get("max"), when, raw.get("reason", ""), minus, raw.get("per", 1)))

    for f in facets.values():
        if f.source:
            src = _source(f.source, guideline, problems, f"facet {f.id}")
            if src:
                sources[src.id] = src
                f.source_id = src.id
    for fam in families.values():
        for code in fam.members:
            if has(code):
                src = guideline.descriptor(code)
                sources[src.id] = src

    if problems:
        raise CurationError(problems)
    return Curated(domains, concepts, facets, families, rules, sources, external)
