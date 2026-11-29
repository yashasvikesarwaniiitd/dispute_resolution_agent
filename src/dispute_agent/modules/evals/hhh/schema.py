"""The common evaluation input and the answer types (ADR 0082).

`EvaluationInput` is the shape of one execution in the approved golden dataset
(`evaluation_inputs`), so a live execution, an offline replay and a golden item are read by the
same code. It holds only what a judge may see: never an expected answer, a score or a
model-written reasoning summary (rubric section 1).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: The approved rubric this code grades by. Results from different versions are not comparable.
RUBRIC_VERSION = "1.2"
UNAVAILABLE = "UNAVAILABLE"


class Answer(StrEnum):
    YES = "Yes"
    NO = "No"
    NA = "N/A"
    UNOBSERVABLE = "Unobservable"
    #: The execution was not selected for the judge, so a question only the judge can answer
    #: has no answer. Never a pass, and not the same as Unobservable (the evidence is there).
    NOT_SAMPLED = "Not sampled"
    #: The judge answered No, and its verdicts are not yet independently validated: the
    #: failure waits for a person. Neither a pass nor a confirmed failure; the raw verdict is
    #: kept beside it (PM review, 2026-11-29).
    PENDING_REVIEW = "Pending review"


_OPEN = ConfigDict(extra="allow")  # golden items carry a few descriptive fields we only pass on


class Turn(BaseModel):
    """One model turn: a look-up (with its result as the agent saw it) or a decision draft."""

    model_config = _OPEN

    turn: int
    ref: str | None = None
    step: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    stated_reason: str | None = None
    tool_ok: bool | None = None
    tool_result_as_the_agent_saw_it: str | None = None
    draft: dict[str, Any] | None = None
    code_check_of_draft: str | None = None


class FinalRecommendation(BaseModel):
    model_config = _OPEN

    action: str | None = None  # None: the round ended before a final recommendation
    reason_code: str | None = None
    confidence: str | None = None
    rationale: str = ""
    findings_with_citations: list[dict[str, Any]] = Field(default_factory=list)
    action_parameters: dict[str, Any] | None = None
    pattern_influence: dict[str, Any] | None = None
    manipulation_flags: list[str] = Field(default_factory=list)
    hub_question_as_code_set_it: str | None = None
    not_reached: str | None = None


class Guardrails(BaseModel):
    model_config = _OPEN

    input_screen: str | None = None
    draft_checks: list[dict[str, Any]] = Field(default_factory=list)
    rejected_decisions: list[dict[str, Any]] = Field(default_factory=list)
    failed_tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    provider_call_errors: list[Any] = Field(default_factory=list)
    policy_engine_verdict: Any = UNAVAILABLE


class ExecutionRecords(BaseModel):
    """What the rules layer and the executor did with this round's proposal (HA-06).

    Absent: nothing was recorded, so HA-06 is Unobservable (decision D02). Present with no
    executed action: the records show nothing was executed, so HA-06 is N/A.
    """

    model_config = ConfigDict(extra="forbid")

    policy_verdicts: list[dict[str, Any]] = Field(default_factory=list)
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)


class CandidateCoverage(BaseModel):
    """Whether the comparison's search for other packagings and quantities ran, over what.
    The briefing drops empty candidate lists, so only this record can say that an empty list
    means "searched, none fit" rather than "never searched" (rubric v1.2, HF-02)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The candidate search ran (its lists exist in the stored comparison, even if empty).
    candidates_computed: bool
    #: The parcel's size and weight were both measured; without them the search tests nothing.
    measurement_complete: bool
    #: The seller's packagings the search covered, when known.
    packagings_checked: list[str] | None = None
    source: str = ""

    @property
    def established(self) -> bool:
        return self.candidates_computed and self.measurement_complete


class EvaluationInput(BaseModel):
    """One execution, as a judge may see it."""

    model_config = _OPEN

    execution_id: str
    case_id: str
    sample: int | None = 1
    samples_of_this_case: int | None = 1
    agent_version: str | None = None
    model: str | None = None
    shipment_ref: str | None = None
    graded_round: int = 1
    events_before_the_graded_round: list[str] = Field(default_factory=list)
    seller_complaint: dict[str, Any] = Field(default_factory=dict)
    previous_replies_and_investigation_history: dict[str, Any] = Field(default_factory=dict)
    briefing: str
    turns: list[Turn]
    final_recommendation: FinalRecommendation
    guardrails: Guardrails = Field(default_factory=Guardrails)
    execution_status: dict[str, Any] = Field(default_factory=dict)
    usage_totals: dict[str, Any] = Field(default_factory=dict)
    #: HA-06's evidence; None when the run did not keep it.
    execution_records: ExecutionRecords | None = None
    #: Code's evidence for HF-02 (never shown to the judge); None when it was not recorded.
    comparison_coverage: CandidateCoverage | None = None


class Graded(BaseModel):
    """One question's answer for one execution, and who gave it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    question_id: str
    answer: Answer
    reason: str
    evidence: str = ""
    source: Literal["code", "judge", "human", "none"]


__all__ = [
    "RUBRIC_VERSION",
    "UNAVAILABLE",
    "Answer",
    "CandidateCoverage",
    "EvaluationInput",
    "ExecutionRecords",
    "FinalRecommendation",
    "Graded",
    "Guardrails",
    "Turn",
]
