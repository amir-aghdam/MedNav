"""The runtime knowledge pack, compiled from the graph.

Purpose: a frozen, JSON-serializable snapshot of exactly what the engine needs,
with lookup indices, loaded once at startup. The graph (graph.py) is the model
of record; nothing in the pack exists that is not in the graph.
Inputs: networkx graph (from_graph) or pack.json (load). Outputs: Pack.
Dependents: core, agent, api, compile.py.

`version` is a hash of the pack content, stamped on every run so any result can
be traced to the exact knowledge it was computed from.
"""
from __future__ import annotations

import hashlib
import json
from functools import cached_property
from pathlib import Path
from typing import Any

import networkx as nx
from pydantic import BaseModel, ConfigDict


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class CodeInfo(_Frozen):
    code: str
    descriptor: str
    is_addon: bool
    chapter: str | None
    status: str | None
    global_period: str | None
    mue: int | None
    work_rvu: float | None
    pages: list[int]
    descriptor_src: str | None
    clinical: str
    tips: list[str] = []


class Cond(_Frozen):
    facet: str
    op: str
    value: Any


class FacetSpec(_Frozen):
    id: str
    type: str
    values: list[str]
    absent: Any
    question: str
    instruction: str = ""
    unit: str | None = None
    cues: dict[str, list[str]] = {}
    statements: dict[str, str] = {}      # value -> clinical sentence for the surgeon's addendum
    derive_any_of: list[Cond] = []
    derive_check: str | None = None

    @property
    def extractable(self) -> bool:
        return self.type != "derived"


class DomainSpec(_Frozen):
    id: str
    label: str
    describe: str
    concepts: list[str]


class ConceptSpec(_Frozen):
    id: str
    label: str
    describe: str
    families: list[str]
    domain: str
    surgeon_service: bool = True
    detect: list[str] = []


class NotReported(_Frozen):
    facet: str
    value: Any
    reason: str


class FamilySpec(_Frozen):
    id: str
    concept: str
    label: str
    members: dict[str, dict[str, Cond]]  # code -> facet -> requirement (facet repeated in Cond)
    not_reported: list[NotReported] = []  # facet values meaning "performed, not separately reported"


class RuleSpec(_Frozen):
    id: str
    type: str
    code: str
    primaries: list[str] = []
    any_primary: bool = False
    facet: str | None = None
    max: int | None = None
    when: Cond | None = None
    reason: str = ""
    source: str
    minus: int | str = 1
    per: int = 1


class SourceSpec(_Frozen):
    id: str
    kind: str
    page: int | None = None
    bbox: list[int] | None = None
    section: str | None = None
    code: str | None = None
    text: str = ""
    status: str | None = None


class Pack(BaseModel):
    version: str = ""
    policy: str
    codes: dict[str, CodeInfo]
    facets: dict[str, FacetSpec]
    domains: dict[str, DomainSpec]
    concepts: dict[str, ConceptSpec]
    families: dict[str, FamilySpec]
    rules: list[RuleSpec]
    sources: dict[str, SourceSpec]
    ncci: dict[str, dict[str, dict[str, tuple[int, str | None]]]]  # policy -> col1 -> col2 -> (indicator, src)

    # ---- indices -------------------------------------------------------------
    @cached_property
    def family_of(self) -> dict[str, str]:
        return {code: f.id for f in self.families.values() for code in f.members}

    @cached_property
    def rules_by_code(self) -> dict[str, list[RuleSpec]]:
        out: dict[str, list[RuleSpec]] = {}
        for r in self.rules:
            out.setdefault(r.code, []).append(r)
        return out

    def rules_of(self, code: str, rule_type: str) -> list[RuleSpec]:
        return [r for r in self.rules_by_code.get(code, []) if r.type == rule_type]

    @cached_property
    def addons_by_family(self) -> dict[str, list[str]]:
        """Curated add-on codes whose allowed primaries include a member of the family.

        Only add-ons generated from the primary's facts (counted add-ons such as
        +63048) belong here. An add-on that is itself a family member (navigation,
        microscope, monitoring time) is its own procedure with its own facts."""
        out: dict[str, list[str]] = {}
        for r in self.rules:
            if r.type != "addon_of" or r.any_primary or r.code in self.family_of:
                continue
            for fam in {self.family_of[p] for p in r.primaries if p in self.family_of}:
                out.setdefault(fam, []).append(r.code)
        return {k: sorted(set(v)) for k, v in out.items()}

    def ncci_indicator(self, col1: str, col2: str, policy: str | None = None) -> tuple[int, str | None] | None:
        return self.ncci.get(policy or self.policy, {}).get(col1, {}).get(col2)

    # ---- persistence -----------------------------------------------------------
    def content_hash(self) -> str:
        body = self.model_dump(mode="json", exclude={"version"})
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]

    def save(self, path: Path) -> None:
        Path(path).write_text(self.model_dump_json())

    @classmethod
    def load(cls, path: Path) -> "Pack":
        return cls.model_validate_json(Path(path).read_text())


def _cond(d: dict) -> Cond:
    return Cond(facet=d["facet"], op=d["op"], value=d["value"])


def from_graph(g: nx.MultiDiGraph, policy: str) -> Pack:
    codes: dict[str, CodeInfo] = {}
    facets: dict[str, FacetSpec] = {}
    concepts: dict[str, ConceptSpec] = {}
    domains: dict[str, DomainSpec] = {}
    families: dict[str, dict] = {}
    rules: list[RuleSpec] = []
    sources: dict[str, SourceSpec] = {}
    ncci: dict[str, dict[str, tuple[int, str | None]]] = {}

    for node, d in g.nodes(data=True):
        t = d["type"]
        if t == "Code" and (d.get("in_book") or d.get("external")):
            desc_src = next((v.removeprefix("source:") for _, v, e in g.out_edges(node, data=True)
                             if e["type"] == "CITES" and e.get("role") == "descriptor"), None)
            codes[d["code"]] = CodeInfo(code=d["code"], descriptor=d["descriptor"], is_addon=d["is_addon"],
                                        chapter=d["chapter"], status=d["status"], global_period=d["global_period"],
                                        mue=d["mue"], work_rvu=d["work_rvu"], pages=d["pages"],
                                        descriptor_src=desc_src, clinical=d.get("clinical", ""),
                                        tips=list(d.get("tips") or []))
        elif t == "Facet":
            fid = node.removeprefix("facet:")
            values = [g.nodes[v]["value"] for _, v, e in g.out_edges(node, data=True) if e["type"] == "HAS_VALUE"]
            facets[fid] = FacetSpec(id=fid, type=d["facet_type"], values=values, absent=d["absent"],
                                    question=d["question"], instruction=d.get("instruction", ""), unit=d["unit"], cues=d["cues"],
                                    statements=d.get("statements", {}),
                                    derive_any_of=[_cond(c) for c in d["derive_any_of"]], derive_check=d["derive_check"])
        elif t == "Concept":
            cid = node.removeprefix("concept:")
            fams = sorted(u.removeprefix("family:") for u, _, e in g.in_edges(node, data=True) if e["type"] == "IMPLEMENTS")
            domain = next(v.removeprefix("domain:") for _, v, e in g.out_edges(node, data=True) if e["type"] == "IN_DOMAIN")
            concepts[cid] = ConceptSpec(id=cid, label=d["label"], describe=d["describe"], families=fams, domain=domain,
                                        surgeon_service=d.get("surgeon_service", True), detect=d.get("detect", []))
        elif t == "Domain":
            did = node.removeprefix("domain:")
            members = sorted(u.removeprefix("concept:") for u, _, e in g.in_edges(node, data=True) if e["type"] == "IN_DOMAIN")
            domains[did] = DomainSpec(id=did, label=d["label"], describe=d["describe"], concepts=members)
        elif t == "Family":
            fid = node.removeprefix("family:")
            concept = next(v.removeprefix("concept:") for _, v, e in g.out_edges(node, data=True) if e["type"] == "IMPLEMENTS")
            members = {}
            for u, _, e in g.in_edges(node, data=True):
                if e["type"] == "MEMBER_OF":
                    members[u.removeprefix("code:")] = {f: Cond(facet=f, op=op, value=v) for f, (op, v) in e["requires"].items()}
            families[fid] = {"id": fid, "concept": concept, "label": d["label"], "members": dict(sorted(members.items())),
                             "not_reported": [NotReported(**nr) for nr in d.get("not_reported", [])]}
        elif t == "Rule":
            rules.append(RuleSpec(id=node.removeprefix("rule:"), type=d["rule_type"], code=d["code"],
                                  primaries=d["primaries"], any_primary=d["any_primary"], facet=d["facet"],
                                  max=d["max"], when=_cond(d["when"]) if d["when"] else None,
                                  reason=d["reason"], source=d["source"], minus=d.get("minus", 1), per=d.get("per", 1)))
        elif t == "Source":
            sid = node.removeprefix("source:")
            sources[sid] = SourceSpec(id=sid, kind=d["kind"], page=d.get("page"), bbox=d.get("bbox"),
                                      section=d.get("section"), code=d.get("code"), text=d.get("text", ""),
                                      status=d.get("status"))

    for u, v, e in g.edges(data=True):
        if e["type"] == "NCCI_PTP" and e["policy"] == policy:
            ncci.setdefault(u.removeprefix("code:"), {})[v.removeprefix("code:")] = (e["indicator"], e["src"])

    pack = Pack(policy=policy, codes=dict(sorted(codes.items())), facets=dict(sorted(facets.items())),
                domains=dict(sorted(domains.items())), concepts=dict(sorted(concepts.items())),
                families={k: FamilySpec(**v) for k, v in sorted(families.items())},
                rules=sorted(rules, key=lambda r: r.id), sources=dict(sorted(sources.items())),
                ncci={policy: ncci})
    pack.version = pack.content_hash()
    return pack
