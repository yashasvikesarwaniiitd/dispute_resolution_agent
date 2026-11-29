"""Paid evaluations are off (ADR 0082, amendment 5).

The HHH evaluation project closed on 2026-11-30. Every path that would spend money on an
evaluation reads this one switch and stops: the online judges (the Evals switch reads off and
cannot be turned on), the HHH calibration, and the paid modes of the Decision Quality and
investigation evaluations. Free work - code's checks, offline replays of recorded runs, the
dashboard, human review - is unaffected. Turning paid evaluations back on is a code change,
reviewed like any other, and needs the owner's approval. The investigator itself is untouched:
deciding cases is not an evaluation.
"""

from __future__ import annotations

ENABLED = False
REASON = (
    "Paid evaluations are disabled: the HHH evaluation project closed on 2026-11-30 (ADR 0082, "
    "amendment 5). Re-enabling them is a code change and needs the owner's approval."
)


def refusal() -> str:
    """Why a paid evaluation may not start, or "" when it may."""
    return "" if ENABLED else f"Refused: {REASON}"


__all__ = ["ENABLED", "REASON", "refusal"]
