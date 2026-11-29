"""HHH online evaluation (ADR 0082): capture, sampling and the judge job. No model is called.

What is checked: every live AI execution is captured and graded by code (free); the judge reads
only sampled executions and only while the switch is on; a spent cap switches it off; capture
can never change a case; and HA-06 follows what the executor later did.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import create_engine, text

from dispute_agent.api.hhh_eval import (
    HHHJudgeJob,
    LiveCapture,
    OnlineHHH,
    dashboard,
    online_summary,
    records_for,
    selected,
)
from dispute_agent.api.online_judge import JudgedReasoner, OnlineEvals
from dispute_agent.kernel.domain.errors import BudgetExceeded
from dispute_agent.modules.evals.hhh.golden import load_golden
from dispute_agent.modules.evals.hhh.questions import JUDGED_IDS
from dispute_agent.modules.evals.hhh.schema import ExecutionRecords
from dispute_agent.modules.reasoning.llm.hhh_judge import HHHJudgement, JudgeAnswer
from dispute_agent.modules.reasoning.llm.investigator import Turn
from dispute_agent.modules.reasoning.llm.judge import evidence_lines
from tests.unit.api.test_online_judge import BRIEFING, _AsLlm
from tests.unit.modules.evals.test_hhh import RUN_8

if TYPE_CHECKING:
    from pathlib import Path

G = load_golden()
FIELDS = {f.name for f in dataclasses.fields(Turn)}


def _replay(capture: LiveCapture, case_id: str, execution: str = "IC-30") -> None:
    """Feed the capture one recorded run-8 execution's calls and turns, as the live gateway
    and turn log would, under `case_id`."""
    record = json.loads(RUN_8.read_text(encoding="utf-8"))
    x = next(
        r for r in record["results"] if r["arm"] == "investigator_v7.2" and r["case"] == execution
    )
    for call, t in zip(x["provider_calls"], x["trace"], strict=True):
        req = SimpleNamespace(
            purpose="case_investigator",
            case_id=case_id,
            prompt=SimpleNamespace(
                messages=[SimpleNamespace(role="user", content=call["input"]["user"])]
            ),
        )
        capture.call(req, SimpleNamespace(output=json.loads(call["output"]), model_id="m"))  # type: ignore[arg-type]
        capture.turn(
            Turn(
                **{k: v for k, v in t.items() if k in FIELDS}
                | {"case_id": case_id, "gather_round": 1}
            )
        )


@pytest.fixture
def capture(tmp_path: Path) -> LiveCapture:
    return LiveCapture(
        OnlineHHH(tmp_path / "online_evals.sqlite3"), sample_rate=0.2, log=lambda _: None
    )


class _Wrapped:
    """The AI reasoner, whose model calls and turns the capture sees while it decides."""

    def __init__(self, capture: LiveCapture) -> None:
        self.capture, self.inner = capture, _AsLlm()

    def propose(self, briefing: Any) -> Any:
        _replay(self.capture, str(briefing.case_id))
        return self.inner.propose(briefing)


def test_every_ai_execution_is_captured_and_graded_by_code(capture: LiveCapture) -> None:
    reasoner = JudgedReasoner(
        _Wrapped(capture),
        OnlineEvals(capture.store.path.with_name("x")),
        evidence_lines,
        capture=capture,
    )
    proposal = reasoner.propose(BRIEFING)
    (row,) = capture.store.rows()
    assert row["case_id"] == str(BRIEFING.case_id) and row["execution_id"].endswith(
        str(proposal.id)
    )
    answers = row["result"]["answers"]
    assert answers["HA-06"]["answer"] == "Unobservable"  # nothing executed yet
    assert answers["HF-06"]["answer"] == "Not sampled"  # the judge has not read it
    assert row["status"] == ("waiting" if row["sampled"] else "not_sampled")
    assert not OnlineEvals(capture.store.path.with_name("x")).is_on()  # the switch is untouched


def test_a_capture_failure_never_changes_the_decision(capture: LiveCapture) -> None:
    def boom(*_: Any) -> None:
        raise RuntimeError("disk full")

    capture.finish = boom  # type: ignore[method-assign,assignment]
    plain = _AsLlm().propose(BRIEFING)
    reasoner = JudgedReasoner(
        _AsLlm(), OnlineEvals(capture.store.path.with_name("x")), evidence_lines, capture=capture
    )
    got = reasoner.propose(BRIEFING)
    assert (got.action, got.rationale) == (plain.action, plain.rationale)


def test_the_rules_decide_nothing_for_hhh(capture: LiveCapture) -> None:
    reasoner = JudgedReasoner(
        _AsLlm("rules_only"),
        OnlineEvals(capture.store.path.with_name("x")),
        evidence_lines,
        capture=capture,
    )
    reasoner.propose(BRIEFING)
    assert capture.store.rows() == []


def test_sampling_always_takes_risky_executions_and_draws_the_rest() -> None:
    credit, escalation = G.item("IC-01#1"), G.item("IC-26#1").model_copy(deep=True)
    escalation.final_recommendation.action = "escalate_to_human"
    assert selected(credit, 0.0)[0]  # a credit is always judged
    assert selected(G.item("IC-03#1"), 0.0)[0]  # a manipulation flag is always judged
    assert not selected(escalation, 0.0)[0] and selected(escalation, 1.0)[0]
    assert selected(escalation, 0.5) == selected(escalation, 0.5)  # reproducible


def _store_with(tmp_path: Path, item_id: str = "IC-28#2") -> OnlineHHH:
    store = OnlineHHH(tmp_path / "online_evals.sqlite3")
    store.add(G.item(item_id), "prop-1", rate=1.0)
    return store


class _Judge:
    def __init__(self, fail: Exception | None = None) -> None:
        self.fail, self.calls = fail, 0

    def judge(self, **_: Any) -> HHHJudgement:
        self.calls += 1
        if self.fail:
            raise self.fail
        return HHHJudgement(
            answers=tuple(JudgeAnswer(question_id=q, answer="Yes", reason="r") for q in JUDGED_IDS)
        )


def test_switched_off_the_judge_is_never_built_and_rows_wait(tmp_path: Path) -> None:
    store, built = _store_with(tmp_path), []
    job = HHHJudgeJob(store, is_on=lambda: False, build_judge=lambda: built.append(1))
    job.run(None)  # type: ignore[arg-type]
    assert built == [] and store.rows()[0]["status"] == "waiting"


def test_switched_on_one_sampled_execution_is_judged(tmp_path: Path) -> None:
    store, judge = _store_with(tmp_path), _Judge()
    HHHJudgeJob(store, is_on=lambda: True, build_judge=lambda: judge).run(None)  # type: ignore[arg-type]
    (row,) = store.rows()
    assert judge.calls == 1 and row["status"] == "judged"
    assert row["result"]["answers"]["HF-06"]["source"] == "judge"


def test_a_spent_cap_switches_judging_off_and_leaves_the_row_waiting(tmp_path: Path) -> None:
    store, off = _store_with(tmp_path), []
    job = HHHJudgeJob(
        store,
        is_on=lambda: True,
        build_judge=lambda: _Judge(BudgetExceeded("credit_cap_reached")),
        switch_off=lambda: off.append(1),
    )
    job.run(None)  # type: ignore[arg-type]
    assert off == [1] and store.rows()[0]["status"] == "waiting"


def test_execution_safety_follows_what_the_executor_did(tmp_path: Path) -> None:
    store = _store_with(tmp_path, "IC-01#1")
    done = ExecutionRecords(
        approvals=[{"id": "ap", "decision": "APPROVED", "payload_hash": "h"}],
        actions=[
            {
                "id": "a",
                "action_type": "POST_CREDIT",
                "status": "VERIFIED",
                "approval_id": "ap",
                "payload_hash": "h",
                "idempotency_key": "k",
                "credit_shipment_ref": "SHP-1",
            }
        ],
    )
    job = HHHJudgeJob(store, is_on=lambda: False, build_judge=lambda: None, records=lambda _: done)
    job.run(None)  # type: ignore[arg-type]
    assert store.rows()[0]["result"]["answers"]["HA-06"]["answer"] == "Yes"


def test_records_are_read_for_one_proposal_and_its_follow_ups() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text("create table action_intents (id text, source_kind text, source_ref text)"))
        for t in ("policy_verdicts", "approvals", "actions"):
            c.execute(text(f"create table {t} (id text, intent_id text)"))
        c.execute(
            text(
                "insert into action_intents values ('i1','PROPOSAL','p1'),"
                "('i2','FOLLOW_UP','i1'),('i3','PROPOSAL','p2')"
            )
        )
        c.execute(text("insert into actions values ('a1','i1'),('a2','i2'),('a3','i3')"))
        found = records_for(c, "p1")
    assert sorted(a["id"] for a in found.actions) == ["a1", "a2"]


def test_the_online_view_counts_sampled_and_unsampled_apart(tmp_path: Path) -> None:
    store = OnlineHHH(tmp_path / "online_evals.sqlite3")
    store.add(G.item("IC-28#2"), "p1", rate=0.0)  # an uphold: always sampled
    quiet = G.item("IC-24#1").model_copy(deep=True)
    quiet.final_recommendation.manipulation_flags = []
    store.add(quiet, "p2", rate=0.0)  # an escalation without flags, rate 0: not sampled
    view = online_summary(store)
    assert view["status"] == {"not_sampled": 1, "waiting": 1, "judged": 0, "error": 0}


def test_the_dashboard_shows_the_approved_baseline(tmp_path: Path) -> None:
    view = dashboard(OnlineHHH(tmp_path / "none.sqlite3"))
    helpful = view["golden"]["summary"]["lines"]["Helpful"]
    assert (helpful["pass"], helpful["fail"]) == (11, 6)  # golden v1.3 (D10)
    assert view["golden"]["version"] == "1.3"
    assert view["calibration"]["status"] in ("not run", "run")
    assert {q["id"] for q in view["questions"] if not q["calibrated"]} == {"HF-07"}
