"""Silence resolution and Kleene three-valued evaluation.

A facet's silence policy is its `absent` field: "unknown" (open: unresolved when silent), False, or
{"value": v} (closed: the default value). Comparisons gt/ge/lt/le/between on a levels or interspaces
facet compare the number of levels named. A derived facet is the Kleene OR of its conditions.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Iterable

from mednav.core.facts import Fact
from mednav.kb.pack import Cond, FacetSpec, Pack


class Tri(str, Enum):
    T = "T"
    F = "F"
    U = "U"


def conj(values: Iterable[Tri]) -> Tri:
    out = Tri.T
    for v in values:
        if v is Tri.F:
            return Tri.F
        if v is Tri.U:
            out = Tri.U
    return out


def disj(values: Iterable[Tri]) -> Tri:
    out = Tri.F
    for v in values:
        if v is Tri.T:
            return Tri.T
        if v is Tri.U:
            out = Tri.U
    return out


def resolve_facet(spec: FacetSpec, fact: Fact | None) -> tuple[Any, str]:
    """(value, origin) after the silence policy; value None means unresolved."""
    if fact is not None and fact.origin in ("quote", "answer", "rule") and fact.value not in (None, []):
        return fact.value, fact.origin
    if spec.absent is False:
        return False, "default"
    if isinstance(spec.absent, dict) and "value" in spec.absent:
        return spec.absent["value"], "default"
    return None, "unresolved"


def _compare(op: str, actual: Any, target: Any) -> bool:
    if op in ("eq", "is"):
        return actual == target
    if op == "in":
        return actual in target
    a = float(len(actual)) if isinstance(actual, list) else float(actual)
    if op == "between":
        return float(target[0]) <= a <= float(target[1])
    t = float(target)
    return {"gt": a > t, "ge": a >= t, "lt": a < t, "le": a <= t}[op]


def atom(cond: Cond, value: Any) -> Tri:
    """[[x_f in rho]] for a resolved value, or U when the value is unresolved (None)."""
    if value is None:
        return Tri.U
    return Tri.T if _compare(cond.op, value, cond.value) else Tri.F


def evaluate(cond: Cond, facts: dict[str, Fact], pack: Pack) -> Tri:
    spec = pack.facets[cond.facet]
    if spec.type == "derived":
        inner = disj(evaluate(c, facts, pack) for c in spec.derive_any_of)
        if inner is Tri.U:
            return Tri.U
        return atom(cond, inner is Tri.T)
    value, _ = resolve_facet(spec, facts.get(cond.facet))
    return atom(cond, value)


def leaves(cond: Cond, pack: Pack) -> list[str]:
    """Extractable facets a condition depends on (through derived facets)."""
    spec = pack.facets[cond.facet]
    if spec.type == "derived":
        return list(dict.fromkeys(f for c in spec.derive_any_of for f in leaves(c, pack)))
    return [cond.facet]


def code_status(pack: Pack, family_id: str, facts: dict[str, Fact]) -> dict[str, Tri]:
    """Satisfied (T), excluded (F) or open (U) for every member of a family."""
    return {code: conj(evaluate(c, facts, pack) for c in reqs.values())
            for code, reqs in pack.families[family_id].members.items()}
