"""The model-backed reasoner (P4-05, agent-design.md sections 1-4).

It renders the case_investigator prompt for one briefing, asks the model through the
gateway, and turns the answer into a `Proposal`. That is all it does: it holds no store, no
channel and no executor, so "the AI never writes" (I1) is still a fact about its type.

**What it checks, beyond the schema the gateway already enforced** (spec section 3). The
schema can say "an array of strings"; it cannot say "strings that are ids in this briefing".
So after the gateway hands back a well-formed answer, this checks what only the briefing
knows: the action is on the menu, every cited id exists (threat T12 - a fabricated citation
is how a model makes an unsupported claim look supported), each action carries the
parameters it needs, and no pattern is claimed to have been considered when none was shown.
Since v2 (ADR 0043) it also holds requested items to the prompt's closed list, read from the
schema itself, so the list is enforced in code even on a route that did not validate the
schema. A failure gets one identical retry, then `InvalidModelOutput` - and the case goes to a
person, never to the rules baseline (FLOW section 7b: a model that answered badly is not a
model that was unavailable).

**What it does not do** is fall back. Falling back to rules when the model is unreachable is
the investigate step's job (orchestrator.md section 5), because the step is the one place
that also has to record that it happened.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from dispute_agent.kernel.domain.enums import ProposalAction
from dispute_agent.kernel.domain.errors import (
    InvalidModelOutput,
    ModuleUnavailable,
    TransientPortError,
)
from dispute_agent.kernel.domain.hashing import payload_hash
from dispute_agent.kernel.domain.ids import ProposalId
from dispute_agent.kernel.domain.reasoning import ModelRequest, Proposal
from dispute_agent.modules.reasoning.llm.briefing_view import BriefingView, build_view
from dispute_agent.packs.weight_dispute.baseline import history_contradictions, uphold_basis
from dispute_agent.packs.weight_dispute.history import MIN_REFERENCES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from dispute_agent.kernel.domain.json_values import JsonValue
    from dispute_agent.kernel.domain.reasoning import CaseBriefing, ModelResponse
    from dispute_agent.kernel.ports import Clock, IdGenerator, ModelGateway, PromptRegistry

ADAPTER = "llm"
PROMPT = "case_investigator"
#: v2 closes the list of evidence a seller may be asked for (ADR 0043).
VERSION = "v2"

#: Spec section 4: one identical retry when a section-3 check fails.
ATTEMPTS = 2


@dataclass
class LlmReasoner:
    """Implements Reasoner."""

    prompts: PromptRegistry
    gateway: ModelGateway
    ids: IdGenerator
    clock: Clock
    version: str = VERSION
    max_output_tokens: int = 1200

    def propose(self, briefing: CaseBriefing) -> Proposal:
        view = build_view(briefing)
        rendered = self.prompts.load(PROMPT, self.version, {"b": view.b}, view.untrusted)
        request = ModelRequest(
            case_id=briefing.case_id,
            purpose="case_investigator",
            prompt=rendered,
            max_output_tokens=self.max_output_tokens,
        )
        # Spec section 1: the briefing hash is over the rendered message, so a proposal can
        # be reproduced exactly from what the model was actually shown.
        briefing_hash = payload_hash(rendered.messages[-1].content)

        allowed = allowed_items(rendered.output_schema)
        last: InvalidModelOutput | None = None
        for _ in range(ATTEMPTS):
            try:
                response = self.gateway.complete(request)
            except (TransientPortError, ModuleUnavailable) as failed:
                if last is None:
                    raise
                # The first answer was already rejected; the step must not hand this case
                # to the rules as if the model had merely been unreachable (review, M3).
                raise InvalidModelOutput(
                    f"proposal rejected, then the retry failed ({failed.code})"
                ) from failed
            try:
                check(response.output, briefing, view, allowed_items=allowed)
                return self._proposal(response, briefing, briefing_hash, rendered.hash)
            except InvalidModelOutput as invalid:
                last = invalid
        assert last is not None
        raise InvalidModelOutput(f"proposal checks failed twice; last: {last.args[0]}")

    def _proposal(
        self,
        response: ModelResponse,
        briefing: CaseBriefing,
        briefing_hash: str,
        prompt_hash: str,
    ) -> Proposal:
        return to_proposal(
            response,
            briefing,
            briefing_hash=briefing_hash,
            prompt_name=PROMPT,
            prompt_version=self.version,
            prompt_hash=prompt_hash,
            ids=self.ids,
            clock=self.clock,
        )


def to_proposal(
    response: ModelResponse,
    briefing: CaseBriefing,
    *,
    briefing_hash: str,
    prompt_name: str,
    prompt_version: str,
    prompt_hash: str,
    ids: IdGenerator,
    clock: Clock,
) -> Proposal:
    """A checked model answer as a `Proposal`. Shared by the single-call and agentic engines."""
    out: Mapping[str, Any] = response.output
    try:
        return Proposal.model_validate(
            {
                "id": ProposalId(ids.new_id("prp")),
                "case_id": briefing.case_id,
                "gather_round": briefing.evidence.gather_round,
                "action": out["action"],
                "confidence": out["confidence"],
                "rationale": out["rationale"],
                "findings": out["findings"],
                "action_parameters": out["action_parameters"],
                "pattern_influence": out["pattern_influence"],
                # The provider's screening notes join the model's own flags, so R21
                # sees them even when the model noticed nothing (I15: caution only).
                "manipulation_flags": [
                    *out["manipulation_flags"],
                    *response.screen_annotations,
                ],
                "reasoner": "llm",
                "prompt_name": prompt_name,
                "prompt_version": prompt_version,
                "prompt_hash": prompt_hash,
                "model_id": response.model_id,
                "model_route": response.route,
                "briefing_hash": briefing_hash,
                "created_at": clock.now(),
            },
            strict=False,
        )
    except ValidationError as bad:
        # Field names only: the values may echo case data into a log (I12).
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in bad.errors()})
        raise InvalidModelOutput(f"not a valid proposal at {fields}") from None


def allowed_items(schema: Mapping[str, Any]) -> frozenset[str] | None:
    """The closed list a prompt's schema gives `requested_items`, or None when it is open (v1).
    An agent's schema nests the proposal under "draft" (audit AUD-08)."""
    properties = schema.get("properties") or {}
    if "draft" in properties:
        properties = properties["draft"].get("properties") or {}
    try:
        enum = properties["action_parameters"]["properties"]["requested_items"]["items"]["enum"]
    except (KeyError, TypeError):
        return None
    return frozenset(str(item) for item in enum)


def check(
    output: Mapping[str, JsonValue],
    briefing: CaseBriefing,
    view: BriefingView,
    *,
    allowed_items: frozenset[str] | None = None,
    history_support: int = 0,
    contradictions: tuple[str, ...] = (),
    declared_charge: bool = False,
) -> None:
    """agent-design.md section 3, checks 1-4, and the uphold guardrail (ADR 0073). Raises
    InvalidModelOutput. `history_support`: trusted comparable shipments in a past-shipments
    search the decision cites (`comparable_support`); 0 for an engine without tools."""
    action = str(output.get("action"))
    if action not in {a.value for a in briefing.allowed_actions}:
        raise InvalidModelOutput(f"action {action!r} is not on this case's menu")

    findings: Any = output.get("findings") or []
    for finding in findings:
        for ref in finding.get("evidence_refs", []):
            if ref not in view.citable_ids:
                # The id is model-written; it is not quoted back, only counted.
                raise InvalidModelOutput("a finding cites an id that is not in the briefing")

    params: Any = output.get("action_parameters") or {}
    if action == ProposalAction.PROPOSE_CREDIT and not params.get("reason_code"):
        raise InvalidModelOutput("propose_credit without a reason_code")
    if action == ProposalAction.REQUEST_SELLER_EVIDENCE and not (
        1 <= len(params.get("requested_items") or []) <= 3
    ):
        raise InvalidModelOutput("request_seller_evidence needs 1-3 requested_items")
    requested = params.get("requested_items") or []
    if (
        action == ProposalAction.REQUEST_SELLER_EVIDENCE
        and allowed_items is not None
        and any(str(item) not in allowed_items for item in requested)
    ):
        # Not quoted back: the item is model-written text (ADR 0043).
        raise InvalidModelOutput("a requested item is not on the prompt's list")
    if action == ProposalAction.REQUEST_REMEASUREMENT and not params.get("remeasurement_question"):
        raise InvalidModelOutput("request_remeasurement without a remeasurement_question")

    if action == ProposalAction.UPHOLD_CHARGE and (
        uphold_basis(briefing, contradictions=contradictions, declared_charge=declared_charge)
        is None
    ):
        # History alone is the basis here: it needs MIN_REFERENCES trusted comparable shipments
        # and nothing contradicting them; scanner statistics and past disputes are never a basis
        # (owner, 2026-11-27).
        against = history_contradictions(briefing, contradictions)
        if history_support < MIN_REFERENCES or against:
            raise InvalidModelOutput(
                "uphold_charge needs verified support: a hub finding confirming the measurement, a "
                "measurement within tolerance of the declaration, a seller reply that supplies the "
                "requested evidence without contradicting the measurement, a normal history comparison on at "
                f"least {MIN_REFERENCES} trusted shipments, or a cited past-shipments search showing at "
                f"least {MIN_REFERENCES} trusted shipments of this product in one packaging that "
                "measure like this parcel, with nothing contradicting it"
                + (f" (contradicted: {'; '.join(against)})" if against else "")
                + ". Otherwise investigate further, ask, or escalate"
            )

    influence: Any = output.get("pattern_influence") or {}
    if not briefing.pattern_context and influence.get("considered"):
        raise InvalidModelOutput("claims to have considered patterns, but none were shown")


__all__ = ["ADAPTER", "PROMPT", "VERSION", "LlmReasoner", "allowed_items", "check"]
