"""The parts of a Review card, as escaped markup (design handoff 4, Screen 3; ADR 0048).

Pure functions over what the queue already holds: the recommendation, the exact credit or the
exact email, and where every number came from. Each value is escaped; recorded text (the
reasoning, a finding, a review detail) is shown "exactly as recorded" and never rendered (I5).
What is shown is what is approved: the email body is the stored text, unaltered except that
each cited number is marked and indexed (I3, I9, I13).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from dispute_agent.ui.labels import MESSAGE, RULE, words
from dispute_agent.ui.theme import escape, recorded

if TYPE_CHECKING:
    from collections.abc import Sequence

    from dispute_agent.modules.approvals.streamlit_ui.console import PendingItem
    from dispute_agent.ui.trail import Recommendation

B3_PROVED = "B3: one definite error proved by code:"


def kind_title(item: PendingItem) -> str:
    """ "Credit" or "Message: evidence request"."""
    return "Credit" if item.is_credit else f"Message: {words(item.kind)}"


def approve_label(item: PendingItem) -> str:
    """The primary button names the exact thing being approved."""
    return (
        f"Approve the {item.credit_amount} credit"
        if item.is_credit
        else "Approve and send this email"
    )


def what(item: PendingItem) -> str:
    """'the ₹152.00 credit' / 'the evidence request email', for the line after a decision."""
    if item.is_credit:
        return f"the {item.credit_amount} credit"
    kind = item.approval.request.message_kind
    return MESSAGE.get(kind, "the email") if kind else "the email"


def finding_words(statement: str) -> str:
    """A rules-engine finding in plain words; any other finding as recorded."""
    if statement.startswith(B3_PROVED):
        error = statement.removeprefix(B3_PROVED).strip()
        return f"code proved one definite error, a {words(error)}."
    code = statement.partition(":")[0].strip()
    meaning = RULE.get(code)
    return f"{meaning[0].lower()}{meaning[1:]}" if meaning else statement


def recommends(rec: Recommendation | None, names: dict[str, str] | None = None) -> str:
    """The left half: what the agent recommends, who proposed it, and its reasoning.

    `names` (evidence id -> what it is) puts evidence in words; the exact text is kept below.
    """
    from dispute_agent.ui.trail import plain

    if rec is None:
        return '<h3>What the agent recommends</h3><p class="muted">No proposal is recorded for this item.</p>'
    names = names or {}
    found = "".join(
        f"<li>{escape(kind)}: {escape(plain(finding_words(text), names))}</li>"
        for kind, text, _ in rec.findings
    )
    reasoning = plain(rec.rationale, names)
    if reasoning == rec.rationale:
        said = recorded("Reasoning, exactly as recorded:", rec.rationale)
    else:
        said = recorded("Reasoning, with evidence named in words:", reasoning) + (
            '<details class="more"><summary>Exactly as recorded</summary>'
            f"{recorded('', rec.rationale)}</details>"
        )
    codes = "".join(
        f"<li>{escape(text.partition(':')[0])} · cites {escape(', '.join(refs))}</li>"
        for _kind, text, refs in rec.findings
        if refs
    )
    style = "ai" if rec.by.startswith("AI") else "rules"
    return (
        "<h3>What the agent recommends</h3>"
        f"<p><strong>{escape(rec.action)}</strong>, {escape(rec.confidence)} confidence</p>"
        f'<p class="muted by by--{style}">Proposed by the {escape(rec.by)}</p>'
        + said
        + (f'<p class="caption">Findings:</p><ul class="checks">{found}</ul>' if found else "")
        + (
            f'<details class="more"><summary>Codes behind the findings</summary><ul>{codes}</ul></details>'
            if codes
            else ""
        )
    )


def _equation_html(terms: Sequence[tuple[str, str]], label: str, credit: str) -> str:
    """first - second - ... = credit, each term code's figure under its name."""

    def term(name: str, value: str, css: str = "eq-term") -> str:
        return (
            f'<div class="{css}"><p class="eq-label">{escape(name)}</p>'
            f'<p class="eq-value">{escape(value)}</p></div>'
        )

    ops = '<span class="eq-op" aria-hidden="true">&minus;</span>'.join(term(n, v) for n, v in terms)
    return (
        f'<div class="eq" role="group" aria-label="What you are approving">{ops}'
        '<span class="eq-op" aria-hidden="true">=</span>'
        f"{term(label, credit, 'eq-term eq-credit')}</div>"
    )


__all__ = [
    "approve_label",
    "finding_words",
    "kind_title",
    "recommends",
    "what",
]
