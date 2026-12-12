"""Coverage check before the agent may finish (requirement R4, completeness).

An operative-action sentence is a sentence containing one of ACTION_VERBS (negated ones included: the
agent must still look at them and decide). It is covered when an accepted quote (procedure or fact)
overlaps it, or when the agent declared one of its quotes outside the guideline.
"""
from __future__ import annotations

import re

from mednav.core.evidence import locate

ACTION_VERBS = frozenset("""
incised placed inserted catheterized selected injected performed removed resected drilled clipped coiled
embolized deployed advanced punctured evacuated implanted fused decompressed excised ligated stimulated
mapped biopsied drained aspirated reconstructed repaired grafted cauterized coagulated occluded stented
ablated sectioned transected released explanted replaced revised tunneled anastomosed
""".split())
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
_WORD = re.compile(r"[a-z]+")


def action_sentences(note: str) -> list[tuple[int, int]]:
    out = []
    for m in _SENTENCE.finditer(note):
        if set(_WORD.findall(m.group().lower())) & ACTION_VERBS:
            start = m.start() + len(m.group()) - len(m.group().lstrip())
            out.append((start, m.end()))
    return out


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def uncovered(note: str, accepted_spans: list[tuple[int, int]], outside: list[str]) -> list[str]:
    spans = list(accepted_spans) + [s for q in outside if (s := locate(note, q)) is not None]
    return [note[a:b] for a, b in action_sentences(note) if not any(_overlaps((a, b), s) for s in spans)]
