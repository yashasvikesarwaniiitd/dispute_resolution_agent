"""Prompt v7.2 (ADR 0078): tool reliability. Free, no model.

- Code knows the disputed parcel's product: the search defaults to it, naming it is dropped,
  another product needs a reason (or is refused before the tool runs), and the result flags
  any conflict with the parcel.
- Earlier prompts (v6, v7, v7.1) see neither the new argument nor the new field.
- Semantic argument checks read the trace alone, so they also run on production traces.
- Repeated samples get their own traces.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from dispute_agent.api.eval_traces import _ids, _sample
from dispute_agent.modules.evals.investigation import argument_issues
from dispute_agent.modules.evidence.synthetic_shipments.records import CatalogueRecords
from dispute_agent.modules.evidence.synthetic_shipments.tools import CONFLICT_KEY, PastShipmentsTool
from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway
from dispute_agent.modules.reasoning.llm import investigator as engine_module
from dispute_agent.modules.reasoning.llm.investigator import (
    VERSION,
    _own_product,
    _own_product_first,
    _parcel_product,
)
from tests.e2e.test_phase3_investigate import run
from tests.evals.investigation.test_symptoms_vs_causes import CASES
from tests.model_fixtures import valid_answer
from tests.unit.modules.reasoning.test_investigator import (
    Counting,
    call,
    engine,  # noqa: F401 - the fixture
    investigator,
    last_prompt,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from investigation_eval_matched import samples  # type: ignore[import-not-found]

ACCEPTED = "sku_id: LL-HONEY, LL-TEA-TIN = this parcel; packaging_id: any; limit: 1-10"


class TestTheProductRule:
    def test_code_reads_the_parcel_s_product_from_its_own_line(self) -> None:
        assert _parcel_product(ACCEPTED) == "LL-TEA-TIN"
        assert _parcel_product("packaging_id: any") is None

    def test_v7_2_names_the_default_first_and_unambiguously(self) -> None:
        line = _own_product_first(ACCEPTED)
        assert line.startswith("sku_id: omit it - this parcel's product, LL-TEA-TIN")
        assert "another product only with other_product_reason: LL-HONEY" in line

    def test_naming_the_parcel_s_own_product_is_simply_dropped(self) -> None:
        assert _own_product({"sku_id": "LL-TEA-TIN", "quantity": 3}, "LL-TEA-TIN") == (
            {"quantity": 3},
            "",
        )

    def test_another_product_needs_a_reason(self) -> None:
        _, refused = _own_product({"sku_id": "LL-HONEY"}, "LL-TEA-TIN")
        assert refused.startswith("not run: LL-HONEY is not this parcel's product (LL-TEA-TIN)")
        reasoned = {"sku_id": "LL-HONEY", "other_product_reason": "same box, similar size"}
        assert _own_product(reasoned, "LL-TEA-TIN") == (reasoned, "")

    def test_another_product_can_be_forbidden_outright(self, monkeypatch: Any) -> None:
        monkeypatch.setattr(engine_module, "ALLOW_OTHER_PRODUCT_SEARCH", False)
        reasoned = {"sku_id": "LL-HONEY", "other_product_reason": "why not"}
        assert "not permitted" in _own_product(reasoned, "LL-TEA-TIN")[1]


class WithAccepted(Counting):
    def accepted_values(self, ctx: Any) -> str:
        return ACCEPTED


@pytest.mark.parametrize(("version", "runs"), [("v7.1", 1), (VERSION, 0)])
def test_v7_2_refuses_an_unreasoned_other_product_search_before_the_tool_runs(
    engine: Any,  # noqa: F811
    version: str,
    runs: int,
) -> None:
    tool = WithAccepted("search_past_shipments")
    gateway = FakeModelGateway(
        script=[
            call("search_past_shipments", sku_id="LL-HONEY", packaging_id="PKG-LL-BOX-M"),
            {"step": "decide", "arguments": {}, "draft": valid_answer(action="escalate_to_human")},
        ]
    )
    run(engine, "scanner_fault", reasoner=investigator(gateway, [], [tool], version=version))
    assert tool.calls == runs
    prompt = last_prompt(gateway)
    assert ("not run: LL-HONEY is not this parcel's product" in prompt) is (runs == 0)
    assert ("other_product_reason" in prompt) is (runs == 0)  # v7.1 is never shown the argument


def search(case_id: str, **args: Any) -> dict[str, Any]:
    ref = CASES[case_id].shipment
    seller = CatalogueRecords().record(ref)
    assert seller is not None
    ctx = SimpleNamespace(
        case_id=case_id, facts=SimpleNamespace(shipment_ref=ref, seller_ref=seller.seller_id)
    )
    out = PastShipmentsTool().run(ctx, args)  # type: ignore[arg-type]
    assert out.ok, out.error
    return dict(out.data)


def test_the_tool_flags_run_6_s_ic28_search_and_not_the_right_one() -> None:
    wrong = search("IC-28", sku_id="LL-HONEY", packaging_id="PKG-LL-BOX-M")
    assert wrong[CONFLICT_KEY] == [
        "product LL-HONEY is not this parcel's product (LL-TEA-TIN)",
        "no matches for LL-HONEY: they say nothing about LL-TEA-TIN",
    ]
    right = search("IC-28", packaging_id="PKG-LL-BOX-M")
    assert right[CONFLICT_KEY] == [] and right["stats"]["sample_size"] >= 5


class TestTheArgumentChecks:
    """Read from the trace alone: usable on production traces as well as in evaluation."""

    def test_run_6_s_ic28_trajectory_is_caught(self) -> None:
        wrong = search("IC-28", sku_id="LL-HONEY", packaging_id="PKG-LL-BOX-M")
        import json

        turns = [
            {
                "step": "search_past_shipments",
                "tool_ok": True,
                "result": json.dumps({"ok": True, "data": wrong}),
            }
        ]
        assert argument_issues(turns) == ["other_product_search", "empty_search_not_refined"]

    def test_a_refused_search_and_an_unasked_hub(self) -> None:
        turns: list[dict[str, Any]] = [
            {
                "step": "search_past_shipments",
                "tool_ok": False,
                "result": "not run: LL-HONEY is not this parcel's product (LL-TEA-TIN). Omit...",
            },
            {
                "step": "get_scanner_statistics",
                "arguments": "{}",
                "result": '{"windows": {"last_60_days": {"this_scanner": "insufficient_data"}}}',
            },
        ]
        assert argument_issues(turns) == ["other_product_refused", "hub_not_checked"]

    def test_a_refined_search_and_a_checked_hub_are_clean(self) -> None:
        turns = [
            {"step": "search_past_shipments", "result": '{"matched": 0}'},
            {"step": "search_past_shipments", "result": '{"matched": 7}'},
            {
                "step": "get_scanner_statistics",
                "arguments": "{}",
                "result": '"this_scanner": "insufficient_data"',
            },
            {"step": "get_scanner_statistics", "arguments": '{"level": "hub"}', "result": "{}"},
        ]
        assert argument_issues(turns) == []


def test_repeated_samples_are_expanded_and_traced_apart() -> None:
    assert samples(["IC-12*2", "IC-27"]) == [("IC-12", 1), ("IC-12", 2), ("IC-27", 0)]
    one, _ = _ids("run", "IC-12", "investigator" + _sample({"sample": 1}))
    two, _ = _ids("run", "IC-12", "investigator" + _sample({"sample": 2}))
    plain, _ = _ids("run", "IC-12", "investigator" + _sample({}))
    assert len({one, two, plain}) == 3
    assert plain == _ids("run", "IC-12", "investigator")[0]  # an unrepeated run keeps its ids
