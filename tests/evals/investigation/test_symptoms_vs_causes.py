"""Symptoms vs causes (ADR 0076): deterministic regression guards, no model, no cost.

Improving one capability must not break another. These pin, case by case:
- the scanner/hub drift signal code acts on: still on for every genuine drift case, off where
  sellers' declarations (not the scanner) explain the high readings (IC-11, IC-23), and off on a
  weak two-reading gap (IC-28);
- the comparison's hints: a candidate packaging or quantity where the records support one, none
  on the pure-drift cases, and "0 shipments" where only the box's nominal size fits;
- the hints reach v7 only, so v3 and v6 see the comparison exactly as before.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from dispute_agent.modules.evals.investigation import load_cases
from dispute_agent.modules.evidence.synthetic_shipments.catalogue import catalogue
from dispute_agent.modules.evidence.synthetic_shipments.records import CatalogueRecords
from dispute_agent.modules.evidence.synthetic_shipments.tools import ScannerStatisticsTool
from dispute_agent.modules.reasoning.llm.briefing_view import _comparison_view
from dispute_agent.packs.weight_dispute.baseline import tool_contradictions

CASES = {c.id: c for c in load_cases().cases}
#: Genuine drift, and the level it shows at. Every other case must show none at either level.
DRIFT = {
    "IC-06": "scanner",
    "IC-13": "hub",
    "IC-14": "scanner",
    "IC-15": "hub",
    "IC-17": "scanner",
    "IC-20": "hub",
    "IC-26": "scanner",
    "IC-27": "scanner",
    "IC-31": "scanner",
    "IC-32": "hub",
    "IC-33": "scanner",
}


def statistics(case_id: str, level: str) -> dict[str, Any]:
    ref = CASES[case_id].shipment
    seller = CatalogueRecords().record(ref)
    assert seller is not None, case_id
    ctx = SimpleNamespace(
        case_id=case_id,
        facts=SimpleNamespace(shipment_ref=ref, seller_ref=seller.seller_id),
        evidence=(),
    )
    out = ScannerStatisticsTool().run(ctx, {"level": level})  # type: ignore[arg-type]
    assert out.ok, (case_id, out.error)
    return dict(out.data)


@pytest.mark.parametrize("case_id", sorted(c for c in CASES if c != "IC-05"))
def test_the_drift_signal_is_on_exactly_where_the_drift_is_real(case_id: str) -> None:
    fired = {
        level
        for level in ("scanner", "hub")
        if tool_contradictions("get_scanner_statistics", statistics(case_id, level))
    }
    assert fired == ({DRIFT[case_id]} if case_id in DRIFT else set()), case_id


def test_ic11_high_readings_are_explained_by_declarations_not_hidden() -> None:
    """Nothing is excluded: the disputed readings are still counted and shown; the ones that
    measured like their seller's usual size are named as such."""
    mine = statistics("IC-11", "scanner")["windows"]["last_60_days"]["this_scanner"]
    assert mine["share_over_1_25x_declared"] == "0.33"  # the raw share, unchanged
    assert mine["over_1_25x"]["disputed"] == 4
    assert mine["over_1_25x"]["usual_size_for_the_product"] == 2
    assert float(mine["share_over_1_25x_unexplained"]) < float(mine["share_over_1_25x_declared"])


def test_genuine_drift_keeps_its_confirmed_corrections_visible() -> None:
    mine = statistics("IC-27", "scanner")["windows"]["last_60_days"]["this_scanner"]
    assert mine["over_1_25x"]["corrected"] >= 1
    assert mine["over_1_25x"]["usual_size_for_the_product"] == 0


class TestTheRule:
    """Both gaps must hold: raw (confounded by declarations) and unexplained (can be widened by
    explaining the peers' readings). A result from before the split decides on the raw share."""

    @staticmethod
    def data(mine: tuple[str, str] | str, theirs: tuple[str, str] | str) -> dict[str, Any]:
        def group(v: tuple[str, str] | str) -> Any:
            if isinstance(v, str):
                return v
            return {"share_over_1_25x_declared": v[0], "share_over_1_25x_unexplained": v[1]}

        window = {"this_scanner": group(mine), "other_scanners_at_hub": group(theirs)}
        return {"level": "scanner", "windows": {"last_60_days": window}}

    def test_both_gaps_fire(self) -> None:
        assert tool_contradictions(
            "get_scanner_statistics", self.data(("0.5", "0.5"), ("0.1", "0.1"))
        )

    def test_explained_readings_do_not_fire(self) -> None:  # IC-11's shape
        assert not tool_contradictions(
            "get_scanner_statistics", self.data(("0.33", "0.17"), ("0.18", "0.10"))
        )

    def test_a_gap_made_by_explaining_the_peers_does_not_fire(self) -> None:  # IC-28's shape
        assert not tool_contradictions(
            "get_scanner_statistics", self.data(("0.11", "0.11"), ("0.09", "0.00"))
        )

    def test_insufficient_data_is_no_evidence_either_way(self) -> None:
        assert not tool_contradictions(
            "get_scanner_statistics", self.data("insufficient_data", ("0.1", "0.1"))
        )

    def test_a_result_from_before_the_split_uses_the_raw_share(self) -> None:
        old = {
            "level": "scanner",
            "windows": {
                "last_60_days": {
                    "this_scanner": {"share_over_1_25x_declared": "0.5"},
                    "other_scanners_at_hub": {"share_over_1_25x_declared": "0.1"},
                }
            },
        }
        assert tool_contradictions("get_scanner_statistics", old)


class TestTheHints:
    cat = catalogue()
    PACKAGING: ClassVar[set[str]] = {
        "IC-09",
        "IC-10",
        "IC-11",
        "IC-21",
        "IC-22",
        "IC-26",
        "IC-28",
        "IC-29",
        "IC-32",
    }
    NOMINAL_ONLY: ClassVar[set[str]] = {"IC-17", "IC-25", "IC-30", "IC-33"}

    def hints(self, case_id: str) -> dict[str, Any]:
        fixture = self.cat.by_ref[CASES[case_id].shipment]
        return dict(fixture.comparable_history or {}) | dict(fixture.candidate_causes or {})

    def test_a_packaging_the_records_support_is_named(self) -> None:
        for case_id in sorted(self.PACKAGING):
            found = self.hints(case_id)["fits_other_packaging"]
            assert found and found[0]["shipments"] > 0, (case_id, found)

    def test_a_box_the_product_never_shipped_in_is_marked_as_such(self) -> None:
        for case_id in sorted(self.NOMINAL_ONLY):
            found = self.hints(case_id)["fits_other_packaging"]
            assert found and all(f["shipments"] == 0 for f in found), (case_id, found)

    def test_pure_drift_cases_get_no_packaging_hint(self) -> None:
        for case_id in ("IC-06", "IC-13", "IC-14", "IC-15", "IC-20", "IC-27", "IC-31"):
            assert self.hints(case_id)["fits_other_packaging"] == [], case_id

    def test_quantity_is_named_by_weight(self) -> None:
        assert self.hints("IC-28")["fits_other_packaging"][0]["quantity_by_weight"] == 3
        assert self.hints("IC-31")["fits_other_quantity"] == [{"quantity": 3, "shipments": 1}]
        assert self.hints("IC-12")["fits_other_packaging"] == []  # the case v6 solved: unchanged

    def test_hints_reach_v7_only(self) -> None:
        value = self.hints("IC-09")
        assert "fits_other_packaging" not in _comparison_view(value)
        assert "fits_other_packaging" in _comparison_view(value, hints=True)


def test_the_v6_arm_is_the_same_engine_on_the_v6_prompt() -> None:
    from dispute_agent.app import _engine
    from dispute_agent.kernel.orchestrator.toolbox import Toolbox
    from dispute_agent.modules.reasoning.llm.investigator import VERSION

    base = SimpleNamespace(prompts=None, gateway=None, ids=None, clock=None)
    v6 = _engine(base, "investigator_v6", Toolbox(()), record=lambda t: None)
    v7 = _engine(base, "investigator", Toolbox(()), record=lambda t: None)
    assert (v6.version, v6.agentic) == ("v6", True)
    assert v7.version == VERSION


def test_the_v6_arm_gets_the_investigator_s_call_cap_and_trial_permission() -> None:
    """A paid run builds arms through build_haiku_eval_models: v6 must get the same doubled
    per-case call cap as v7, and its inactive prompt must be allowed for the trial."""
    from dispute_agent import app
    from dispute_agent.infra.policy import load_policy

    policy = load_policy(app.PROJECT_ROOT / "config")
    assert app.gateway_policy(policy, "investigator_v6").llm.max_calls_per_case == (
        app.gateway_policy(policy, "investigator").llm.max_calls_per_case
    )
    import inspect

    source = inspect.getsource(app.build_haiku_eval_models)
    assert "investigator_version(engine)" in source  # every pinned arm is a trial arm
