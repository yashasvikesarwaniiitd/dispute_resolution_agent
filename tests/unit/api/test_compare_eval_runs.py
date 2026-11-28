"""The per-case comparison (ADR 0076): a lost capability is reported even when totals improve."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from compare_eval_runs import compare  # type: ignore[import-not-found]


def row(action: str, grade: str, **extra: object) -> dict[str, object]:
    return {"action": action, "grade": grade, **extra}


def test_a_lost_capability_is_reported_even_when_the_total_improves() -> None:
    base = {
        "IC-09": row("request_remeasurement", "not_acceptable", unnecessary_hub_request=True),
        "IC-28": row("request_remeasurement", "not_acceptable", unnecessary_hub_request=True),
        "IC-20": row("request_remeasurement", "acceptable"),
    }
    new = {
        "IC-09": row("uphold_charge", "acceptable"),
        "IC-28": row("uphold_charge", "acceptable"),
        "IC-20": row("request_seller_evidence", "not_acceptable", unnecessary_seller_request=True),
    }
    out = compare(base, new, {"IC-20"})
    assert out["improved"] == ["IC-09", "IC-28"]  # two better ...
    assert out["regressed"] == ["IC-20"]  # ... cannot hide one worse
    ic20 = next(c for c in out["cases"] if c["case"] == "IC-20")
    assert ic20["lost"] == ["correct decision", "no unnecessary seller request"]
    assert ic20["known_unstable"]


def test_cases_in_one_run_only_are_listed_not_compared() -> None:
    out = compare({"IC-01": row("propose_credit", "acceptable")}, {"IC-30": row("wait", "x")})
    assert (
        out["cases"] == [] and out["only_in_base"] == ["IC-01"] and out["only_in_new"] == ["IC-30"]
    )
