"""The owner's E3 rule (ADR 0080): keeping the charge may rest on the seller's own declared size
producing exactly the charge made - only with nothing else open, and never as proof that the
scanner was right. Off unless the caller opts in (prompt v7.3 on); the live workflow is unchanged.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from dispute_agent.kernel.domain.enums import EvidenceStatus
from dispute_agent.kernel.domain.values import Money
from dispute_agent.packs.weight_dispute.baseline import (
    declared_charge_basis,
    measurement_concern,
    uphold_basis,
)


def rupees(n: str) -> Money:
    return Money(amount=Decimal(n))


def briefing(**over: Any) -> Any:
    assessment: dict[str, Any] = {
        "eligible": "eligible",
        "definite_errors": (),
        "charged": rupees("114"),
        "recalculated": rupees("114"),
        "facts": (SimpleNamespace(fact_id="f_declared_charge", value=rupees("114")),),
    }
    assessment |= over.pop("assessment", {})
    contact = {"reply_in_round": False, "remeasurement_outstanding": False} | over.pop(
        "contact", {}
    )
    return SimpleNamespace(
        assessment=SimpleNamespace(**assessment),
        facts=SimpleNamespace(statement=over.pop("statement", None)),
        contact=SimpleNamespace(**contact),
        evidence=over.pop("evidence", SimpleNamespace(items=())),
        **over,
    )


def test_ic12_s_shape_qualifies() -> None:
    assert declared_charge_basis(briefing())


def test_any_open_or_unverified_point_disqualifies() -> None:
    cases: list[dict[str, Any]] = [
        {"assessment": {"definite_errors": ("duplicate_charge",)}},  # another billing error
        {"assessment": {"recalculated": rupees("76")}},  # a monetary discrepancy
        {
            "assessment": {
                "facts": (SimpleNamespace(fact_id="f_declared_charge", value=rupees("76")),)
            }
        },
        {"assessment": {"facts": ()}},  # the declared charge was never computed
        {"assessment": {"eligible": "unknown"}},  # incomplete verification
        {"statement": "The box also arrived dented."},  # words that may raise something else
        {"contact": {"reply_in_round": True}},
        {"contact": {"remeasurement_outstanding": True}},
    ]
    for over in cases:
        assert not declared_charge_basis(briefing(**over)), over


def test_only_a_caller_that_opts_in_gets_the_basis() -> None:
    b = briefing()
    assert uphold_basis(b) is None  # v3 and every earlier prompt: unchanged
    assert uphold_basis(b, declared_charge=True) == "declared_charge_equal"


def test_option_a_no_uphold_while_a_scanner_or_hub_concern_is_open() -> None:
    """The owner's option A: identical charges never clear an open measurement concern."""
    b = briefing()
    high = ("this scanner reads high against its peers",)
    assert measurement_concern(b, high)
    assert uphold_basis(b, contradictions=high, declared_charge=True) is None
    anomalous = SimpleNamespace(
        result=SimpleNamespace(
            requirement_key="shipment.comparable_history",
            status=EvidenceStatus.FOUND,
            value={"verdict": "anomalous"},
        )
    )
    flagged = briefing(evidence=SimpleNamespace(items=(anomalous,)))
    assert measurement_concern(flagged)
    assert uphold_basis(flagged, declared_charge=True) is None


def test_the_scanner_must_have_been_cleared_not_merely_unflagged() -> None:
    from dispute_agent.modules.reasoning.llm.investigator import Note, _scanner_cleared

    def stats(verdict: object) -> Note:
        return Note(
            "T1.1",
            "get_scanner_statistics",
            "{}",
            "",
            ok=True,
            data={"reads_high_against_peers": verdict},
        )

    assert not _scanner_cleared([])  # never checked: the concern is not resolved
    assert _scanner_cleared([stats(False)])
    assert not _scanner_cleared([stats(False), stats("insufficient_data")])
    assert not _scanner_cleared([stats(True)])
