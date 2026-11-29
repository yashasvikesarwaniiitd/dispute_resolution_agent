"""The hard cap at the provider client (ADR 0082 amendment 2): every request is seen, its
worst case reserved before it is sent, a reply counted at its exact cost and a failure at its
worst case. No network: the SDK is the offline stub."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from dispute_agent.app import build_hhh_judge
from dispute_agent.infra.settings import Settings
from dispute_agent.kernel.domain.errors import BudgetExceeded, TransientPortError
from dispute_agent.modules.model_gateway.anthropic_direct.gateway import (
    AnthropicDirectGateway,
    cached_cost,
)
from dispute_agent.modules.model_gateway.anthropic_direct.hard_cap import HardCapClient
from tests.anthropic_stub import MODEL, PRICE, StubMessages
from tests.model_fixtures import request, valid_answer


def _capped(
    script: list[Any], cap: str
) -> tuple[AnthropicDirectGateway, HardCapClient, StubMessages]:
    messages = StubMessages(script)
    cap_client = HardCapClient(
        client=SimpleNamespace(messages=messages), price=PRICE, cap_usd=Decimal(cap)
    )
    return AnthropicDirectGateway(model=MODEL, price=PRICE, client=cap_client), cap_client, messages


def test_a_reply_is_counted_at_its_exact_cost() -> None:
    gateway, cap, _ = _capped([valid_answer()], "1")
    gateway.complete(request())
    assert cap.spent_usd == cached_cost(PRICE, 1000, 0, 0, 200)  # the stub's usage
    assert cap.attempts[0]["outcome"] == "ok"


def test_a_failure_is_counted_at_its_worst_case_not_an_estimate() -> None:
    gateway, cap, messages = _capped(["timeout"], "1")
    with pytest.raises(TransientPortError):
        gateway.complete(request())
    worst = cap.worst_case_usd(messages.calls[0])
    assert cap.spent_usd == worst > cached_cost(PRICE, 1000, 0, 0, 200)
    assert cap.attempts[0]["estimated"] is True


def test_the_worst_case_takes_every_character_and_the_full_output() -> None:
    cap = HardCapClient(client=None, price=PRICE, cap_usd=Decimal(1))
    small, big = {"max_tokens": 100, "x": "a" * 10}, {"max_tokens": 100, "x": "a" * 10_000}
    assert cap.worst_case_usd(big) > cap.worst_case_usd(small)
    assert cap.worst_case_usd({"max_tokens": 6000}) >= Decimal(6000) * PRICE.output_per_mtok / 10**6


def test_a_request_that_could_pass_the_cap_is_never_sent() -> None:
    gateway, cap, messages = _capped([valid_answer()], "0.0001")
    with pytest.raises(BudgetExceeded):
        gateway.complete(request())
    assert messages.calls == [] and cap.spent_usd == 0
    assert cap.attempts == [
        {"outcome": "refused_by_cap", "reserved_usd": cap.attempts[0]["reserved_usd"]}
    ]


def test_the_gateways_own_resend_passes_the_cap_too() -> None:
    """An unreadable first answer makes the gateway send again inside one call: both count."""
    gateway, cap, messages = _capped(["not json", valid_answer()], "1")
    gateway.complete(request())
    assert len(messages.calls) == len(cap.attempts) == 2
    assert cap.spent_usd == 2 * cached_cost(PRICE, 1000, 0, 0, 200)


def test_spend_never_passes_the_cap_even_when_every_request_fails() -> None:
    gateway, cap, _ = _capped(["server"] * 50, "1")
    with pytest.raises(TransientPortError):
        gateway.complete(request())
    cap.cap_usd = cap.spent_usd * Decimal("3.5")  # room for two more worst cases, not three
    outcomes = []
    for _ in range(10):
        try:
            gateway.complete(request())
            outcomes.append("sent")
        except BudgetExceeded:
            outcomes.append("refused")
        except TransientPortError:
            outcomes.append("failed")
    assert outcomes[:3] == ["failed", "failed", "refused"]
    assert cap.spent_usd <= cap.cap_usd


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        anthropic_api_key=SecretStr("sk-test-not-a-key"),
        anthropic_model_haiku=MODEL,
    )


def test_the_judge_built_with_a_hard_cap_has_no_hidden_sdk_retries(tmp_path: Path) -> None:
    judge = build_hhh_judge(
        _settings(),
        route="anthropic_direct",
        cap_usd=Decimal("0.08"),
        log_path=tmp_path / "calls.sqlite3",
        hard_cap=True,
    )
    client = judge.gateway.primary.client
    assert isinstance(client, HardCapClient) and client.cap_usd == Decimal("0.08")
    assert client.client.max_retries == 0
    assert judge.gateway.secondary is None


def test_clients_that_share_a_budget_never_pass_its_cap_together() -> None:
    one, cap, _ = _capped(["server"] * 20, "1")
    with pytest.raises(TransientPortError):
        one.complete(request())
    worst = cap.spent_usd
    cap.cap_usd = worst * 2  # room for exactly one more worst case, whichever client asks
    messages = StubMessages([valid_answer()] * 5)
    other = AnthropicDirectGateway(
        model=MODEL, price=PRICE, client=cap.share(SimpleNamespace(messages=messages))
    )
    other.complete(request())  # fits: costs far less than its worst case
    with pytest.raises(BudgetExceeded):
        one.complete(request())  # the shared total now has no room for another worst case
    assert cap.spent_usd <= cap.cap_usd and len(cap.attempts) == 3


def test_the_runner_hook_turns_sdk_retries_off_and_shares_one_budget() -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location(
        "runner", root / "scripts" / "investigation_eval_matched.py"
    )
    assert spec and spec.loader
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    class Sdk:
        max_retries = 2

        def with_options(self, max_retries: int) -> Any:
            made = Sdk()
            made.max_retries = max_retries
            return made

    seen: list[Any] = []
    hard: list[Any] = []
    hook = runner._hard_capped(lambda gw: seen.append(gw.client), hard, Decimal("0.05"))
    first, second = (
        SimpleNamespace(client=Sdk(), price=PRICE),
        SimpleNamespace(client=Sdk(), price=PRICE),
    )
    hook(first)
    hook(second)
    assert all(isinstance(c, HardCapClient) and c.client.max_retries == 0 for c in seen)
    assert seen[0].budget is seen[1].budget is hard[0].budget
    assert hard[0].cap_usd == Decimal("0.05")
