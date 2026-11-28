"""Prompt v7.1 (ADR 0077): code's drift verdict and the hints' evidence labels. Free, no model.

- The scanner tool states code's own verdict, the very rule the guardrails apply, so the model
  never recomputes it (run 5, IC-28).
- Each hint says what backs it: the box's size only, too few shipments, or confirming history
  (run 5, IC-30).
- v6 and v7 see neither, so their comparisons stay exactly as evaluated.
"""

from __future__ import annotations

from typing import Any

import pytest

from dispute_agent.app import investigator_version
from dispute_agent.modules.evidence.synthetic_shipments.catalogue import catalogue
from dispute_agent.modules.evidence.synthetic_shipments.tools import VERDICT_KEY
from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway
from dispute_agent.modules.reasoning.llm.briefing_view import _comparison_view
from dispute_agent.modules.reasoning.llm.investigator import VERSION
from dispute_agent.modules.reasoning.prompt_registry import VERSION as VERSION_NAME
from dispute_agent.packs.weight_dispute.baseline import tool_contradictions
from tests.e2e.test_phase3_investigate import run
from tests.evals.investigation.test_symptoms_vs_causes import CASES, statistics
from tests.model_fixtures import valid_answer
from tests.unit.modules.reasoning.test_investigator import (
    Counting,
    call,
    engine,  # noqa: F401 - the fixture
    investigator,
    last_prompt,
)


@pytest.mark.parametrize("case_id", sorted(c for c in CASES if c != "IC-05"))
def test_the_stated_verdict_is_the_guardrail_s_own(case_id: str) -> None:
    for level in ("scanner", "hub"):
        data = statistics(case_id, level)
        if data[VERDICT_KEY] == "insufficient_data":
            assert not tool_contradictions("get_scanner_statistics", data), (case_id, level)
        else:
            assert data[VERDICT_KEY] is bool(tool_contradictions("get_scanner_statistics", data)), (
                case_id,
                level,
            )


def test_the_run5_cases_read_as_they_should() -> None:
    assert statistics("IC-28", "scanner")[VERDICT_KEY] is False  # v7 called this "high"
    assert statistics("IC-27", "scanner")[VERDICT_KEY] is True
    assert statistics("IC-25", "scanner")[VERDICT_KEY] == "insufficient_data"


class TestTheLabels:
    def value(self, case_id: str) -> dict[str, Any]:
        f = catalogue().by_ref[CASES[case_id].shipment]
        return dict(f.comparable_history or {}) | dict(f.candidate_causes or {})

    def label(self, case_id: str) -> str:
        view = _comparison_view(self.value(case_id), hints=True, hint_labels=True)
        return str(view["fits_other_packaging"][0]["evidence"])

    def test_compatibility_is_not_confirmation(self) -> None:
        assert self.label("IC-30") == "size_only"  # fits the box; never shipped in it
        assert self.label("IC-21") == "too_few_shipments"  # 4 shipments
        assert self.label("IC-09") == "confirmed_by_history"  # 8 shipments

    def test_v7_sees_the_hints_unlabelled_and_v6_not_at_all(self) -> None:
        value = self.value("IC-30")
        v7 = _comparison_view(value, hints=True)
        assert "evidence" not in v7["fits_other_packaging"][0]
        assert "fits_other_packaging" not in _comparison_view(value)


VERDICT = {
    "level": "scanner",
    VERDICT_KEY: False,
    "windows": {"last_60_days": {"this_scanner": {"share_over_1_25x_declared": "0.1"}}},
}


@pytest.mark.parametrize(("version", "shown"), [("v6", False), ("v7", False), (VERSION, True)])
def test_only_v7_1_on_reads_the_verdict(engine: Any, version: str, shown: bool) -> None:  # noqa: F811
    gateway = FakeModelGateway(
        script=[
            call("get_scanner_statistics"),
            {"step": "decide", "arguments": {}, "draft": valid_answer(action="escalate_to_human")},
        ]
    )
    tool = Counting("get_scanner_statistics", VERDICT)
    run(engine, "scanner_fault", reasoner=investigator(gateway, [], [tool], version=version))
    assert (VERDICT_KEY in last_prompt(gateway)) is shown


def test_minor_versions_are_safe_path_parts() -> None:
    for ok in ("v7", "v7.1", "v12.10"):
        assert VERSION_NAME.match(ok), ok
    for bad in ("v7..1", "v7.1/", "../v7", "v7.", "v.1", "v7.1.2", "v7/../x"):
        assert not VERSION_NAME.match(bad), bad


def test_every_investigator_arm_names_its_prompt() -> None:
    assert investigator_version("investigator") == VERSION
    assert investigator_version("investigator_v7.1") == "v7.1"
    assert investigator_version("investigator_v7") == "v7"
    assert investigator_version("investigator_v6") == "v6"
    for other in ("agent", "enriched", "investigator_vx", "investigator_v7/../x", None):
        assert investigator_version(other) is None, other


def test_relevant_is_not_necessary_and_the_grader_is_versioned() -> None:
    """D4: on a packaging case a scanner check is relevant (never penalised) but not necessary
    (not required for "consulted"); records say which grader scored them."""
    from dispute_agent.modules.evals.investigation import GRADER_VERSION, grade

    case = CASES["IC-09"]
    assert "scanner_statistics" in case.relevant
    assert "scanner_statistics" not in case.must_consult.all_of + case.must_consult.any_of
    scan = [{"step": "get_scanner_statistics", "arguments": "{}", "tool_ok": True}]
    g = grade(case, "uphold_charge", scan)
    assert g.off_target_calls == 0 and not g.consulted  # relevant, yet past shipments are needed
    assert GRADER_VERSION >= 2
