"""Facts submitted about a note, and the procedures they describe.

A Fact is one facet value for one procedure instance. Its origin says where it came from:
  quote           the agent submitted it with a quote that the verifier located in the note
  answer          the surgeon supplied it in answer to a question
  default         the executor filled it from a closed facet's silence policy (never stored by the agent)
  not_documented  the agent reported that the note does not state it (treated as silence)
  rule            the executor fixed it on a step that an implied_by rule added (for example the purpose
                  of the vascular-access guidance of a transcatheter procedure); never decides a code alone
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Origin = Literal["quote", "answer", "default", "not_documented", "rule"]
Status = Literal["performed", "aborted", "planned", "other_surgeon", "not_performed"]  # not_performed: the surgeon denied it


@dataclass
class Fact:
    facet: str
    value: Any
    origin: Origin
    quote: str | None = None
    span: tuple[int, int] | None = None
    partial: bool = False          # the quote supports only part of the value


@dataclass
class Procedure:
    pid: str
    concept: str
    status: Status
    quote: str
    span: tuple[int, int] | None = None
    facts: dict[str, Fact] = field(default_factory=dict)
