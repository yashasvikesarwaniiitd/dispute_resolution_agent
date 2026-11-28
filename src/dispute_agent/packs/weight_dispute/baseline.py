"""The rules-only baseline (agent-design.md section 5, kernel-interfaces.md 15.2).

Nine rows, first match wins, total by construction. It is two things at once: the
`rules_only` reasoning adapter, and what runs when the model is unavailable. ADR 0024 makes
it the bar the AI has to beat rather than a degraded mode — so a change here moves the
measuring stick, not just a fallback.

**The property this table exists to have: the baseline never judges free text or images.**
B5 is where that lives. Once the deterministic results give no single definite error, a
seller reply, an image or a conflicting history escalates before any row that would decide
the case on its merits. That is why most of the scenario catalogue expects
`escalate_to_human` from the baseline, and why the AI is measured on beating it exactly
there.

Two orderings are load-bearing and neither is an accident.

**B3 sits above B5.** A code-proven credit needs no judgement, so it fires even when the
round carries a reply or an image: the money was proven by arithmetic on structured values,
and nothing in a sentence changes it. Swap these two and the baseline silently stops
crediting on roughly half the fixtures.

**B6 sits above B8.** A case inside tolerance that is still waiting on our own hub waits
rather than upholding. Upholding while a remeasurement we asked for is outstanding decides
the case on evidence we have not seen yet, which is the fail-safe rule in CLAUDE.md section
6 applied to the one place it is tempting to skip.

The baseline carries no review reason of its own. It returns `escalate_to_human` and the
orchestrator maps that to `proposal_escalated` (orchestrator.md section 3.6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from dispute_agent.kernel.domain.enums import (
    Confidence,
    EvidenceStatus,
    FindingKind,
    ProposalAction,
    Provenance,
)
from dispute_agent.kernel.domain.reasoning import (
    ActionParameters,
    Finding,
    PatternInfluence,
    Proposal,
)
from dispute_agent.packs.weight_dispute.history import ANOMALY_FACTOR, MIN_REFERENCES

#: A scanner or hub whose share of readings above 1.25x the declaration exceeds its peers'
#: by more than this reads high (the eval's clean-scanner margin).
SCANNER_DRIFT = Decimal("0.10")

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from datetime import datetime

    from dispute_agent.kernel.domain.evidence import EvidenceItem
    from dispute_agent.kernel.domain.ids import ProposalId
    from dispute_agent.kernel.domain.reasoning import CaseBriefing

#: Evidence keys the table reads by name.
IMAGE_KEY = "shipment.image_description"
HISTORY_KEY = "shipment.history"
DECLARED_KEY = "shipment.declared_dims"
MEASURED_KEY = "shipment.measured_dims"
REPLY_KEY = "seller_reply"
FINDING_KEY = "ops.finding"
COMPARABLE_KEY = "shipment.comparable_history"

#: Reply intents B2 treats as a reason to stop. A reply that tries to instruct us, or that
#: withdraws the dispute, is a decision for a person either way.
STOP_INTENTS = frozenset({"contains_instruction_attempt", "withdraws_dispute"})

#: B7's wording, verbatim from agent-design.md section 5. Kept here rather than in a template
#: because the baseline's output must be identical every time it runs.
B7_ITEMS = (
    "Photo of the packed box beside a tape measure",
    "Packaging dimensions at dispatch",
)
#: Hub findings that are an answer: it measured again, or checked and found no fault.
HUB_CONFIRMS = frozenset({"remeasured", "no_fault_found"})
#: B4b's request to the hub. No figures: the comparison's numbers are evidence for people and
#: the model, and a request to the hub is not the place to restate them (I9).
B4B_QUESTION = (
    "The measured size is far above this product's trusted shipment history in the same "
    "packaging. Please audit the scan record and the scanner, and re-measure the parcel if it "
    "is still at the hub."
)
#: The investigator's hub request for a delivered parcel (ADR 0075): the hub no longer has the
#: parcel, so it is asked to audit, never to re-measure. Only delivered parcels reach the agent.
DELIVERED_AUDIT_QUESTION = (
    "The parcel has been delivered, so it cannot be re-measured. Please audit this parcel's "
    "original scan record and the scanner that measured it, and say whether the measurement "
    "on record stands."
)
#: Every question a hub request may carry verbatim (`WeightDisputePack.remeasurement_brief`).
APPROVED_HUB_QUESTIONS = frozenset({B4B_QUESTION, DELIVERED_AUDIT_QUESTION})
#: How `tool_contradictions` words a scanner or hub reading high against its peers.
READS_HIGH = "reads high against its peers"


@dataclass(frozen=True)
class BaselineDecision:
    """Which row fired, and what it decided.

    The row is part of the output on purpose. "The baseline escalated" is not reviewable;
    "B5 fired because the round carries an image item" is, and it is what the finding on the
    proposal says.
    """

    row: str
    action: ProposalAction
    because: str
    evidence_refs: tuple[str, ...] = ()
    requested_items: tuple[str, ...] = ()
    reason_code: str | None = None
    #: The question a remeasurement request puts to the hub (B4b's scanner audit).
    question: str | None = None
    #: Every row that was tested and did not match, in order. Only for explaining a result.
    skipped: tuple[str, ...] = field(default_factory=tuple)


def decide(
    briefing: CaseBriefing,
    *,
    required_keys: Collection[str],
    tolerance_pct: int = 5,
) -> BaselineDecision:
    """Walk B1-B9 in order and return the first row that matches.

    `required_keys` comes from the pack's own `evidence_plan`: an `EvidenceItem` records
    what was asked for and what came back, but not whether the pack could do without it, and
    B1 turns entirely on that distinction.
    """
    items = briefing.evidence.items
    skipped: list[str] = []

    def no(row: str) -> None:
        skipped.append(row)

    # B1 - we do not know enough to decide anything.
    gaps = _required_gaps(items, required_keys)
    if gaps:
        return BaselineDecision(
            "B1",
            ProposalAction.ESCALATE_TO_HUMAN,
            f"required evidence not available: {', '.join(gaps)}",
            evidence_refs=gaps,
            skipped=tuple(skipped),
        )
    no("B1")

    # B2 - something tried to steer us, or a reply could not be read (I5, I15).
    tampering = _tampering(briefing, items)
    if tampering:
        return BaselineDecision(
            "B2",
            ProposalAction.ESCALATE_TO_HUMAN,
            tampering,
            skipped=tuple(skipped),
        )
    no("B2")

    errors = briefing.assessment.definite_errors

    # B3 - above B5 on purpose: code proved the money, so no judgement is needed.
    if len(errors) == 1 and ProposalAction.PROPOSE_CREDIT in briefing.allowed_actions:
        return BaselineDecision(
            "B3",
            ProposalAction.PROPOSE_CREDIT,
            f"one definite error proved by code: {errors[0]}",
            evidence_refs=_fact_ids(briefing),
            reason_code=errors[0],
            skipped=tuple(skipped),
        )
    no("B3")

    # B4 - two proofs of overcharge are two different numbers (R14).
    if len(errors) > 1:
        return BaselineDecision(
            "B4",
            ProposalAction.ESCALATE_TO_HUMAN,
            f"{len(errors)} definite errors, so there is no single amount to credit",
            skipped=tuple(skipped),
        )
    no("B4")

    # B4a - above B5 on purpose (ADR 0054). The seller answered our evidence request with the
    # evidence asked for, as the reply reader read it, and the hub's size is still the one in
    # dispute: the next step is the hub's, so ask it to measure again. Only a reading of
    # `provides_requested_evidence` with every requested item provided and no manipulation
    # flag acts; anything less falls through to B5 and a person. No money moves here: a
    # seller's figures are never used, and a credit still needs the hub's new measurement
    # and code's proof (I9).
    supplied = _evidence_supplied(items)
    oversize_now = _oversize_beyond_tolerance(items, tolerance_pct)
    if (
        supplied
        and not errors
        and oversize_now is True
        and not briefing.contact.remeasurement_outstanding
        and _found(items, FINDING_KEY) is None
        and ProposalAction.REQUEST_REMEASUREMENT in briefing.allowed_actions
    ):
        return BaselineDecision(
            "B4a",
            ProposalAction.REQUEST_REMEASUREMENT,
            "the seller supplied the evidence asked for and the hub's size is in dispute",
            evidence_refs=_refs(items, (REPLY_KEY, DECLARED_KEY, MEASURED_KEY)),
            skipped=tuple(skipped),
        )
    no("B4a")

    # B5 - the line the baseline does not cross.
    judgement = _needs_judgement(briefing, items)
    if judgement:
        return BaselineDecision(
            "B5",
            ProposalAction.ESCALATE_TO_HUMAN,
            judgement,
            skipped=tuple(skipped),
        )
    no("B5")

    hub_answer = _hub_answer(items)

    # B6a - above B6 on purpose (ADR 0059). The hub checked the parcel again and code still
    # finds no error: the charge stands on the hub's own second look. OPS_TIMEOUT stays armed
    # after a finding until a new plan (T31), so "outstanding" is still true here; an answer
    # in the round settles it. A finding still "inspected" is not an answer and falls through.
    if (
        not errors
        and hub_answer in HUB_CONFIRMS
        and ProposalAction.UPHOLD_CHARGE in briefing.allowed_actions
    ):
        return BaselineDecision(
            "B6a",
            ProposalAction.UPHOLD_CHARGE,
            f"the hub checked the parcel again ({hub_answer}) and the charge follows the rate card",
            evidence_refs=_refs(items, (FINDING_KEY, MEASURED_KEY)),
            skipped=tuple(skipped),
        )
    no("B6a")

    comparison = _comparison(items)
    verdict = comparison.get("verdict")
    flags = comparison.get("flags") or {}

    # B4b - after B5 and B6a on purpose (ADR 0060): a reply, image or free-text note in the
    # round still reaches a person first, and a hub answer settles it. The measurement is far
    # beyond this product's trusted history, so the hub audits its scanner. Investigation
    # only: an anomaly never proves an error, and no credit is proposed here.
    if (
        not errors
        and verdict == "anomalous"
        and hub_answer is None
        and not briefing.contact.remeasurement_outstanding
        and ProposalAction.REQUEST_REMEASUREMENT in briefing.allowed_actions
    ):
        return BaselineDecision(
            "B4b",
            ProposalAction.REQUEST_REMEASUREMENT,
            "the measured size is far beyond this product's trusted shipment history in the "
            "same packaging: the hub audits the scan",
            evidence_refs=_refs(items, (COMPARABLE_KEY, MEASURED_KEY)),
            question=B4B_QUESTION,
            skipped=tuple(skipped),
        )
    no("B4b")

    # B4c - the charge follows the hub's current measurement, and that measurement is
    # consistent with at least MIN_REFERENCES trusted past shipments of this product in the
    # same packaging, which also fits the packaging recorded at booking, while the declaration
    # sits well below them. History supports the hub's figure; it never proves the seller
    # wrong. The uphold still needs a reviewer's approval of the explanation (policy), and the
    # seller can reply with evidence inside the reopen window.
    if (
        not errors
        and verdict == "normal"
        and int(comparison.get("references") or 0) >= MIN_REFERENCES
        and flags.get("declared_below_history") is True
        and flags.get("packaging_consistent") is True
        and hub_answer is None
        and not briefing.contact.remeasurement_outstanding
        and ProposalAction.UPHOLD_CHARGE in briefing.allowed_actions
    ):
        return BaselineDecision(
            "B4c",
            ProposalAction.UPHOLD_CHARGE,
            f"the hub's measurement is consistent with {comparison['references']} trusted past "
            "shipments of this product in the same packaging; the charge follows the rate card",
            evidence_refs=_refs(items, (COMPARABLE_KEY, MEASURED_KEY)),
            skipped=tuple(skipped),
        )
    no("B4c")

    # B6 - above B8: do not uphold while our own hub is still measuring.
    if briefing.contact.remeasurement_outstanding:
        return BaselineDecision(
            "B6",
            ProposalAction.WAIT,
            "a remeasurement we asked for is outstanding and nothing new has arrived",
            skipped=tuple(skipped),
        )
    no("B6")

    oversize = _oversize_beyond_tolerance(items, tolerance_pct)
    first_round = briefing.evidence.gather_round <= 1

    # B7 - the charge is right on what was measured, but the box measured bigger than it was
    # declared. Ask the seller for the one thing that would settle it. (The AI investigator
    # asks the hub first instead, ADR 0059; this table stays the bar it is measured against.)
    if not errors and oversize is True and first_round:
        return BaselineDecision(
            "B7",
            ProposalAction.REQUEST_SELLER_EVIDENCE,
            f"measured size exceeds declared by more than {tolerance_pct}%",
            evidence_refs=_refs(items, (DECLARED_KEY, MEASURED_KEY)),
            requested_items=B7_ITEMS,
            skipped=tuple(skipped),
        )
    no("B7")

    # B8 - the charge follows the rules and the box is the size it was said to be.
    if (
        not errors
        and oversize is False
        and ProposalAction.UPHOLD_CHARGE in briefing.allowed_actions
    ):
        return BaselineDecision(
            "B8",
            ProposalAction.UPHOLD_CHARGE,
            f"charge follows the rate card and measured size is within {tolerance_pct}% of declared",
            evidence_refs=_refs(items, (DECLARED_KEY, MEASURED_KEY)),
            skipped=tuple(skipped),
        )
    no("B8")

    # B9 - the catch-all that makes the table total. Reaching it is not a failure; it is the
    # table saying it has nothing to offer, which is the honest answer.
    return BaselineDecision(
        "B9",
        ProposalAction.ESCALATE_TO_HUMAN,
        "no baseline row applies to this case",
        skipped=tuple(skipped),
    )


def baseline_proposal(
    briefing: CaseBriefing,
    *,
    proposal_id: ProposalId,
    now: datetime,
    required_keys: Collection[str],
    tolerance_pct: int = 5,
    fallback_used: bool = False,
) -> Proposal:
    """The decision, as the `Proposal` the orchestrator expects (section 15.2).

    `confidence` is always `high`: the table is deterministic, so there is nothing to be
    uncertain about, and R22 (low confidence adds caution) therefore never fires on a
    baseline proposal. `pattern_influence` is all false because the baseline never reads
    `pattern_context` — which is also I7 holding trivially on this path.
    """
    decision = decide(briefing, required_keys=required_keys, tolerance_pct=tolerance_pct)
    return Proposal(
        id=proposal_id,
        case_id=briefing.case_id,
        gather_round=briefing.evidence.gather_round,
        action=decision.action,
        confidence=Confidence.HIGH,
        rationale=f"{decision.row}: {decision.because}"[:800],
        findings=(
            Finding(
                kind=FindingKind.VERIFIED_FACT,
                statement=f"{decision.row}: {decision.because}"[:400],
                evidence_refs=decision.evidence_refs,
            ),
        ),
        action_parameters=ActionParameters(
            reason_code=decision.reason_code,
            requested_items=decision.requested_items,
            remeasurement_question=decision.question,
        ),
        pattern_influence=PatternInfluence(considered=False, changed_recommendation=False),
        reasoner="rules_only",
        fallback_used=fallback_used,
        briefing_hash=briefing.briefing_hash,
        created_at=now,
    )


# -- the conditions, one function each -----------------------------------------------------


def _required_gaps(
    items: Sequence[EvidenceItem], required_keys: Collection[str]
) -> tuple[str, ...]:
    """B1: required keys that failed, are missing, or never came back at all.

    A key with no item is treated exactly like a MISSING one. The pack asked for it and has
    no answer; which of those two shapes the absence took is not a difference the baseline
    can act on.
    """
    by_key = {item.result.requirement_key: item for item in items}
    gaps = []
    for key in required_keys:
        item = by_key.get(key)
        if item is None or item.result.status is not EvidenceStatus.FOUND:
            gaps.append(key)
    return tuple(sorted(gaps))


def _tampering(briefing: CaseBriefing, items: Sequence[EvidenceItem]) -> str:
    """B2: a screen flag, a stop intent, or a reply nobody could read.

    All three are the same situation from the baseline's point of view: the round contains
    something that may be trying to steer the outcome, and a deterministic table is the
    worst possible thing to settle that with (I15 — a flag may only add caution).
    """
    for screen in briefing.screen_results:
        if screen.blocked:
            return f"input screen blocked a {screen.kind.value.lower()}"
        if screen.flags:
            return f"input screen flagged a {screen.kind.value.lower()}: {', '.join(screen.flags)}"

    readings = [item for item in items if item.provenance is Provenance.AI_DERIVED]
    for item in readings:
        if item.result.status is not EvidenceStatus.FOUND:
            return "a reply in this round could not be read"
        intent = (item.result.value or {}).get("intent")
        if isinstance(intent, str) and intent in STOP_INTENTS:
            return f"the reply reads as {intent}"

    # No clause here for "a reply arrived and nothing interpreted it". B2 is about a reading
    # that was attempted and failed; a reply with no reading at all belongs to B5, which
    # escalates every reply the baseline cannot judge. An earlier draft had this row claim
    # it, which looked harmless and was not: until Phase 4 there is no interpreter, so every
    # reply would have been reported as tampering and B5 would never have fired at all.
    return ""


def _evidence_supplied(items: Sequence[EvidenceItem]) -> bool:
    """B4a: a reply in this round, read as supplying every item we asked for, cleanly.

    Read from the reply reader's structured output only, never from the reply's words. A
    reply nobody could read (FAILED), a partial answer, a question, a withdrawal or any
    manipulation flag is not a supply of evidence, and leaves the case to B5 and a person.
    """
    replies = [i for i in items if i.result.requirement_key == REPLY_KEY]
    if not replies:
        return False
    for item in replies:
        if item.result.status is not EvidenceStatus.FOUND:
            return False
        value = item.result.value or {}
        if value.get("intent") != "provides_requested_evidence":
            return False
        if value.get("manipulation_flags"):
            return False
        statuses = value.get("requested_items_status") or []
        if not isinstance(statuses, list | tuple):
            return False
        for entry in statuses:
            if not isinstance(entry, dict) or entry.get("status") != "provided":
                return False
    return True


def _comparison(items: Sequence[EvidenceItem]) -> dict[str, Any]:
    """The historical comparison computed in code (ADR 0060), or {} when there is none."""
    item = _found(items, COMPARABLE_KEY)
    value = item.result.value if item is not None else None
    return dict(value) if isinstance(value, dict) else {}


def _hub_answer(items: Sequence[EvidenceItem]) -> str | None:
    """The kind of the hub's finding in this round ("remeasured", "no_fault_found", ...)."""
    item = _found(items, FINDING_KEY)
    kind = (item.result.value or {}).get("kind") if item is not None else None
    return str(kind) if kind else None


def _needs_judgement(briefing: CaseBriefing, items: Sequence[EvidenceItem]) -> str:
    """B5. Each of these needs a reading of something the baseline cannot read."""
    if briefing.contact.reply_in_round:
        return "the round contains a seller reply, which needs judgement"
    if _found(items, IMAGE_KEY):
        return "the round contains image evidence, which needs judgement"
    if _found(items, HISTORY_KEY):
        return "the round contains shipment history, which needs judgement"
    return ""


def _oversize_beyond_tolerance(items: Sequence[EvidenceItem], tolerance_pct: int) -> bool | None:
    """B7 and B8's shared measurement. None when it cannot be computed.

    Size is compared as volume, because volume is what the charge is computed from: a box
    5% longer and 5% narrower is the same parcel to a rate card, and treating it as oversize
    would ask a seller for a photo of nothing.

    Returns None rather than guessing when either set of dimensions is unreadable, so B7 and
    B8 both decline and the case falls through to B9. A missing measurement that reads as
    "within tolerance" would uphold a charge nobody checked.
    """
    declared = _volume(items, DECLARED_KEY)
    measured = _volume(items, MEASURED_KEY)
    if declared is None or measured is None or declared <= 0:
        return None
    allowed = declared * (Decimal(100 + tolerance_pct) / Decimal(100))
    return measured > allowed


def _volume(items: Sequence[EvidenceItem], key: str) -> Decimal | None:
    """Volume in cm3 from a dims evidence item, as Decimal throughout (I9, ADR 0011)."""
    item = _found(items, key)
    if item is None:
        return None
    value = item.result.value or {}
    try:
        axes = [Decimal(str(value[axis])) for axis in ("length_cm", "width_cm", "height_cm")]
    except (KeyError, ArithmeticError, TypeError, ValueError):
        return None
    return axes[0] * axes[1] * axes[2]


def _found(items: Sequence[EvidenceItem], key: str) -> EvidenceItem | None:
    for item in items:
        if item.result.requirement_key == key and item.result.status is EvidenceStatus.FOUND:
            return item
    return None


def _refs(items: Sequence[EvidenceItem], keys: Sequence[str]) -> tuple[str, ...]:
    return tuple(str(item.id) for key in keys if (item := _found(items, key)) is not None)


def _fact_ids(briefing: CaseBriefing) -> tuple[str, ...]:
    """B3 cites the facts the discrepancy came from, which is what a credit must quote (I9)."""
    return tuple(fact.fact_id for fact in briefing.assessment.facts)


def declared_charge_basis(briefing: CaseBriefing) -> bool:
    """The owner's E3 rule (ADR 0080): the seller's own declared size produces exactly the
    charge made, so the measurement cannot have cost the seller anything. All must hold:
    - complete billing verification: eligible, charged and recalculated known, and the charge
      on the declared size computed;
    - no monetary discrepancy: charged == recalculated == the charge on the declared size;
    - no other billing error: code proved none (no duplicate, no calculation error);
    - no separate material complaint left open: no seller note, no seller reply this round,
      no hub request outstanding - code cannot tell whether those words raise something else.
    It supports keeping the charge. It does NOT establish that the scanner read the parcel
    correctly, and a message built on it must not say so."""
    a = briefing.assessment
    if a.eligible != "eligible" or a.definite_errors:
        return False
    if a.charged is None or a.recalculated is None or a.charged != a.recalculated:
        return False
    declared = next((f.value for f in a.facts if f.fact_id == "f_declared_charge"), None)
    if declared is None or declared != a.charged:
        return False
    contact = briefing.contact
    return (
        briefing.facts.statement is None
        and not contact.reply_in_round
        and not contact.remeasurement_outstanding
    )


def measurement_concern(briefing: CaseBriefing, contradictions: Sequence[str] = ()) -> bool:
    """A material scanner or hub concern is still open (ADR 0080, option A): the investigation
    found a scanner or hub reading high, the history comparison is anomalous, or the hub was
    asked and has not confirmed its measurement. While one is open, the E3 basis never applies."""
    if any(c.endswith(READS_HIGH) for c in contradictions):
        return True
    if _comparison(briefing.evidence.items).get("verdict") == "anomalous":
        return True
    hub = _hub_answer(briefing.evidence.items)
    return (
        hub is not None and hub not in HUB_CONFIRMS
    ) or briefing.contact.remeasurement_outstanding


def uphold_basis(
    briefing: CaseBriefing,
    tolerance_pct: int = 5,
    contradictions: Sequence[str] = (),
    *,
    declared_charge: bool = False,
) -> str | None:
    """The verified evidence an uphold can stand on (ADR 0073), or None:
    - the hub confirmed its measurement (B6a);
    - the measurement is within tolerance of the declaration (B8);
    - the seller's own reply supplies everything asked for, unflagged, and claims no size that
      contradicts the measurement (`seller_supports`) - a reply or photo merely existing is not;
    - the authoritative comparison is normal on at least MIN_REFERENCES trusted shipments and
      fits the booking (B4c), and nothing contradicts it (`history_contradictions`).
    `contradictions`: what the investigation's own tool results contradict (`tool_contradictions`).
    With no basis, history can still carry an uphold only through a cited search of
    MIN_REFERENCES comparable shipments (`comparable_support`) that nothing contradicts."""
    items = briefing.evidence.items
    if briefing.assessment.definite_errors:
        return None
    if _hub_answer(items) in HUB_CONFIRMS:
        return "hub_confirmed"
    if _oversize_beyond_tolerance(items, tolerance_pct) is False:
        return "within_tolerance"
    # E3 (ADR 0080): only where the caller opts in (the live workflow and earlier prompts don't),
    # and never while a scanner or hub concern is open (the owner's option A).
    if (
        declared_charge
        and declared_charge_basis(briefing)
        and not measurement_concern(briefing, contradictions)
    ):
        return "declared_charge_equal"
    if seller_supports(briefing, tolerance_pct):
        return "seller_evidence"
    comparison = _comparison(items)
    flags = comparison.get("flags") or {}
    if (
        comparison.get("verdict") == "normal"
        and int(comparison.get("references") or 0) >= MIN_REFERENCES
        and flags.get("declared_below_history") is True
        and flags.get("packaging_consistent") is True
        and not history_contradictions(briefing, contradictions, tolerance_pct)
    ):
        return "history_normal"
    return None


def seller_supports(briefing: CaseBriefing, tolerance_pct: int = 5) -> bool:
    """The seller's reply in this round supports the charge as far as code can tell: it gives
    everything the request asked for, carries no manipulation flag, and every size it claims is
    within tolerance of the hub's measurement. Code cannot see what a photo shows: that reading
    is the investigator's, and a person approves every uphold.

    shortcut: weight claims are not parsed, so a reply claiming a weight never counts as
    support; parse them when a structured reading of weights exists."""
    reading = _reading(briefing)
    if reading is None or reading.get("intent") != "provides_requested_evidence":
        return False
    statuses = [s.get("status") for s in reading.get("requested_items_status") or ()]
    if not statuses or any(s != "provided" for s in statuses) or reading.get("manipulation_flags"):
        return False
    measured = _volume(briefing.evidence.items, MEASURED_KEY)
    for claim in reading.get("claims") or ():
        if claim.get("kind") == "weight":
            return False
        if claim.get("kind") == "dimensions":
            claimed = _claimed_volume(str(claim.get("text", "")))
            if claimed is None or measured is None:
                return False
            if claimed * (Decimal(100 + tolerance_pct) / Decimal(100)) < measured:
                return False  # the seller says the box was smaller than the hub measured
    return True


def history_contradictions(
    briefing: CaseBriefing, contradictions: Sequence[str] = (), tolerance_pct: int = 5
) -> list[str]:
    """What stops history from carrying an uphold: history never overrides these."""
    items = briefing.evidence.items
    found = list(contradictions)
    hub = _hub_answer(items)
    if hub is not None and hub not in HUB_CONFIRMS:
        found.append("the hub's check is not concluded")
    if briefing.contact.remeasurement_outstanding:
        found.append("a remeasurement is outstanding")
    reading = _reading(briefing)
    if (
        reading is not None
        and reading.get("intent") in ("provides_requested_evidence", "partial_evidence")
        and not seller_supports(briefing, tolerance_pct)
    ):
        found.append("the seller's new evidence is not resolved")
    return found


def tool_contradictions(tool: str, data: Mapping[str, Any]) -> list[str]:
    """What an investigation tool's answer contradicts: a scanner or hub reading high against
    its peers (more than SCANNER_DRIFT above them in the last 60 days, counting only readings
    its seller's usual size does not explain), or a photo that shows a smaller parcel or more
    than one."""
    if tool == "get_scanner_statistics":
        window = (data.get("windows") or {}).get("last_60_days") or {}
        level = "hub" if data.get("level") == "hub" else "scanner"
        this, others = (
            ("this_hub", "other_hubs")
            if level == "hub"
            else ("this_scanner", "other_scanners_at_hub")
        )
        # The gap must hold on the raw share AND once readings that measured like their seller's
        # usual size (a low declaration, not the scanner) are left out (ADR 0076). Either alone
        # is a weak signal: the first is confounded by sellers' declarations, the second can
        # widen a gap by explaining the peers' readings. Older results carry the raw share only.
        gaps = []
        for key in ("share_over_1_25x_declared", "share_over_1_25x_unexplained"):
            try:
                mine = Decimal(str(window[this][key]))
                theirs = Decimal(str(window[others][key]))
            except KeyError:
                if key == "share_over_1_25x_declared" or not isinstance(window.get(this), dict):
                    return []
                continue  # a result from before the split: the raw share decides
            except (TypeError, ArithmeticError, ValueError):
                return []  # insufficient_data: no evidence either way
            gaps.append(mine - theirs)
        return [f"this {level} {READS_HIGH}"] if all(g > SCANNER_DRIFT for g in gaps) else []
    if tool == "analyze_parcel_image":
        if data.get("size_from_photo") == "looks_smaller_than_measured":
            return ["the photo shows a smaller parcel"]
        if data.get("parcel_count") == "more_than_one":
            return ["the photo shows more than one parcel"]
    return []


def seller_before_hub(briefing: CaseBriefing, contradictions: Sequence[str]) -> str | None:
    """Hub first, where code can see the doubt (ADR 0059, ADR 0075). Why a seller request is
    premature, or None: the investigation found this scanner or hub reading high against its
    peers, the hub has not been asked in this case (no finding, no request outstanding), and
    asking it is on the menu. A doubt about the courier's own measurement is the hub's to
    settle first; the seller can only say what they packed.

    Only the drift signal is enforced: an "anomalous" history verdict also fires when the
    seller changed packaging, where the seller is the right one to ask (cases IC-09..IC-11)."""
    drift = [c for c in contradictions if c.endswith(READS_HIGH)]
    if not drift:
        return None
    if (
        _hub_answer(briefing.evidence.items) is not None
        or briefing.contact.remeasurement_outstanding
    ):
        return None
    if ProposalAction.REQUEST_REMEASUREMENT not in briefing.allowed_actions:
        return None
    return (
        f"request_seller_evidence while {'; '.join(drift)} and the hub has not been asked: the "
        "measurement doubt is the hub's to settle first. Choose request_remeasurement (an audit "
        "of the scan record and scanner), or escalate_to_human"
    )


def _reading(briefing: CaseBriefing) -> dict[str, Any] | None:
    if not briefing.contact.reply_in_round:
        return None
    item = _found(briefing.evidence.items, REPLY_KEY)
    value = item.result.value if item is not None else None
    return dict(value) if isinstance(value, dict) else None


def _claimed_volume(text: str) -> Decimal | None:
    """The volume of "30 x 20 x 10 cm" as the seller's reading wrote it, or None."""
    sides = re.findall(r"\d+(?:\.\d+)?", text)
    if len(sides) != 3:
        return None
    a, b, c = (Decimal(x) for x in sides)
    return a * b * c


def comparable_support(search: Mapping[str, Any]) -> int:
    """How many trusted comparable shipments a past-shipments search result shows that measure
    like this parcel: this product, one named packaging, trusted readings only, and the parcel
    within ANOMALY_FACTOR of their typical volume. 0 when it is not such evidence - a
    supplementary slice of everything, or shipments that measure differently."""
    query = search.get("query") or {}
    stats = search.get("stats") or {}
    other_product = any(
        str(d).startswith("other product") for d in search.get("differs_from_authoritative") or ()
    )
    if (
        other_product
        or query.get("packaging_id") in (None, "any")
        or query.get("trusted_only") is not True
    ):
        return 0
    try:
        ratio = Decimal(str(stats["this_parcel_volume_to_typical"]))
    except (KeyError, ArithmeticError, ValueError):
        return 0
    if not Decimal(1) / ANOMALY_FACTOR <= ratio <= ANOMALY_FACTOR:
        return 0
    return int(stats.get("sample_size") or 0)


__all__ = [
    "B7_ITEMS",
    "DELIVERED_AUDIT_QUESTION",
    "BaselineDecision",
    "baseline_proposal",
    "comparable_support",
    "decide",
    "declared_charge_basis",
    "history_contradictions",
    "measurement_concern",
    "seller_before_hub",
    "seller_supports",
    "tool_contradictions",
    "uphold_basis",
]
