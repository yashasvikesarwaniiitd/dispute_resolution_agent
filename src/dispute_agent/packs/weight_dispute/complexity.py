"""How much reasoning a dispute is likely to need, from code's own signals only (ADR 0079).

Pure: no model, no answer key, no clock. "simple" when the briefing alone already settles the
next step, because code proved it or the evidence leaves no open question; "complex" otherwise.
It is a candidate input for choosing reasoning effort per case. It never decides the case and
never changes what the agent may do: the decision still faces every check and approval.

simple, first match wins:
- code proved a billing error (the order of precedence decides: credit, or a person for two);
- input screening flagged the dispute (precedence: a person);
- the menu holds one action;
- the history comparison is "normal" on at least MIN_REFERENCES trusted shipments, and no
  candidate packaging or quantity is named (nothing to test).
complex: everything else - an anomalous or thin history, a candidate cause, a hub answer to read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from dispute_agent.packs.weight_dispute.history import MIN_REFERENCES

if TYPE_CHECKING:
    from dispute_agent.kernel.domain.reasoning import CaseBriefing

COMPARABLE_KEY = "shipment.comparable_history"
FINDING_KEY = "ops.finding"
Complexity = Literal["simple", "complex"]


def complexity(briefing: CaseBriefing) -> tuple[Complexity, str]:
    """("simple" | "complex", the reason in a few words)."""
    if briefing.assessment.definite_errors:
        return "simple", "code proved a billing error"
    if any(sr.flags for sr in briefing.screen_results):
        return "simple", "input screening flagged the dispute"
    if len(briefing.allowed_actions) <= 1:
        return "simple", "one action on the menu"
    found = {i.result.requirement_key: i.result.value for i in briefing.evidence.items}
    if found.get(FINDING_KEY):
        return "complex", "a hub answer to read"
    comparison: Any = found.get(COMPARABLE_KEY) or {}
    if not isinstance(comparison, dict):
        return "complex", "no usable history comparison"
    hints = comparison.get("fits_other_packaging") or comparison.get("fits_other_quantity")
    if (
        comparison.get("verdict") == "normal"
        and int(comparison.get("references") or 0) >= MIN_REFERENCES
        and not hints
    ):
        return "simple", "normal history, nothing to test"
    return "complex", f"history {comparison.get('verdict') or 'missing'}" + (
        ", a candidate cause" if hints else ""
    )


__all__ = ["Complexity", "complexity"]
