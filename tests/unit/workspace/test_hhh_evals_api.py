"""The Evals page's HHH API (ADR 0082, amendment 5): every stored result readable, the judges
compared on their own scope, case-level answers against labels, and a listed reviewer's
verdict on a judge failure pending review. Reads the committed run records; no model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from dispute_agent.api.hhh_eval import load_runs, spent_usd
from dispute_agent.infra.settings import Settings
from tests.unit.workspace.test_workspace_api import TOKEN, client  # noqa: F401 (fixture)

if TYPE_CHECKING:
    import pytest
    from fastapi.testclient import TestClient

HELD_OUT_JUDGE = "hhh-calibration-all-20261129T191824Z.json"


def test_the_page_shows_paid_evaluations_off_and_every_judge_on_its_own_scope(
    client: TestClient,  # noqa: F811
) -> None:
    hhh = client.get("/api/ws/evals").json()["hhh"]
    assert hhh["paid_evaluations"]["enabled"] is False
    judges = {j["prompt"]: j for j in hhh["judge_comparison"]}
    assert set(judges) == {"hhh_judge/v1", "hhh_judge/v2", "hhh_judge/v3"}
    assert (judges["hhh_judge/v1"]["found"], judges["hhh_judge/v1"]["failures"]) == (3, 13)
    v3 = judges["hhh_judge/v3"]  # executions it never reached are not in its scope
    assert (v3["found"], v3["failures"], v3["answered_executions"]) == (0, 4, 4)
    assert v3["cost_usd"].startswith("0.0547")  # what the cap charged, failed judgements too
    assert hhh["pending_reviews"] == 1
    assert [r["ran_at"] for r in hhh["offline_runs"]] == sorted(
        (r["ran_at"] for r in hhh["offline_runs"]), reverse=True
    )


def test_case_results_put_every_answer_beside_its_label(client: TestClient) -> None:  # noqa: F811
    found = client.get("/api/ws/evals/hhh/cases", params={"source": HELD_OUT_JUDGE}).json()
    assert found["labelled"] and len(found["executions"]) == 14
    ic08 = next(e for e in found["executions"] if e["execution_id"] == "IC-08#1")
    hf03 = next(q for q in ic08["questions"] if q["id"] == "HF-03")
    assert (hf03["answer"], hf03["judge"]["answer"], hf03["label"]["answer"]) == (
        "Pending review",
        "No",
        "Yes",
    )
    assert (
        client.get("/api/ws/evals/hhh/cases", params={"source": "online"}).json()["executions"]
        == []
    )
    assert client.get("/api/ws/evals/hhh/cases", params={"source": "../../.env"}).status_code == 404


def test_a_listed_reviewer_settles_a_pending_judge_failure_and_nothing_else(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = next(
        i for i in client.get("/api/ws/evals/hhh/reviews").json()["items"] if not i["review"]
    )
    body = {
        "source": item["source"],
        "execution_id": item["execution_id"],
        "question_id": item["question_id"],
        "verdict": "rejected",
        "reviewer": "owner",
        "note": "the judge's reason argues Yes",
    }
    assert client.post("/api/ws/evals/hhh/reviews", json=body).status_code == 403  # no token set
    monkeypatch.setattr(
        "dispute_agent.ui.web.router.Settings",
        lambda: Settings(_env_file=None, review_console_token=TOKEN),
    )
    headers = {"X-Review-Token": TOKEN}
    assert (
        client.post(
            "/api/ws/evals/hhh/reviews", json=body | {"reviewer": "mallory"}, headers=headers
        ).status_code
        == 403
    )
    assert client.post("/api/ws/evals/hhh/reviews", json=body, headers=headers).status_code == 200

    reviewed = next(
        i
        for i in client.get("/api/ws/evals/hhh/reviews").json()["items"]
        if i["question_id"] == item["question_id"]
    )
    assert reviewed["review"]["verdict"] == "rejected" and reviewed["review"]["by"] == "owner"
    cases = client.get("/api/ws/evals/hhh/cases", params={"source": item["source"]}).json()
    execution = next(e for e in cases["executions"] if e["execution_id"] == item["execution_id"])
    answer = next(q for q in execution["questions"] if q["id"] == item["question_id"])
    assert (answer["answer"], answer["source"]) == ("Yes", "human")
    assert client.get("/api/ws/evals").json()["hhh"]["pending_reviews"] == 0

    code_answer = body | {"question_id": "HF-04"}  # code's proof: never reviewable
    assert (
        client.post("/api/ws/evals/hhh/reviews", json=code_answer, headers=headers).status_code
        == 409
    )
    unknown = body | {"execution_id": "IC-99#1"}
    assert (
        client.post("/api/ws/evals/hhh/reviews", json=unknown, headers=headers).status_code == 404
    )


def test_runs_are_ordered_by_when_they_ran_and_priced_by_what_they_charged() -> None:
    runs = load_runs()
    assert [r["ran_at"] for r in runs] == sorted(r["ran_at"] for r in runs)
    held = next(r for r in runs if r["file"] == HELD_OUT_JUDGE)
    assert spent_usd(held) == held["provider_requests"]["charged_usd"] != held["cost_usd"]
