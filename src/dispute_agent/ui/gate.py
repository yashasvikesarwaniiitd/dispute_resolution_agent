"""The one password in front of the hosted site (ADR 0045).

The hosted site sends real email and opens real Jira issues, so nobody reaches the Dispute
Desk without the password the owner set as a secret. It fails closed: a hosted site with no
password configured does not open at all. On the owner's own machine (`make run-web`) there is
no gate; the desk listens on loopback only.

The password is compared in constant time and never kept. Approvals still need a listed
approver and the review token (or the site password).
"""

from __future__ import annotations

import hmac


def opens(provided: str | None, expected: str | None) -> bool:
    """True only for the configured password. No password configured opens nothing."""
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


__all__ = ["opens"]
