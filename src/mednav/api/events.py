"""The MedNav event stream contract.

Purpose: the single definition of every event an engine can emit during a run,
and the Envelope that the API wraps each event in before sending it as a
Server-Sent Event. The frontend's TypeScript types mirror this file; a parity
test on the frontend fails if the two drift.

Inputs: none (pure models).
Outputs: Event union, Envelope, PhaseId, Confidence, PHASE_LABELS.
Dependents: mednav.api.run (emits), mednav.api.app (wraps in Envelope and streams).


Design rules:
- Events are discriminated by the literal `type` field.
- Engines yield bare events. Sequence numbers and timestamps are added by the
  API layer in Envelope, so an engine never reasons about ordering.
- Adding an event type is additive: the frontend ignores types it does not
  know, so a richer engine can ship new events before the UI renders them.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field

PhaseId = Literal["reading", "procedures", "codes", "bundling", "summary"]
Confidence = Literal["high", "moderate", "low"]

PHASE_LABELS: dict[str, str] = {
    "reading": "Reading",
    "procedures": "Procedures",
    "codes": "Codes",
    "bundling": "Bundling",
    "summary": "Summary",
}

# CPT Category I (61510), Category II/III and PLA/MAAA (0275T, 0020M, 0206U), HCPCS Level II (C1826).
CODE_PATTERN = r"^(?:[0-9]{5}|[0-9]{4}[FMTU]|[A-Z][0-9]{4})$"
MODIFIER_PATTERN = r"^[A-Z0-9]{2}$"
Modifier = Annotated[str, Field(pattern=MODIFIER_PATTERN)]


class CodeLine(BaseModel):
    """A final reportable line: code, units, modifiers."""

    code: str = Field(pattern=CODE_PATTERN)
    units: int = Field(ge=1)
    modifiers: list[Modifier] = Field(default_factory=list)


class Usage(BaseModel):
    """Token usage reported by a model-backed engine."""

    input_tokens: int
    output_tokens: int


class RunStarted(BaseModel):
    """Opens a run. `notice` is a user-facing statement about how this run is
    being produced (for example, the preview engine replaying a sample that
    did not match the note); the UI shows it above the results when present."""

    type: Literal["run.started"] = "run.started"
    run_id: str
    engine: str
    model: str | None = None
    prompt_version: str | None = None
    note_length: int
    note_sha256: str
    notice: str | None = None


class PhaseStarted(BaseModel):
    type: Literal["phase.started"] = "phase.started"
    phase: PhaseId
    label: str


class ReasoningDelta(BaseModel):
    """A fragment of surgeon-readable narrative, appended to the current phase."""

    type: Literal["reasoning.delta"] = "reasoning.delta"
    phase: PhaseId
    text: str


class EvidenceFound(BaseModel):
    """A quote the engine relies on, located in the note when possible.

    `start` and `end` are Unicode code-point offsets into the note, end exclusive.
    `grounded` is False when the quote could not be found; the UI then shows the
    quote flagged rather than hiding it.
    """

    type: Literal["evidence.found"] = "evidence.found"
    evidence_id: str
    quote: str
    start: int | None = None
    end: int | None = None
    grounded: bool


class AnswerOption(BaseModel):
    """One value the surgeon can select for a question."""

    value: str
    label: str


class GraphNode(BaseModel):
    """One node of the guideline graph: root, domain, concept (a procedure), family (a decision table) or code."""

    id: str                      # "root", "domain:<id>", "concept:<id>", "family:<id>", "code:<code>"
    kind: Literal["root", "domain", "concept", "family", "code"]
    label: str
    parent: str | None = None
    detail: str | None = None    # a code's descriptor
    condition: str | None = None  # a code's deciding facet values within its family, in plain words


class GraphSnapshot(BaseModel):
    """The whole navigable graph, sent once after run.started so the interface can draw it."""

    type: Literal["graph.snapshot"] = "graph.snapshot"
    version: str
    nodes: list[GraphNode]


class NavigationStep(BaseModel):
    """One action of the model in the graph, streamed as it happens. `node` is the graph node it concerns."""

    type: Literal["navigation.step"] = "navigation.step"
    step: int = Field(ge=1)
    tool: str
    ok: bool
    node: str | None = None
    concept: str | None = None
    pid: str | None = None
    facet: str | None = None
    value: str | None = None
    thought: str = ""


class FactView(BaseModel):
    """A facet of a procedure as the surgeon can review or change it. `value` is in answer form (yes/no, a
    facet value, comma-joined levels, a number), null when unresolved."""

    facet: str
    label: str
    value: str | None = None
    origin: Literal["quote", "answer", "default", "rule", "derived"] | None = None
    evidence_id: str | None = None
    kind: Literal["choice", "multi", "number"]
    options: list[AnswerOption] = Field(default_factory=list)
    unit: str | None = None
    statements: dict[str, str] = Field(default_factory=dict)   # value -> clinical sentence for the addendum


class ProcedureFound(BaseModel):
    """A procedure the model recorded (or a step a rule implies), with its facts, after the surgeon's answers."""

    type: Literal["procedure.found"] = "procedure.found"
    pid: str
    concept: str
    label: str
    status: str
    evidence_id: str | None = None
    facts: list[FactView] = Field(default_factory=list)


class SourceRef(BaseModel):
    id: str
    label: str
    text: str = ""


class CodeProposed(BaseModel):
    type: Literal["code.proposed"] = "code.proposed"
    code: str = Field(pattern=CODE_PATTERN)
    descriptor: str
    units: int = Field(ge=1)
    modifiers: list[Modifier] = Field(default_factory=list)
    confidence: Confidence
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)
    pid: str | None = None                  # the procedure it was decided for
    concept: str | None = None              # its path in the graph: concept, then family
    family: str | None = None
    rules: list[str] = Field(default_factory=list)          # coding rules applied to it, in plain words
    sources: list[SourceRef] = Field(default_factory=list)  # guideline sources behind it


class CodeRejected(BaseModel):
    """A code the engine considered and did not report.

    kind (optional, added after iteration 1): "rule" when a coding rule
    removed it (NCCI, add-on eligibility, frequency), "sibling" when it lost
    to another member of the same code family. Engines that do not know
    leave it null and the interface shows the code with the rule-dropped ones.
    """

    type: Literal["code.rejected"] = "code.rejected"
    code: str = Field(pattern=CODE_PATTERN)
    descriptor: str
    reason: str
    kind: Literal["rule", "sibling"] | None = None


class QuestionRaised(BaseModel):
    """A question with a stable answer id and optional structured input."""

    type: Literal["question.raised"] = "question.raised"
    text: str
    id: str | None = None
    kind: Literal["choice", "multi", "number", "info"] = "info"   # multi: select one or more options
    options: list[AnswerOption] = Field(default_factory=list)
    unit: str | None = None
    codes: list[str] = Field(default_factory=list)
    deny_id: str | None = None   # answer id for "this procedure was not performed" (answer value "no")


class RunCompleted(BaseModel):
    type: Literal["run.completed"] = "run.completed"
    procedure_summary: str
    codes: list[CodeLine]
    duration_ms: int
    usage: Usage | None = None


class RunFailed(BaseModel):
    type: Literal["run.failed"] = "run.failed"
    error_class: Literal["transport", "model", "timeout", "cancelled", "internal"]
    message: str
    retryable: bool


Event = Annotated[
    Union[
        RunStarted,
        GraphSnapshot,
        NavigationStep,
        ProcedureFound,
        PhaseStarted,
        ReasoningDelta,
        EvidenceFound,
        CodeProposed,
        CodeRejected,
        QuestionRaised,
        RunCompleted,
        RunFailed,
    ],
    Field(discriminator="type"),
]


class Envelope(BaseModel):
    """What actually travels over the wire: a sequenced, timestamped event."""

    seq: int = Field(ge=1)
    at_ms: int = Field(ge=0)
    event: Event
