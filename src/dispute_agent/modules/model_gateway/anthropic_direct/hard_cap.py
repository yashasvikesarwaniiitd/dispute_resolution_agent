"""A hard spending cap at the provider client (ADR 0082, amendment 2).

The guarded gateway checks its cap before each *gateway* call and learns the cost after, and
one gateway call can hide several provider requests: the SDK's own retries, and the
gateway's resend after an unreadable answer. A failed request that may have been billed is
also counted from an estimate of its size. For a paid evaluation run with a fixed budget,
this wraps the SDK client itself, so every request is seen:

- Before a request, it reserves that request's worst case: every character of it as a token
  at least (chars / 2, where English and JSON measure about 2.2), all of it at the cache-write
  price, and the full `max_tokens` of output. A request that would take spend past the cap is
  never sent (`BudgetExceeded`).
- After a reply, it counts the reply's exact cost from the provider's usage, cache included.
- After a failure, it counts the full worst case: it may have been billed and nobody knows
  the size.

Build it on a client with `max_retries=0`: retries the SDK makes inside one call are
invisible to this wrapper.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from dispute_agent.kernel.domain.errors import BudgetExceeded
from dispute_agent.modules.model_gateway.anthropic_direct.gateway import (
    CACHE_WRITE_FACTOR,
    cached_cost,
)

if TYPE_CHECKING:
    from dispute_agent.modules.model_gateway.foundry_agent_service.pricing import Price

#: Fewer characters per token than ever measured here, so more tokens: a ceiling.
CHARS_PER_TOKEN_CEILING = Decimal(2)
MILLION = Decimal(1_000_000)


@dataclass
class Budget:
    """One cap and what was spent against it: shared by every client that `share` makes, so
    several gateways (one per replay, say) draw on a single total."""

    cap_usd: Decimal
    spent_usd: Decimal = Decimal(0)
    #: One entry per request sent (or refused): what it cost, or what was reserved for it.
    attempts: list[dict[str, Any]] = field(default_factory=list)


class HardCapClient:
    """Stands in for `anthropic.Anthropic` where the gateway calls `client.messages.create`."""

    def __init__(
        self, client: Any, price: Price, cap_usd: Decimal, *, budget: Budget | None = None
    ) -> None:
        self.client = client
        self.price = price
        self.budget = budget or Budget(cap_usd=Decimal(cap_usd))

    @property
    def cap_usd(self) -> Decimal:
        return self.budget.cap_usd

    @cap_usd.setter
    def cap_usd(self, value: Decimal) -> None:
        self.budget.cap_usd = value

    @property
    def spent_usd(self) -> Decimal:
        return self.budget.spent_usd

    @spent_usd.setter
    def spent_usd(self, value: Decimal) -> None:
        self.budget.spent_usd = value

    @property
    def attempts(self) -> list[dict[str, Any]]:
        return self.budget.attempts

    @property
    def messages(self) -> HardCapClient:
        return self

    def share(self, client: Any) -> HardCapClient:
        """Another client on the same budget."""
        return HardCapClient(client, self.price, self.cap_usd, budget=self.budget)

    def worst_case_usd(self, request: dict[str, Any]) -> Decimal:
        chars = len(json.dumps(request, ensure_ascii=False, default=str))
        tokens_in = Decimal(chars) / CHARS_PER_TOKEN_CEILING
        return (
            tokens_in * self.price.input_per_mtok * CACHE_WRITE_FACTOR
            + Decimal(int(request.get("max_tokens") or 0)) * self.price.output_per_mtok
        ) / MILLION

    def create(self, **request: Any) -> Any:
        worst = self.worst_case_usd(request)
        if self.spent_usd + worst > self.cap_usd:
            self.attempts.append({"outcome": "refused_by_cap", "reserved_usd": str(worst)})
            raise BudgetExceeded("credit_cap_reached")  # the kernel's reason for a reached cap
        try:
            response = self.client.messages.create(**request)
        except Exception as failed:
            self.spent_usd += worst  # it may have been billed, at a size nobody knows
            self.attempts.append(
                {"outcome": type(failed).__name__, "charged_usd": str(worst), "estimated": True}
            )
            raise
        usage = response.usage
        uncached = int(getattr(usage, "input_tokens", 0) or 0)
        written = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        out = int(getattr(usage, "output_tokens", 0) or 0)
        cost = cached_cost(self.price, uncached, written, read, out)
        self.spent_usd += cost
        self.attempts.append(
            {
                "outcome": "ok",
                "charged_usd": str(cost),
                "reserved_usd": str(worst),
                "input_uncached": uncached,
                "cache_write": written,
                "cache_read": read,
                "output": out,
            }
        )
        return response


__all__ = ["CHARS_PER_TOKEN_CEILING", "Budget", "HardCapClient"]
