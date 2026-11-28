"""Who to ask, enforced in code (ADR 0075). Scripted model, no paid call.

- A seller request while a scanner or hub reads high and the hub has not been asked is
  rejected once with the reason, and the agent's next decision counts.
- With no drift found, or once the hub has been asked, a seller request passes.
- A hub request for a delivered parcel carries the approved audit wording, set by code.
- The enriched arm looks at the hub level when this scanner had too few readings.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from dispute_agent.kernel.domain.enums import EvidenceStatus, ProposalAction
from dispute_agent.modules.reasoning.llm.investigator import (
    InvestigatorReasoner,
    Turn,
    _audit_if_delivered,
)
from dispute_agent.packs.weight_dispute.baseline import (
    APPROVED_HUB_QUESTIONS,
    DELIVERED_AUDIT_QUESTION,
    seller_before_hub,
)
from tests.e2e.test_phase3_investigate import run
from tests.model_fixtures import PROMPTS, valid_answer
from tests.unit.modules.reasoning.test_investigator import (
    Counting,
    call,
    engine,  # noqa: F401 - the fixture
    investigator,
    last_prompt,
)

DRIFT = {
    "level": "scanner",
    "windows": {
        "last_60_days": {
            "this_scanner": {"share_over_1_25x_declared": "0.50"},
            "other_scanners_at_hub": {"share_over_1_25x_declared": "0.10"},
        }
    },
}
CLEAN = {
    "level": "scanner",
    "windows": {
        "last_60_days": {
            "this_scanner": {"share_over_1_25x_declared": "0.10"},
            "other_scanners_at_hub": {"share_over_1_25x_declared": "0.12"},
        }
    },
}
UNKNOWN = {"level": "scanner", "windows": {"last_60_days": {"this_scanner": "insufficient_data"}}}
ASK_SELLER = valid_answer(
    action="request_seller_evidence",
    action_parameters={"requested_items": ["Packaging dimensions at dispatch"]},
)
ASK_HUB = valid_answer(
    action="request_remeasurement",
    action_parameters={"remeasurement_question": "Please re-measure it."},
)


def decide(draft: dict[str, Any]) -> dict[str, Any]:
    return {"step": "decide", "arguments": {}, "draft": draft}


def briefing(*, outstanding: bool = False, hub_kind: str | None = None, menu: Any = None) -> Any:
    items = (
        [
            SimpleNamespace(
                result=SimpleNamespace(
                    requirement_key="ops.finding",
                    status=EvidenceStatus.FOUND,
                    value={"kind": hub_kind},
                )
            )
        ]
        if hub_kind
        else []
    )
    return SimpleNamespace(
        evidence=SimpleNamespace(items=items),
        contact=SimpleNamespace(remeasurement_outstanding=outstanding),
        allowed_actions=menu if menu is not None else tuple(ProposalAction),
        facts=SimpleNamespace(pack_facts={"shipment_status": "DELIVERED"}),
    )


class TestTheRule:
    found = ("this scanner reads high against its peers",)

    def test_a_drift_with_the_hub_not_asked_makes_a_seller_request_premature(self) -> None:
        reason = seller_before_hub(briefing(), self.found)
        assert reason is not None and "hub has not been asked" in reason

    def test_a_hub_reading_high_counts_too(self) -> None:
        assert seller_before_hub(briefing(), ("this hub reads high against its peers",))

    def test_no_drift_found_is_no_objection(self) -> None:
        assert seller_before_hub(briefing(), ()) is None
        assert seller_before_hub(briefing(), ("the photo shows a smaller parcel",)) is None

    def test_once_the_hub_was_asked_the_seller_may_be(self) -> None:
        assert seller_before_hub(briefing(outstanding=True), self.found) is None
        assert seller_before_hub(briefing(hub_kind="inspected"), self.found) is None

    def test_a_menu_without_the_hub_is_no_objection(self) -> None:
        menu = (ProposalAction.REQUEST_SELLER_EVIDENCE, ProposalAction.ESCALATE_TO_HUMAN)
        assert seller_before_hub(briefing(menu=menu), self.found) is None


class TestTheAuditWording:
    def test_a_delivered_parcel_gets_the_approved_audit_question(self) -> None:
        out = _audit_if_delivered(ASK_HUB, briefing())
        assert out["action_parameters"]["remeasurement_question"] == DELIVERED_AUDIT_QUESTION
        assert DELIVERED_AUDIT_QUESTION in APPROVED_HUB_QUESTIONS  # it reaches the hub verbatim

    def test_other_actions_and_other_statuses_are_untouched(self) -> None:
        assert _audit_if_delivered(ASK_SELLER, briefing()) == ASK_SELLER
        other = briefing()
        other.facts.pack_facts = {"shipment_status": "UNKNOWN"}
        assert _audit_if_delivered(ASK_HUB, other) == ASK_HUB

    def test_the_prompt_states_the_same_wording_code_sets(self) -> None:
        system = (PROMPTS / "case_investigator_agent" / "v6" / "system.md").read_text("utf-8")
        assert DELIVERED_AUDIT_QUESTION in system


def keeping(factory: Any, out: list[Any]) -> Any:
    """The reasoner factory, keeping every proposal the engine returns."""

    def built(ids: Any, clock: Any) -> Any:
        reasoner = factory(ids, clock)
        original = reasoner.propose

        def propose(briefing: Any) -> Any:
            out.append(original(briefing))
            return out[-1]

        reasoner.propose = propose
        return reasoner

    return built


def test_a_premature_seller_request_is_rejected_once_and_the_hub_is_asked(engine: Any) -> None:  # noqa: F811
    recorded: list[Turn] = []
    gateway_script: list[str | dict[str, object]] = [
        call("get_scanner_statistics"),
        decide(ASK_SELLER),
        decide(ASK_HUB),
    ]
    from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway

    gateway = FakeModelGateway(script=gateway_script)
    made: list[InvestigatorReasoner] = []
    kept: list[Any] = []
    run(
        engine,
        "scanner_fault",
        reasoner=keeping(
            investigator(
                gateway, made, [Counting("get_scanner_statistics", DRIFT)], record=recorded.append
            ),
            kept,
        ),
    )
    decisions = [t.result for t in recorded if t.step == "decide"]
    assert decisions[0].startswith("rejected: request_seller_evidence while this scanner reads")
    assert decisions[1] == "accepted"
    assert "the hub has not been asked" in last_prompt(gateway)
    asked = kept[-1]
    assert asked.action is ProposalAction.REQUEST_REMEASUREMENT
    assert asked.action_parameters.remeasurement_question == DELIVERED_AUDIT_QUESTION


def test_a_seller_request_with_a_clean_scanner_passes(engine: Any) -> None:  # noqa: F811
    from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway

    recorded: list[Turn] = []
    gateway = FakeModelGateway(script=[call("get_scanner_statistics"), decide(ASK_SELLER)])
    run(
        engine,
        "scanner_fault",
        reasoner=investigator(
            gateway, [], [Counting("get_scanner_statistics", CLEAN)], record=recorded.append
        ),
    )
    assert [t.result for t in recorded if t.step == "decide"] == ["accepted"]


def test_the_enriched_arm_looks_at_the_hub_when_the_scanner_is_unknown(engine: Any) -> None:  # noqa: F811
    from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway

    scanner = Counting("get_scanner_statistics", UNKNOWN)
    tools = [Counting("search_past_shipments"), scanner, Counting("search_past_disputes")]
    gateway = FakeModelGateway(script=[decide(valid_answer(action="escalate_to_human"))])
    run(engine, "scanner_fault", reasoner=investigator(gateway, [], tools, agentic=False))
    assert scanner.calls == 2
    prompt = last_prompt(gateway)
    assert '"level": "hub"' in prompt and "T1.4:" in prompt
