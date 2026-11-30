"""Identifier types (kernel-interfaces.md section 1).

Each id is a NewType over str with a fixed prefix. NewType gives mypy a distinct type at
no runtime cost, so passing a CaseId where an ActionId is expected is a type error rather
than a bug found in production. `validate_id` is for boundaries where the value arrives as
a plain string (a request body, a database row).
"""

from __future__ import annotations

import re
from typing import Final, NewType

CaseId = NewType("CaseId", str)
EventId = NewType("EventId", str)
InboxId = NewType("InboxId", str)
EvidenceItemId = NewType("EvidenceItemId", str)
AssessmentId = NewType("AssessmentId", str)
ProposalId = NewType("ProposalId", str)
IntentId = NewType("IntentId", str)
VerdictId = NewType("VerdictId", str)
ApprovalId = NewType("ApprovalId", str)
ActionId = NewType("ActionId", str)
MessageId = NewType("MessageId", str)
TimerId = NewType("TimerId", str)
OutcomeId = NewType("OutcomeId", str)
PatternId = NewType("PatternId", str)
CorrelationId = NewType("CorrelationId", str)

DedupeKey = NewType("DedupeKey", str)
IdempotencyKey = NewType("IdempotencyKey", str)
PayloadHash = NewType("PayloadHash", str)

ID_PREFIXES: Final[frozenset[str]] = frozenset(
    {
        "case",
        "evt",
        "inb",
        "evi",
        "asm",
        "prp",
        "int",
        "vrd",
        "apr",
        "act",
        "msg",
        "tmr",
        "out",
        "pat",
        "corr",
        "mcl",  # model_calls rows (P4b-02)
    }
)

#: Crockford base32, 26 characters: what IdGenerator.new_id produces for a real ULID.
#: The fake generator produces 26 digits, which this also accepts, so tests use the same checks.
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def is_valid_id(value: str, prefix: str) -> bool:
    """True when `value` is `<prefix>_<26 Crockford base32 chars>`."""
    if prefix not in ID_PREFIXES:
        return False
    head, sep, body = value.partition("_")
    return bool(sep) and head == prefix and bool(_ULID.match(body))
