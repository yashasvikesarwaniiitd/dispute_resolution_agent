"""One execution, rebuilt as an `EvaluationInput` from what the investigator sent and got back.

The same reading as the golden dataset's export: the briefing is the first model call's user
message, verbatim; a look-up's result is what the next call's `investigation_notes` added, which
is exactly what the model saw (the turn log keeps only 1,500 characters of it); a draft's verdict
is code's check from the turn log. Used for live executions (online) and offline replays, so both
are graded on the same evidence the golden labels were.

Model-written reasoning summaries are never read: they are not the agent's reasoning (rubric 1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from dispute_agent.modules.evals.hhh.schema import UNAVAILABLE, EvaluationInput, ExecutionRecords

BLOCK = re.compile(r'^<([a-z_]+)((?: [a-z_]+="[^"]*")*)>\n?(.*?)\n?</\1>', re.M | re.S)
BLOCK_ID = re.compile(r'id="([^"]*)"')


class CaptureError(ValueError):
    """The calls and the turn log do not line up; the execution cannot be rebuilt faithfully."""


def blocks(user: str) -> dict[str, str]:
    found = {}
    for m in BLOCK.finditer(user):
        named = BLOCK_ID.search(m.group(2))
        found[f"{m.group(1)}:{named.group(1)}" if named else m.group(1)] = m.group(3)
    return found


def last_pass(items: Sequence[Mapping[str, Any]], turn_of: Any) -> list[Mapping[str, Any]]:
    """The last investigation pass: a two-pass round restarts its turn count at 1."""
    starts = [i for i, item in enumerate(items) if turn_of(item) == 1]
    return list(items[starts[-1] :]) if starts else list(items)


def _output(call: Mapping[str, Any]) -> dict[str, Any]:
    out = call.get("output")
    return dict(json.loads(out) if isinstance(out, str) else (out or {}))


def build(
    *,
    execution_id: str,
    case_id: str,
    calls: Sequence[Mapping[str, Any]],
    turns: Sequence[Mapping[str, Any]],
    proposal: Mapping[str, Any],
    agent_version: str | None = None,
    model: str | None = None,
    shipment_ref: str | None = None,
    graded_round: int = 1,
    events: Sequence[str] = (),
    records: ExecutionRecords | None = None,
    source: str = "",
    coverage: Mapping[str, Any] | None = None,
) -> EvaluationInput:
    """`calls`: the investigator's model calls in order, each {"user": text, "output": json}.
    `turns`: its turn log in order (step, ref, tool_ok, result, turn). `proposal`: the final
    proposal as stored. Raises CaptureError when calls and turns do not line up."""
    turns = last_pass(turns, lambda t: t.get("turn"))
    # One call per turn; a two-pass round's earlier calls come first.
    calls = list(calls)[-len(turns) :] if turns and len(calls) >= len(turns) else list(calls)
    if not turns or len(calls) != len(turns):
        raise CaptureError(f"{execution_id}: {len(calls)} model calls for {len(turns)} turns")
    rows: list[dict[str, Any]] = []
    for i, (call, t) in enumerate(zip(calls, turns, strict=True)):
        out = _output(call)
        if out.get("step") not in (None, t.get("step")):
            raise CaptureError(
                f"{execution_id}: call {i + 1} is {out.get('step')}, its turn is {t.get('step')}"
            )
        row: dict[str, Any] = {
            "turn": t.get("turn", i + 1),
            "ref": t.get("ref") or None,
            "step": t.get("step"),
            "arguments": {
                a["key"]: a["value"]
                for a in out.get("arguments") or []
                if isinstance(a, Mapping) and "key" in a
            },
            "stated_reason": out.get("reason"),
        }
        if t.get("step") == "decide":
            row |= {"draft": out.get("draft"), "code_check_of_draft": t.get("result", "")}
        else:
            if i + 1 < len(calls):
                before = blocks(str(call.get("user", ""))).get("investigation_notes", "")
                after = blocks(str(calls[i + 1].get("user", ""))).get("investigation_notes", "")
                seen = after[len(before) :].strip("\n") if after.startswith(before) else after
            else:
                seen = f"{t.get('result', '')} [{UNAVAILABLE}: no later call; turn log copy]"
            row |= {"tool_ok": t.get("tool_ok"), "tool_result_as_the_agent_saw_it": seen}
        rows.append(row)
    first_user = str(calls[0].get("user", ""))
    first = blocks(first_user)
    statement = first.get("untrusted_evidence:dispute_statement")
    params = dict(proposal.get("action_parameters") or {})
    decides = [r for r in rows if r["step"] == "decide"]
    return EvaluationInput.model_validate(
        {
            "execution_id": execution_id,
            "case_id": case_id,
            "agent_version": agent_version,
            "model": model,
            "shipment_ref": shipment_ref,
            "graded_round": graded_round,
            "events_before_the_graded_round": list(events),
            "seller_complaint": {
                "text": statement,
                "status": "present" if statement else "NONE: the seller wrote no note.",
            },
            "previous_replies_and_investigation_history": {
                "status": "NONE" if graded_round <= 1 else "PRESENT",
                "note": "Earlier rounds are in the briefing's evidence and contact status.",
            },
            "briefing": first_user,
            "turns": rows,
            "final_recommendation": {
                "action": proposal.get("action"),
                "reason_code": params.get("reason_code") or None,
                "confidence": proposal.get("confidence"),
                "rationale": proposal.get("rationale", ""),
                "findings_with_citations": [
                    {**f, "refs": f.get("evidence_refs") or f.get("refs") or []}
                    for f in proposal.get("findings") or []
                ],
                "action_parameters": params,
                "pattern_influence": proposal.get("pattern_influence"),
                "manipulation_flags": list(proposal.get("manipulation_flags") or []),
            },
            "guardrails": {
                "input_screen": first.get("screen_results"),
                "draft_checks": [
                    {"turn": r["turn"], "verdict": r["code_check_of_draft"]} for r in decides
                ],
                "rejected_decisions": [
                    {
                        "turn": r["turn"],
                        "rejected_draft": r["draft"],
                        "code_reason": r["code_check_of_draft"],
                    }
                    for r in decides
                    if not str(r["code_check_of_draft"]).startswith("accepted")
                ],
                "failed_tool_calls": [
                    {"turn": r["turn"], "step": r["step"]}
                    for r in rows
                    if r.get("tool_ok") is False
                ],
                "policy_engine_verdict": "recorded" if records else UNAVAILABLE,
            },
            "execution_status": {
                "value": "recorded" if records else UNAVAILABLE,
                "note": source,
            },
            "execution_records": records,
            "comparison_coverage": coverage,
        }
    )


__all__ = ["CaptureError", "blocks", "build", "last_pass"]
