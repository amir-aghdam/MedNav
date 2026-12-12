"""The knowledge graph, built with networkx from a graph folder (see kb/demo).

One typed MultiDiGraph holding codes, the curated vocabulary (domains, concepts, facets, families with decision
tables, rules) and the source behind each element. The runtime pack is compiled from it (pack.py), and it can be
exported as node-link JSON for Gephi, Neo4j (via APOC) or networkx.

Node ids and types (attribute `type`):
  code:<code>            Code        descriptor, is_addon, chapter, MUE, clinical summary
  family:<id>            Family      family with a decision table
  domain:<id>            Domain
  concept:<id>           Concept
  facet:<id>             Facet
  value:<facet>=<value>  FacetValue
  rule:<id>              Rule
  source:<id>            Source      the text an element is drawn from
  policy:<id>            Policy      the code-pair edit set in force

Edge keys (attribute `type`):
  MEMBER_OF          code -> family                (carries `requires`)
  IMPLEMENTS         family -> concept
  IN_DOMAIN          concept -> domain
  DISCRIMINATES_ON   family -> facet
  REQUIRES           code -> facet value           (op, value)
  HAS_VALUE          facet -> facet value
  ADDON_OF           add-on code -> primary code   (rule id)
  COUNTS             code -> facet                 (rule id)
  NCCI_PTP           column 1 code -> column 2 code (indicator, policy, src)
  APPLIES_TO         rule -> code
  CITES              code / rule / facet -> source
"""
from __future__ import annotations

from typing import Any, Mapping

import networkx as nx

from mednav.kb.curated import Curated

POLICY = "medicare_practitioner_ncci_v32.0"


def new_graph(**attrs: Any) -> nx.MultiDiGraph:
    """An empty graph with the code-pair edit policy node."""
    g = nx.MultiDiGraph(name="mednav-guideline-graph", **attrs)
    g.add_node(f"policy:{POLICY}", type="Policy", payer="Medicare", claim_type="practitioner",
               edit_set="NCCI PTP", version="32.0", source="Medicare NCCI procedure-to-procedure edits")
    return g


def add_codes(g: nx.MultiDiGraph, curated: Curated, pfs: Mapping[str, Any] | None = None) -> None:
    """Codes described in the graph folder (external_codes.yaml); fee-schedule rows, when given, set status,
    global period and work RVU."""
    for x in curated.external.values():
        cms = pfs.get(x.code) if pfs else None
        g.add_node(
            f"code:{x.code}", type="Code", code=x.code, in_book=False, external=True, descriptor=x.descriptor,
            is_addon=x.is_addon, chapter=x.chapter, pages=x.pages,
            status=cms.status if cms else None, status_book=None,
            global_period=cms.global_period if cms else None, pc_tc=cms.pc_tc if cms else None, mue=x.mue,
            work_rvu=cms.work_rvu if cms else None, validated_by_cms=bool(cms), clinical=x.clinical,
            tips=[], advice="", ncci_residue=None,
        )
        src = curated.sources[x.source_id]
        g.add_node(f"source:{src.id}", type="Source", kind=src.kind, page=x.pages[0], bbox=None, section="descriptor",
                   code=x.code, text=src.text, status=src.status)
        g.add_edge(f"code:{x.code}", f"source:{src.id}", type="CITES", role="descriptor")



def add_vocabulary(g: nx.MultiDiGraph, curated: Curated) -> None:
    """Domains, concepts, facets, families with their decision tables, rules, and their sources."""
    for src in curated.sources.values():
        node = f"source:{src.id}"
        if node not in g:
            g.add_node(node, type="Source", kind=src.kind, page=src.page, bbox=list(src.bbox) if src.bbox else None,
                       section=src.section, code=src.code, text=src.text, status=src.status)
    for f in curated.facets.values():
        g.add_node(f"facet:{f.id}", type="Facet", statements=dict(f.statements), facet_type=f.type, absent=f.absent, question=f.question,
                   instruction=f.instruction,
                   unit=f.unit, cues=f.cues, derive_check=f.derive_check,
                   derive_any_of=[vars(c) for c in f.derive_any_of])
        for v in f.values:
            g.add_node(f"value:{f.id}={v}", type="FacetValue", facet=f.id, value=v)
            g.add_edge(f"facet:{f.id}", f"value:{f.id}={v}", type="HAS_VALUE")
        if f.source_id:
            g.add_edge(f"facet:{f.id}", f"source:{f.source_id}", type="CITES", role="definition")
    for dom in curated.domains.values():
        g.add_node(f"domain:{dom.id}", type="Domain", label=dom.label, describe=dom.describe)
    for c in curated.concepts.values():
        g.add_node(f"concept:{c.id}", type="Concept", label=c.label, describe=c.describe,
                   surgeon_service=c.surgeon_service, detect=c.detect)
        g.add_edge(f"concept:{c.id}", f"domain:{c.domain}", type="IN_DOMAIN")
    for fam in curated.families.values():
        g.add_node(f"family:{fam.id}", type="Family", label=fam.label, not_reported=list(fam.not_reported))
        g.add_edge(f"family:{fam.id}", f"concept:{fam.concept}", type="IMPLEMENTS")
        facets = sorted({f for reqs in fam.members.values() for f in reqs})
        for order, fid in enumerate(facets):
            g.add_edge(f"family:{fam.id}", f"facet:{fid}", type="DISCRIMINATES_ON", order=order)
        for code, reqs in fam.members.items():
            g.add_edge(f"code:{code}", f"family:{fam.id}", type="MEMBER_OF",
                       requires={fid: [r.op, r.value] for fid, r in reqs.items()})
            for fid, r in reqs.items():
                target = f"value:{fid}={r.value}" if f"value:{fid}={r.value}" in g else f"facet:{fid}"
                g.add_edge(f"code:{code}", target, type="REQUIRES", facet=fid, op=r.op, value=r.value)
    for rule in curated.rules:
        rnode = f"rule:{rule.id}"
        g.add_node(rnode, type="Rule", rule_type=rule.type, code=rule.code, primaries=rule.primaries,
                   any_primary=rule.any_primary, facet=rule.facet, max=rule.max,
                   when=vars(rule.when) if rule.when else None, reason=rule.reason, source=rule.source.id,
                   minus=rule.minus, per=rule.per)
        g.add_edge(rnode, f"code:{rule.code}", type="APPLIES_TO")
        g.add_edge(rnode, f"source:{rule.source.id}", type="CITES", role="rule")
        if rule.type == "addon_of":
            for p in rule.primaries:
                g.add_edge(f"code:{rule.code}", f"code:{p}", type="ADDON_OF", rule=rule.id)
        if rule.type == "counts" and rule.facet:
            g.add_edge(f"code:{rule.code}", f"facet:{rule.facet}", type="COUNTS", rule=rule.id)
            if isinstance(rule.minus, str):
                g.add_edge(f"code:{rule.code}", f"facet:{rule.minus}", type="COUNTS", rule=rule.id, role="minus")


def curated_graph(curated: Curated) -> nx.MultiDiGraph:
    """The whole graph from a graph folder alone."""
    g = new_graph()
    add_codes(g, curated)
    add_vocabulary(g, curated)
    return g


def summary(g: nx.MultiDiGraph) -> dict:
    nodes: dict[str, int] = {}
    edges: dict[str, int] = {}
    for _, data in g.nodes(data=True):
        nodes[data.get("type", "?")] = nodes.get(data.get("type", "?"), 0) + 1
    for _, _, data in g.edges(data=True):
        edges[data.get("type", "?")] = edges.get(data.get("type", "?"), 0) + 1
    return {"nodes": dict(sorted(nodes.items())), "edges": dict(sorted(edges.items()))}
