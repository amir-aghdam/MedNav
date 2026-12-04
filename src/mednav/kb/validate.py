"""Build-time checks of the guideline graph.

Every family is checked by enumerating the complete assignments of its discriminating facets (each facet's
domain, or for numeric facets the thresholds the family's conditions use, see executor._probes):
- mutual exclusion: no complete assignment satisfies two codes of the family;
- reachability: every code is satisfied by some complete assignment;
assignments that satisfy no code are counted as uncovered inputs (a finding, not an error).
Across families:
- add-on admissibility: every add-on code has at least one admissible primary that the graph can produce
  and that neither an excluded_by rule of the add-on nor an NCCI indicator-0 pair always removes;
- well-formedness: every code, facet and value a family or rule refers to exists, and count rules count a
  count, levels or interspaces facet.
"""
from __future__ import annotations

import itertools
from typing import Any

from mednav.core.executor import _probes
from mednav.core.facts import Fact
from mednav.core.logic import Tri, code_status, leaves
from mednav.kb.pack import Cond, Pack

MAX_ASSIGNMENTS = 200_000


def _family_facets(pack: Pack, fam_id: str) -> dict[str, list[Cond]]:
    conds: dict[str, list[Cond]] = {}
    for reqs in pack.families[fam_id].members.values():
        for cond in reqs.values():
            spec = pack.facets[cond.facet]
            inner = spec.derive_any_of if spec.type == "derived" else [cond]
            for c in inner:
                for leaf in leaves(c, pack):
                    conds.setdefault(leaf, [])
                    if c.facet == leaf:
                        conds[leaf].append(c)
    return conds


def _check_family(pack: Pack, fam_id: str, problems: list[str]) -> int:
    members = pack.families[fam_id].members
    facets = _family_facets(pack, fam_id)
    names = sorted(facets)
    domains = [_probes(pack.facets[f], facets[f]) for f in names]
    size = 1
    for d in domains:
        size *= max(len(d), 1)
    if size > MAX_ASSIGNMENTS:
        problems.append(f"family {fam_id}: {size} assignments exceed the check limit {MAX_ASSIGNMENTS}")
        return 0
    reached: set[str] = set()
    overlaps: set[tuple[str, str]] = set()
    uncovered = 0
    for values in itertools.product(*domains) if names else [()]:
        facts = {f: Fact(f, v, "answer") for f, v in zip(names, values)}
        status = code_status(pack, fam_id, facts)
        if any(s is Tri.U for s in status.values()):
            problems.append(f"family {fam_id}: a complete assignment leaves a code open ({dict(zip(names, values))})")
            break
        sat = sorted(c for c, s in status.items() if s is Tri.T)
        reached |= set(sat)
        uncovered += not sat
        overlaps |= set(itertools.combinations(sat, 2))
    for a, b in sorted(overlaps):
        problems.append(f"family {fam_id}: {a} and {b} are both satisfied by one assignment (mutual exclusion)")
    for code in sorted(set(members) - reached):
        problems.append(f"family {fam_id}: {code} is unreachable")
    return uncovered


def _well_formed(pack: Pack, problems: list[str]) -> None:
    for fam in pack.families.values():
        for code, reqs in fam.members.items():
            if code not in pack.codes:
                problems.append(f"family {fam.id}: unknown code {code}")
            for cond in reqs.values():
                spec = pack.facets.get(cond.facet)
                if spec is None:
                    problems.append(f"family {fam.id} / {code}: unknown facet {cond.facet}")
                elif spec.type == "enum":
                    wanted = cond.value if cond.op == "in" else [cond.value]
                    for v in wanted:
                        if v not in spec.values:
                            problems.append(f"family {fam.id} / {code}: {v!r} is not a value of {cond.facet}")
    for rule in pack.rules:
        for code in [rule.code, *rule.primaries]:
            if code not in pack.codes:
                problems.append(f"rule {rule.id}: unknown code {code}")
        if rule.type == "counts" and (rule.facet not in pack.facets
                                      or pack.facets[rule.facet].type not in ("count", "levels", "interspaces")):
            problems.append(f"rule {rule.id}: counts must count a count, levels or interspaces facet")


def _admissible(pack: Pack, problems: list[str]) -> None:
    producible = {c for f in pack.families.values() for c in f.members} | \
                 {r.code for r in pack.rules if r.type == "counts"}
    ncci = next(iter(pack.ncci.values()), {}) if pack.ncci else {}

    def pair_zero(a: str, b: str) -> bool:
        return any(ncci.get(x, {}).get(y, (None,))[0] == 0 for x, y in ((a, b), (b, a)))

    for rule in pack.rules:
        if rule.type != "addon_of" or rule.code not in producible:
            continue
        if rule.any_primary:
            if not any(not pack.codes[c].is_addon for c in producible if c in pack.codes):
                problems.append(f"add-on {rule.code}: no admissible primary can be produced")
            continue
        removed_by = {p for r in pack.rules if r.type == "excluded_by" and r.code == rule.code for p in r.primaries}
        ok = [p for p in rule.primaries if p in producible and p not in removed_by and not pair_zero(p, rule.code)]
        if not ok:
            problems.append(f"add-on {rule.code}: no admissible primary the graph can produce ({rule.id})")


def validate(pack: Pack) -> dict[str, Any]:
    problems: list[str] = []
    _well_formed(pack, problems)
    uncovered = {}
    for fam_id in sorted(pack.families):
        n = _check_family(pack, fam_id, problems)
        if n:
            uncovered[fam_id] = n
    _admissible(pack, problems)
    return {"families_checked": len(pack.families), "problems": problems, "uncovered_assignments": uncovered}
