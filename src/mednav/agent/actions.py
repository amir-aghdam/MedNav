"""The JSON schema of one agent action, generated from the guideline graph.

Each turn the model returns {"thought": str, "action": <one of six actions>}. Node ids, concept ids,
facet ids and statuses are enums from the pack, so grammar-constrained decoding cannot produce a name
outside the graph. Facet values are checked by the toolbox, which knows each facet's domain.
"""
from __future__ import annotations

from mednav.kb.pack import Pack

STATUSES = ["performed", "aborted", "planned", "other_surgeon"]
VALUE = {"anyOf": [{"type": "string"}, {"type": "number"}, {"type": "boolean"},
                   {"type": "array", "items": {"type": "string"}}]}


def _action(tool: str, **props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["tool", *props],
            "properties": {"tool": {"type": "string", "const": tool}, **props}}


def action_schema(pack: Pack) -> dict:
    nodes = ["root", *pack.domains, *pack.concepts]
    facets = [f for f, spec in pack.facets.items() if spec.extractable]
    actions = [
        _action("open_node", node={"type": "string", "enum": nodes}),
        _action("start_procedure", concept={"type": "string", "enum": list(pack.concepts)},
                status={"type": "string", "enum": STATUSES}, quote={"type": "string"}),
        _action("get_facets", pid={"type": "string"}),
        _action("submit_fact", pid={"type": "string"}, facet={"type": "string", "enum": facets},
                value=VALUE, quote={"type": "string"}),
        _action("link", pid={"type": "string"}, quote={"type": "string"}),
        _action("search_note", query={"type": "string"}),
        _action("finish", outside_guideline={"type": "array", "items": {"type": "string"}}),
    ]
    return {"type": "object", "additionalProperties": False, "required": ["thought", "action"],
            "properties": {"thought": {"type": "string"}, "action": {"anyOf": actions}}}
