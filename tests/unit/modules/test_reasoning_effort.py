"""Reasoning effort and thinking display on the Haiku route (ADR 0079). No network, no cost.

Off by default: production and every earlier evaluation send exactly what they sent before.
When an evaluation arm sets them, effort travels inside output_config next to the answer
format, and the display as an adaptive thinking setting.
"""

from __future__ import annotations

import contextlib
from types import SimpleNamespace
from typing import Any

import pytest

from dispute_agent.kernel.domain.enums import ProposalAction
from dispute_agent.kernel.domain.errors import ConfigError
from dispute_agent.modules.model_gateway.anthropic_direct.gateway import AnthropicDirectGateway
from dispute_agent.packs.weight_dispute.complexity import complexity
from tests.anthropic_stub import MODEL, PRICE, StubMessages
from tests.model_fixtures import request

SCHEMA_ANSWER = {"action": "escalate_to_human"}


def gateway(**settings: Any) -> tuple[AnthropicDirectGateway, StubMessages]:
    messages = StubMessages([SCHEMA_ANSWER])
    gw = AnthropicDirectGateway(
        model=MODEL, price=PRICE, client=SimpleNamespace(messages=messages), **settings
    )
    return gw, messages


def sent(**settings: Any) -> dict[str, Any]:
    gw, messages = gateway(**settings)
    with contextlib.suppress(Exception):  # the answer need not parse: only the request matters
        gw.complete(request())
    return messages.calls[0]


def test_by_default_nothing_about_reasoning_is_sent() -> None:
    call = sent()
    assert "thinking" not in call
    assert "effort" not in (call.get("output_config") or {})


def test_an_arm_s_effort_and_display_are_sent() -> None:
    call = sent(effort="low", thinking_display="summarized")
    assert call["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert call["output_config"]["effort"] == "low"


def test_effort_rides_beside_the_answer_format_not_instead_of_it() -> None:
    call = sent(effort="low")
    config = call["output_config"]
    assert config["effort"] == "low"
    if "format" in config:  # structured outputs on: both together in one output_config
        assert config["format"]["type"] == "json_schema"


def test_unknown_settings_are_refused_at_start() -> None:
    with pytest.raises(ConfigError):
        gateway(effort="tiny")
    with pytest.raises(ConfigError):
        gateway(thinking_display="raw")


def briefing(**over: Any) -> Any:
    base: dict[str, Any] = {
        "assessment": SimpleNamespace(definite_errors=()),
        "screen_results": (),
        "allowed_actions": tuple(ProposalAction),
        "evidence": SimpleNamespace(items=()),
    }
    return SimpleNamespace(**(base | over))


def comparison(value: dict[str, Any]) -> Any:
    item = SimpleNamespace(
        result=SimpleNamespace(requirement_key="shipment.comparable_history", value=value)
    )
    return SimpleNamespace(items=(item,))


class TestComplexity:
    """Code's own signals only; never the answer key."""

    def test_settled_by_code_is_simple(self) -> None:
        assert (
            complexity(briefing(assessment=SimpleNamespace(definite_errors=("x",))))[0] == "simple"
        )
        flagged = (SimpleNamespace(flags=("instruction_like",)),)
        assert complexity(briefing(screen_results=flagged))[0] == "simple"
        assert (
            complexity(briefing(allowed_actions=(ProposalAction.ESCALATE_TO_HUMAN,)))[0] == "simple"
        )

    def test_a_normal_history_with_nothing_to_test_is_simple(self) -> None:
        normal = comparison({"verdict": "normal", "references": 12})
        assert complexity(briefing(evidence=normal)) == (
            "simple",
            "normal history, nothing to test",
        )

    def test_open_questions_are_complex(self) -> None:
        hinted = comparison(
            {"verdict": "normal", "references": 12, "fits_other_packaging": [{"packaging_id": "B"}]}
        )
        assert complexity(briefing(evidence=hinted))[0] == "complex"
        assert complexity(briefing(evidence=comparison({"verdict": "anomalous"})))[0] == "complex"
        thin = comparison({"verdict": "normal", "references": 3})
        assert complexity(briefing(evidence=thin))[0] == "complex"
        assert complexity(briefing())[0] == "complex"  # no comparison at all
