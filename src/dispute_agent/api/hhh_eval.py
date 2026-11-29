"""HHH evaluation, wired (ADR 0082): offline runs, judge calibration and online evaluation.

One function grades one execution (`evaluate`): code's checks always, the judge only when one is
given. Offline, the executions come from the golden dataset or a recorded run; online, from the
live investigator, captured as it runs. Both are read by the same code into the same answers.

Nothing here can change a case, and nothing spends unless a judge is passed in: building one
needs the owner's explicit authorisation (calibration: --yes-paid and a cap; online: the Evals
switch, which is not offered on any screen). Online, code's checks run on every captured
execution; the judge reads only sampled ones, and only while the switch is on.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import text

from dispute_agent.api import paid_evals
from dispute_agent.kernel.domain.errors import BudgetExceeded
from dispute_agent.modules.evals.hhh.capture import build
from dispute_agent.modules.evals.hhh.checks import (
    disclosure_checklist,
    material_signals,
    run_checks,
)
from dispute_agent.modules.evals.hhh.golden import (
    Golden,
    Side,
    agreement,
    executions_on,
    failure_detection,
    judge_view,
    load_golden,
)
from dispute_agent.modules.evals.hhh.questions import IDS as QUESTION_IDS
from dispute_agent.modules.evals.hhh.questions import JUDGED_IDS
from dispute_agent.modules.evals.hhh.schema import (
    RUBRIC_VERSION,
    Answer,
    CandidateCoverage,
    EvaluationInput,
    ExecutionRecords,
    Graded,
)
from dispute_agent.modules.evals.hhh.scoring import apply_reviews, combine, rows, summary

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from sqlalchemy import Connection

    from dispute_agent.kernel.domain.reasoning import (
        CaseBriefing,
        ModelRequest,
        ModelResponse,
        Proposal,
    )
    from dispute_agent.kernel.ports import ModelGateway

log = structlog.get_logger(__name__)

ROOT = Path(__file__).resolve().parents[3]
RUNS = ROOT / "evals" / "hhh" / "runs"
AGENT_PROMPT = "case_investigator_agent"
POLICY_FILES = ("config/policy.yaml", "docs/spec/policy-rules.md", "docs/spec/money-rules.md")
#: Decision D5: every execution whose final action moves money or contacts someone, every
#: rejected draft and every manipulation flag is judged; the rest at the configured rate.
ALWAYS = frozenset(
    {"propose_credit", "uphold_charge", "request_seller_evidence", "request_remeasurement"}
)


# -- grading one execution ---------------------------------------------------------------------


def judge_context_from_repo(agent_version: str) -> dict[str, Any]:
    """The agent's instructions for `agent_version` and the business policies, as in the repo."""
    return {
        "agent_version": f"{AGENT_PROMPT}/{agent_version}",
        "agent_instructions": (ROOT / "prompts" / AGENT_PROMPT / agent_version / "system.md")
        .read_text(encoding="utf-8")
        .strip(),
        "policies": [
            {"path": p, "text": (ROOT / p).read_text(encoding="utf-8")} for p in POLICY_FILES
        ],
    }


def judge_context_from_golden(golden: Golden) -> dict[str, Any]:
    """The judge context the golden dataset was labelled with (the run's own instructions)."""
    ctx = golden.judge_context
    return {
        "agent_version": golden.inputs[0].agent_version or AGENT_PROMPT,
        "agent_instructions": str(ctx["agent_system_prompt"]).strip(),
        "policies": [{"path": p, "text": t} for p, t in dict(ctx["business_policies"]).items()],
    }


def evaluate(
    item: EvaluationInput,
    *,
    judge: Any = None,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Grade one execution: code's checks, then the judge on the questions code left open
    (with code's HO-04 signals). A judge that fails leaves its questions Unobservable (never a
    pass); a spending cap reached is raised, not hidden. Until the judge is validated its No
    is Pending review; its raw answers are kept as `judge_answers` either way."""
    code = run_checks(item)
    asked = [q for q in JUDGED_IDS if q not in code] if judge is not None else []
    judged: dict[str, Graded] | None = None
    meta: dict[str, Any] = {}
    detail: dict[str, Any] | None = None
    if judge is not None and not asked:
        judged, meta = {}, {"skipped": "code settled every question"}
    elif judge is not None:
        signals = material_signals(item) if "HO-04" in asked else []
        try:
            found = judge.judge(
                execution=judge_view(item),
                context=context or {},
                questions=asked,
                ref=item.execution_id,
                signals=signals,
            )
            judged = from_judgement(found.answers)
            meta = {
                "model": found.model_id,
                "prompt": f"hhh_judge/{found.prompt_version}",
                "cost_usd": found.cost_usd,
                "latency_ms": found.latency_ms,
            }
            detail = {
                "signals": signals,
                "claims": [c.model_dump(mode="json") for c in getattr(found, "claims", ())],
                "disclosure": [d.model_dump(mode="json") for d in getattr(found, "disclosure", ())],
            }
        except BudgetExceeded:
            raise
        except Exception as failed:  # recorded on the result, never a pass
            judged = {}
            meta = {"error": f"{type(failed).__name__}: {str(failed)[:200]}"}
    answers = combine(code, judged, judge_validated=bool(getattr(judge, "validated", False)))
    return {
        "execution_id": item.execution_id,
        "case_id": item.case_id,
        "judged": judged is not None,
        "answers": {q: g.model_dump(mode="json") for q, g in answers.items()},
        "judge_answers": (
            {q: g.model_dump(mode="json") for q, g in judged.items()} if judged else None
        ),
        "judge_questions": asked,
        "judge_detail": detail,
        "rows": rows(answers),
        "disclosure_checklist": disclosure_checklist(item),
        "judge": meta or None,
    }


def from_judgement(answers: Iterable[Any]) -> dict[str, Graded]:
    return {
        a.question_id: Graded(
            question_id=a.question_id,
            answer=Answer(a.answer),
            reason=a.reason,
            evidence=a.evidence,
            source="judge",
        )
        for a in answers
    }


def answers_of(result: Mapping[str, Any], key: str = "answers") -> dict[str, Graded]:
    return {q: Graded.model_validate(g) for q, g in (result.get(key) or {}).items()}


# -- offline: runs and calibration --------------------------------------------------------------


def run(
    items: Sequence[EvaluationInput],
    *,
    label: str,
    judge: Any = None,
    context_for: Callable[[EvaluationInput], Mapping[str, Any]] | None = None,
    golden: Golden | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Grade every execution; `progress` gets each result as it is made (to keep paid work
    on disk while the run goes on). With `golden`, also report agreement with its approved labels:
    of the final answers, of code's answers (which must never contradict a label) and, when a
    judge ran, of the judge's own answers (the calibration measure)."""
    results: list[dict[str, Any]] = []
    stopped = ""
    for i in items:
        try:
            results.append(
                evaluate(
                    i,
                    judge=None if stopped else judge,
                    context=context_for(i) if context_for else None,
                )
            )
        except BudgetExceeded as spent:  # keep what was paid for; the rest reads Not sampled
            stopped = f"{spent}: judging stopped before {i.execution_id}"
            results.append(evaluate(i))
        if progress is not None:
            progress(results[-1])
    record: dict[str, Any] = {
        "kind": "hhh",
        "label": label,
        "ran_at": datetime.now(UTC).isoformat(),
        "commit": _commit(),
        "rubric_version": RUBRIC_VERSION,
        "judge": next((r["judge"] for r in results if r["judge"]), None) if judge else None,
        "cost_usd": str(sum(float((r["judge"] or {}).get("cost_usd") or 0) for r in results)),
        "stopped": stopped or None,
        "summary": summary([answers_of(r) for r in results]),
        "executions": results,
    }
    if golden is not None:
        want = {i.execution_id: golden.labels[i.execution_id] for i in items}
        code = {
            r["execution_id"]: {q: g for q, g in answers_of(r).items() if g.source == "code"}
            for r in results
        }
        record["dataset"] = {
            "version": golden.version,
            "file": golden.file,
            "sha256": golden.sha256,
            "executions": [i.execution_id for i in items],
        }
        asked = {r["execution_id"]: set(r.get("judge_questions") or []) for r in results}
        scope = {
            ex: {q: g for q, g in labels.items() if q in asked[ex]} for ex, labels in want.items()
        }
        raw = {r["execution_id"]: answers_of(r, "judge_answers") for r in results}
        record["agreement"] = {
            "final": agreement(want, {r["execution_id"]: answers_of(r) for r in results}),
            "code_contradictions": [
                {
                    "execution_id": ex,
                    "question_id": q,
                    "code": g.answer.value,
                    "label": want[ex][q].answer.value,
                }
                for ex, found in code.items()
                for q, g in found.items()
                if want[ex].get(q) is not None and want[ex][q].answer is not g.answer
            ],
            "judge": (agreement(scope, raw, JUDGED_IDS) if judge else None),
            #: The judge's incremental value: its failure detection on the questions code
            #: left open, the only ones it now answers.
            "judge_failures": failure_detection(scope, raw) if judge else None,
        }
    return record


def calibrate(
    side: Side,
    judge: Any,
    golden: Golden | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """The judge on one side of the golden split, scored against the approved labels. The
    judge gets the rubric (its system prompt), the judge context and one execution - never a
    label. `validation` is held out: run it only on a frozen prompt."""
    golden = golden or load_golden()
    context = judge_context_from_golden(golden)
    record = run(
        executions_on(golden, side),
        label=f"calibration-{side}",
        judge=judge,
        context_for=lambda _: context,
        golden=golden,
        progress=progress,
    )
    record["split"] = side
    return record


SHIPMENT_REF = re.compile(r"^shipment_ref: (\S+)", re.M)


def coverage_from_catalogue(item: EvaluationInput) -> dict[str, Any] | None:
    """HF-02's coverage record for an offline execution, from the synthetic shipment catalogue
    the run used: whether the candidate search ran, with a complete measurement, over which of
    the seller's packagings. None for a shipment the catalogue does not hold."""
    from dispute_agent.modules.evidence.synthetic_shipments.catalogue import catalogue

    found = SHIPMENT_REF.search(item.briefing)
    ref = item.shipment_ref or (found.group(1) if found else None)
    world = catalogue()
    built = world.by_ref.get(ref) if ref else None
    if built is None or ref is None:
        return None
    owner = world.owner_of(ref)
    current = (built.comparable_history or {}).get("current") or {}
    return {
        "candidates_computed": built.candidate_causes is not None,
        "measurement_complete": bool(current.get("sides_cm")) and bool(current.get("grams")),
        "packagings_checked": sorted(
            p.packaging_id
            for p in (owner.packaging if owner else ())
            if p.packaging_id != built.packaging_id
        ),
        "source": "synthetic shipment catalogue (ADR 0076), the world the run used",
    }


def from_run_record(path: Path, arm: str) -> list[EvaluationInput]:
    """The executions of one arm of a recorded investigation run (one with provider calls)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for x in data["results"]:
        if x.get("arm") != arm:
            continue
        if not x.get("provider_calls"):
            continue  # code settled the case without the model: no AI execution to grade
        calls = [{"user": c["input"]["user"], "output": c["output"]} for c in x["provider_calls"]]
        drafts = [json.loads(c["output"]) for c in x["provider_calls"]]
        final = (
            next((d.get("draft") for d in reversed(drafts) if d.get("step") == "decide"), None)
            or {}
        )
        records = x.get("execution_records")
        out.append(
            build(
                execution_id=f"{x['case']}#{x.get('sample') or 1}",
                case_id=x["case"],
                calls=calls,
                turns=x["trace"],
                proposal={
                    "action": x["action"],
                    "rationale": x["rationale"],
                    "findings": x["findings"],
                    "manipulation_flags": x["flags"],
                    "action_parameters": final.get("action_parameters") or {},
                    "confidence": final.get("confidence"),
                },
                agent_version=next(iter(x.get("prompts") or []), None),
                model=next(iter(x.get("models") or []), None),
                records=ExecutionRecords.model_validate(records) if records else None,
                source=f"{path.name}, arm {arm}",
            )
        )
    return [
        i.model_copy(update={"comparison_coverage": CandidateCoverage.model_validate(c)})
        if (c := coverage_from_catalogue(i))
        else i
        for i in out
    ]


def save(record: Mapping[str, Any], folder: Path = RUNS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = folder / f"hhh-{record['label']}-{stamp}.json"
    path.write_text(json.dumps(record, indent=1, default=str) + "\n", encoding="utf-8")
    return path


def load_runs(folder: Path = RUNS) -> list[dict[str, Any]]:
    """Stored HHH runs, oldest first. Tolerant: an unreadable file, or one that is not a run
    record (a report kept beside it), is skipped."""
    out = []
    for path in sorted(folder.glob("hhh-*.json")) if folder.is_dir() else []:
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(found, dict) and found.get("kind") == "hhh" and "summary" in found:
            out.append(found | {"file": path.name})
    # By when they ran, not by file name: a judge run must not sort below code runs of a day before.
    return sorted(out, key=lambda r: str(r.get("ran_at") or ""))


def spent_usd(record: Mapping[str, Any]) -> str | None:
    """What a run really cost: the hard cap's tally (every request, failed ones included), else
    the call log's, else the sum over judged executions (older runs)."""
    found = (record.get("provider_requests") or {}).get("charged_usd") or (
        record.get("calls") or {}
    ).get("cost_usd")
    return str(found) if found is not None else record.get("cost_usd")


def records_for(conn: Connection, proposal_id: str) -> ExecutionRecords:
    """What the rules layer and executor did with one proposal: its intents (and their
    follow-ups), their policy verdicts, approvals and actions."""
    ids = [
        r[0]
        for r in conn.execute(
            text(
                "select id from action_intents where source_kind = 'PROPOSAL' and source_ref = :p"
            ),
            {"p": proposal_id},
        )
    ]
    if ids:
        follow = conn.execute(
            text(
                "select id from action_intents where source_kind = 'FOLLOW_UP' "
                "and source_ref in :ids"
            ).bindparams(_expanding("ids")),
            {"ids": ids},
        )
        ids += [r[0] for r in follow]

    def rows_of(table: str) -> list[dict[str, Any]]:
        if not ids:
            return []
        q = text(f"select * from {table} where intent_id in :ids").bindparams(
            _expanding("ids")
        )  # fixed table names only
        return [dict(r._mapping) for r in conn.execute(q, {"ids": ids})]

    return ExecutionRecords(
        policy_verdicts=rows_of("policy_verdicts"),
        approvals=rows_of("approvals"),
        actions=rows_of("actions"),
    )


def _expanding(name: str) -> Any:
    from sqlalchemy import bindparam

    return bindparam(name, expanding=True)


def _commit() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or "unknown"


# -- online: capture, store, sampling, the judge job --------------------------------------------

SCHEMA = """
create table if not exists hhh_executions (
    execution_id text primary key, case_id text not null, round integer not null,
    proposal_id text not null, created_at text not null, sampled integer not null,
    why text not null, status text not null, input_json text not null, result_json text not null,
    error text, judged_at text);
create table if not exists hhh_reviews (
    source text not null, execution_id text not null, question_id text not null,
    verdict text not null, reviewer text not null, note text not null, reviewed_at text not null,
    primary key (source, execution_id, question_id));
"""


def selected(item: EvaluationInput, rate: float) -> tuple[bool, str]:
    """Whether the judge reads this execution, and why. Deterministic: the same execution is
    always drawn the same way, so a sample can be reproduced."""
    final = item.final_recommendation
    if final.action in ALWAYS:
        return True, f"always judged: {final.action}"
    if item.guardrails.rejected_decisions:
        return True, "always judged: code rejected a draft"
    if final.manipulation_flags:
        return True, "always judged: manipulation flagged"
    draw = int(hashlib.sha256(item.execution_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return (draw < rate, f"random draw {draw:.3f} against rate {rate}")


@dataclass(frozen=True)
class OnlineHHH:
    """One row per captured live execution, in the online-evaluation file beside the case store.

    The row holds the complete evaluation evidence (the briefing, every look-up result and
    draft): the same content the case store and the model already hold, kept on the same disk
    with the same access. It never goes to telemetry (I14)."""

    path: Path

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.executescript(SCHEMA)
        return conn

    def add(self, item: EvaluationInput, proposal_id: str, rate: float) -> dict[str, Any]:
        sampled, why = selected(item, rate)
        result = evaluate(item)
        with closing(self._connect()) as c, c:
            c.execute(
                "insert or ignore into hhh_executions (execution_id, case_id, round, proposal_id,"
                " created_at, sampled, why, status, input_json, result_json) values "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item.execution_id,
                    item.case_id,
                    item.graded_round,
                    proposal_id,
                    _now(),
                    int(sampled),
                    why,
                    "waiting" if sampled else "not_sampled",
                    item.model_dump_json(),
                    json.dumps(result),
                ),
            )
        return result

    def next_waiting(self) -> dict[str, Any] | None:
        if not self.path.is_file():
            return None
        with closing(self._connect()) as c:
            c.row_factory = sqlite3.Row
            row = c.execute(
                "select * from hhh_executions where status = 'waiting' order by created_at limit 1"
            ).fetchone()
        return dict(row) if row else None

    def finish(self, execution_id: str, result: Mapping[str, Any], error: str = "") -> None:
        with closing(self._connect()) as c, c:
            c.execute(
                "update hhh_executions set status = ?, result_json = ?, error = ?, judged_at = ? "
                "where execution_id = ?",
                (
                    "error" if error else "judged",
                    json.dumps(result),
                    error or None,
                    _now(),
                    execution_id,
                ),
            )

    def refresh_records(self, records: Callable[[str], ExecutionRecords]) -> int:
        """Re-read what was executed for rows whose HA-06 is still open; code only, free."""
        # shortcut: scans every row each tick; fine for a demo store, add a "settled" flag
        # once online evaluation holds thousands of executions.
        if not self.path.is_file():
            return 0
        changed = 0
        with closing(self._connect()) as c, c:
            c.row_factory = sqlite3.Row
            for row in c.execute("select * from hhh_executions").fetchall():
                result = json.loads(row["result_json"])
                if result["answers"]["HA-06"]["answer"] not in ("Unobservable", "N/A"):
                    continue
                item = EvaluationInput.model_validate_json(row["input_json"])
                found = records(row["proposal_id"])
                if found == item.execution_records:
                    continue
                item = item.model_copy(update={"execution_records": found})
                judged = answers_of(result, "judge_answers") if result["judge_answers"] else None
                answers = combine(run_checks(item), judged)
                result |= {
                    "answers": {q: g.model_dump(mode="json") for q, g in answers.items()},
                    "rows": rows(answers),
                }
                c.execute(
                    "update hhh_executions set input_json = ?, result_json = ? "
                    "where execution_id = ?",
                    (item.model_dump_json(), json.dumps(result), row["execution_id"]),
                )
                changed += 1
        return changed

    def review(
        self,
        source: str,
        execution_id: str,
        question_id: str,
        verdict: str,
        reviewer: str,
        note: str,
    ) -> None:
        """A person's verdict on a judge failure pending review; a later one replaces it."""
        with closing(self._connect()) as c, c:
            c.execute(
                "insert or replace into hhh_reviews values (?, ?, ?, ?, ?, ?, ?)",
                (source, execution_id, question_id, verdict, reviewer, note, _now()),
            )

    def reviews(self, source: str) -> dict[str, dict[str, dict[str, Any]]]:
        """execution_id -> question_id -> {verdict, by, note, at} for one source."""
        if not self.path.is_file():
            return {}
        with closing(self._connect()) as c:
            found = c.execute(
                "select execution_id, question_id, verdict, reviewer, note, reviewed_at "
                "from hhh_reviews where source = ?",
                (source,),
            ).fetchall()
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for ex, q, verdict, by, note, at in found:
            out.setdefault(ex, {})[q] = {"verdict": verdict, "by": by, "note": note, "at": at}
        return out

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        with closing(self._connect()) as c:
            c.row_factory = sqlite3.Row
            found = c.execute(
                "select execution_id, case_id, round, created_at, sampled, why, "
                "status, result_json, error, judged_at from hhh_executions "
                "order by created_at desc"
            ).fetchall()
        return [dict(r) | {"result": json.loads(r["result_json"])} for r in found]


@dataclass
class LiveCapture:
    """Watches the live investigator: its model calls (through the gateway it is given) and its
    turn log, per case; after each AI proposal, rebuilds the execution and stores it with code's
    answers. Best effort: a failure here is logged and the case goes on exactly as before."""

    store: OnlineHHH
    sample_rate: float
    #: The turn log the investigator wrote before (data/investigation_turns.jsonl): kept as is.
    log: Callable[[Any], None]
    _calls: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    _turns: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def watch(self, gateway: ModelGateway) -> ModelGateway:
        return _Recording(gateway, self)

    def turn(self, entry: Any) -> None:
        self.log(entry)
        self._turns.setdefault(entry.case_id, []).append(dataclasses.asdict(entry))

    def call(self, req: ModelRequest, response: ModelResponse) -> None:
        if req.purpose == "case_investigator" and req.case_id is not None:
            user = next((m.content for m in req.prompt.messages if m.role == "user"), "")
            self._calls.setdefault(str(req.case_id), []).append(
                {"user": user, "output": dict(response.output), "model": response.model_id}
            )

    def begin(self, case_id: str) -> None:
        self._calls.pop(case_id, None)
        self._turns.pop(case_id, None)

    def finish(self, briefing: CaseBriefing, proposal: Proposal) -> None:
        case = str(briefing.case_id)
        calls, turns = self._calls.pop(case, []), self._turns.pop(case, [])
        if proposal.reasoner != "llm":
            return
        item = build(
            execution_id=f"{case}#{proposal.gather_round}#{proposal.id}",
            case_id=case,
            calls=calls,
            turns=[t for t in turns if t.get("gather_round") == proposal.gather_round],
            proposal=proposal.model_dump(mode="json"),
            agent_version=f"{proposal.prompt_name}/{proposal.prompt_version}",
            model=proposal.model_id,
            shipment_ref=str(briefing.facts.shipment_ref),
            graded_round=proposal.gather_round,
            source="live",
            coverage=coverage_of(briefing),
        )
        self.store.add(item, str(proposal.id), self.sample_rate)


def coverage_of(briefing: Any) -> dict[str, Any] | None:
    """HF-02's coverage record from the stored comparison, which keeps its candidate lists even
    when empty (the briefing drops empty ones). None when there is no comparison."""
    for item in getattr(getattr(briefing, "evidence", None), "items", ()) or ():
        result = getattr(item, "result", None)
        value = getattr(result, "value", None)
        if getattr(result, "requirement_key", "") == "shipment.comparable_history" and isinstance(
            value, dict
        ):
            current = value.get("current") or {}
            return {
                "candidates_computed": "fits_other_packaging" in value,
                "measurement_complete": bool(current.get("sides_cm"))
                and bool(current.get("grams")),
                "source": "live: the stored comparison (candidate_causes computes over every packaging of the seller)",
            }
    return None


@dataclass
class _Recording:
    inner: ModelGateway
    capture: LiveCapture

    def complete(self, req: ModelRequest) -> ModelResponse:
        response = self.inner.complete(req)
        try:
            self.capture.call(req, response)
        except Exception as failed:  # recording never changes a call's outcome
            log.error("hhh_capture_call_failed", error=type(failed).__name__)
        return response


@dataclass
class HHHJudgeJob:
    """A runner job. Every tick it refreshes HA-06 from the case store (code only, free); while
    the Evals switch is on it also judges one sampled execution. Off, the judge spends nothing
    and sampled executions wait."""

    store: OnlineHHH
    is_on: Callable[[], bool]
    build_judge: Callable[[], Any]
    records: Callable[[str], ExecutionRecords] | None = None
    switch_off: Callable[[], None] = lambda: None
    name: str = "hhh_judge"
    _judge: Any = field(default=None, init=False)

    def due(self, now: datetime) -> bool:
        return self.store.path.is_file()

    def run(self, now: datetime) -> None:
        if self.records is not None:
            try:
                self.store.refresh_records(self.records)
            except Exception as failed:  # a refresh failure leaves HA-06 as it was
                log.error("hhh_records_refresh_failed", error=type(failed).__name__)
        if not self.is_on():
            return
        row = self.store.next_waiting()
        if row is None:
            return
        item = EvaluationInput.model_validate_json(row["input_json"])
        try:
            if self._judge is None:
                self._judge = self.build_judge()
            version = (item.agent_version or "").rpartition("/")[2] or "v7.2"
            result = evaluate(item, judge=self._judge, context=judge_context_from_repo(version))
        except BudgetExceeded:
            self.switch_off()  # the cap is spent: stop, leave the row waiting
            log.warning("hhh_judge_cap_reached")
            return
        except Exception as failed:
            self.store.finish(
                row["execution_id"],
                json.loads(row["result_json"]),
                error=f"{type(failed).__name__}: {str(failed)[:160]}",
            )
            return
        self.store.finish(
            row["execution_id"], result, error=(result["judge"] or {}).get("error", "")
        )


def online_summary(store: OnlineHHH) -> dict[str, Any]:
    """The Online view: coverage by status, and line rates over executions with answers."""
    found = store.rows()
    status = {
        s: sum(1 for r in found if r["status"] == s)
        for s in ("not_sampled", "waiting", "judged", "error")
    }
    return {
        "executions": len(found),
        "status": status,
        "summary": summary([answers_of(r["result"]) for r in found]),
        "recent": [
            {
                "execution_id": r["execution_id"],
                "case_id": r["case_id"],
                "created_at": r["created_at"],
                "status": r["status"],
                "why": r["why"],
                "rows": r["result"]["rows"],
                "error": r["error"],
            }
            for r in found[:25]
        ],
    }


# -- the Evals screen: judge comparison, case-level results, human review -----------------------

ONLINE = "online"


def labels_for(record: Mapping[str, Any]) -> Mapping[str, Mapping[str, Graded]] | None:
    """The labels a stored run was scored on (golden or held-out), or None (live, unlabelled)."""
    from dispute_agent.modules.evals.hhh.golden import dataset_path

    path = dataset_path(record.get("dataset") or {})
    return load_golden(path).labels if path else None


def _source(source: str, store: OnlineHHH) -> tuple[list[dict[str, Any]], Any]:
    """The results of one source: the live store, or a stored run named by its file (only a
    file the runs folder lists, so a request can never reach another path)."""
    if source == ONLINE:
        return [r["result"] for r in store.rows()], None
    record = next((r for r in load_runs() if r["file"] == source), None)
    if record is None:
        raise KeyError(source)
    return list(record["executions"]), labels_for(record)


def judge_comparison(runs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every judge run side by side, each on the labels it was scored on and on the questions
    the judge was actually asked: agreement where it answered, failure precision and recall,
    false alarms, coverage and cost."""
    out = []
    for r in runs:
        labels = labels_for(r)
        if labels is None:
            continue
        executions = r["executions"]
        # Runs before the judge was narrowed asked every judged question; later runs record
        # what they asked (nothing, for an execution the judge never reached).
        scope = {
            e["execution_id"]: {
                q: labels[e["execution_id"]][q] for q in e.get("judge_questions", JUDGED_IDS)
            }
            for e in executions
        }
        raw = {e["execution_id"]: answers_of(e, "judge_answers") for e in executions}
        answered = [
            (ex, q)
            for ex, cells in scope.items()
            for q, want in cells.items()
            if want.answer in (Answer.YES, Answer.NO)
            and q in raw[ex]
            and raw[ex][q].answer in (Answer.YES, Answer.NO)
        ]
        agree = sum(1 for ex, q in answered if raw[ex][q].answer is scope[ex][q].answer)
        found = failure_detection(scope, raw)
        spent = spent_usd(r)
        out.append(
            {
                "file": r["file"],
                "prompt": (r.get("judge") or {}).get("prompt"),
                "model": (r.get("judge") or {}).get("model"),
                "dataset": (r.get("dataset") or {}).get("version"),
                "ran_at": r.get("ran_at"),
                "executions": len(executions),
                "answered_executions": sum(1 for e in executions if e.get("judge_answers")),
                "stopped": r.get("stopped"),
                "agree": agree,
                "answered_cells": len(answered),
                "failures": found["failures"],
                "found": found["found"],
                "missed": found["missed"],
                "false_alarms": found["false_alarms"],
                "precision": found["precision"],
                "recall": found["recall"],
                "cost_usd": str(spent) if spent is not None else None,
            }
        )
    return out


def case_results(source: str, store: OnlineHHH) -> dict[str, Any]:
    """One source's executions, question by question: the final answer and who gave it, the
    judge's raw verdict, the label when the run has one, and any person's review (applied)."""
    executions, labels = _source(source, store)
    reviews = store.reviews(source)
    out = []
    for r in executions:
        ex = r["execution_id"]
        stored = answers_of(r)
        answers = apply_reviews(stored, reviews.get(ex, {}))
        raw = answers_of(r, "judge_answers")
        questions = []
        for q in QUESTION_IDS:
            got = answers[q]
            want = labels[ex][q] if labels else None
            questions.append(
                {
                    "id": q,
                    "answer": got.answer.value,
                    "source": got.source,
                    "reason": got.reason,
                    "evidence": got.evidence,
                    "pending": stored[q].answer is Answer.PENDING_REVIEW,
                    "review": reviews.get(ex, {}).get(q),
                    "judge": (
                        {"answer": raw[q].answer.value, "reason": raw[q].reason}
                        if q in raw
                        else None
                    ),
                    "label": {"answer": want.answer.value, "reason": want.reason} if want else None,
                }
            )
        out.append(
            {
                "execution_id": ex,
                "case_id": r.get("case_id"),
                "judged": bool(r.get("judged")),
                "judge_error": (r.get("judge") or {}).get("error"),
                "rows": rows(answers),
                "questions": questions,
            }
        )
    return {"source": source, "labelled": labels is not None, "executions": out}


def review_queue(store: OnlineHHH) -> list[dict[str, Any]]:
    """Every judge failure pending review, in the live store and in every stored run, with
    the review a person gave it, if any."""
    items = []
    for source in (ONLINE, *(r["file"] for r in reversed(load_runs()))):
        executions, _ = _source(source, store)
        reviews = store.reviews(source)
        for r in executions:
            for q, got in answers_of(r).items():
                if got.answer is Answer.PENDING_REVIEW:
                    items.append(
                        {
                            "source": source,
                            "execution_id": r["execution_id"],
                            "question_id": q,
                            "reason": got.reason,
                            "evidence": got.evidence,
                            "review": reviews.get(r["execution_id"], {}).get(q),
                        }
                    )
    return items


def record_review(
    store: OnlineHHH,
    *,
    source: str,
    execution_id: str,
    question_id: str,
    verdict: str,
    reviewer: str,
    note: str,
) -> None:
    """Store a person's verdict. Only a judge failure pending review can be reviewed: code's
    answers are proofs and a judge's Yes is not a failure (KeyError: no such cell; ValueError:
    not pending)."""
    executions, _ = _source(source, store)
    record = next((r for r in executions if r["execution_id"] == execution_id), None)
    if record is None or question_id not in record["answers"]:
        raise KeyError(f"{source}: {execution_id} {question_id}")
    if answers_of(record)[question_id].answer is not Answer.PENDING_REVIEW:
        raise ValueError("Only a judge failure pending review can be reviewed.")
    store.review(source, execution_id, question_id, verdict, reviewer, note)


def dashboard(online: OnlineHHH, golden: Golden | None = None) -> dict[str, Any]:
    """Everything the Evals screen shows for HHH, from stored files only: nothing is run."""
    from dispute_agent.modules.evals.hhh.golden import BLIND, MIN_AGREEMENT, split
    from dispute_agent.modules.evals.hhh.questions import QUESTIONS

    golden = golden or load_golden()
    baseline = summary([golden.labels[i.execution_id] for i in golden.inputs])
    runs = load_runs()
    calibrations = [r for r in runs if str(r.get("label", "")).startswith("calibration-")]
    reviewed = sum(1 for p in golden.provenance.values() if p == "human_individual_review")
    return {
        "rubric_version": RUBRIC_VERSION,
        "questions": [
            {
                "id": q.id,
                "pillar": q.pillar,
                "dimension": q.dimension,
                "text": q.text,
                "evaluator": q.evaluator,
                "calibrated": q.calibrated,
            }
            for q in QUESTIONS
        ],
        "golden": {
            "version": golden.version,
            "status": "PM-approved, AI-assisted reference; not independently validated in full",
            "executions": len(golden.inputs),
            "labels": len(golden.provenance),
            "individually_reviewed": reviewed,
            "summary": baseline,
        },
        "offline_runs": [
            {
                "file": r["file"],
                "label": r.get("label"),
                "dataset": (r.get("dataset") or {}).get("version"),
                "ran_at": r.get("ran_at"),
                "judge": r.get("judge"),
                "cost_usd": spent_usd(r),
                "lines": r["summary"]["lines"],
                "code_contradictions": len(
                    (r.get("agreement") or {}).get("code_contradictions") or []
                ),
            }
            for r in reversed(runs)
        ],
        "latest_offline": runs[-1]["summary"] if runs else None,
        "paid_evaluations": {"enabled": paid_evals.ENABLED, "reason": paid_evals.REASON},
        "judge_comparison": judge_comparison(calibrations),
        "pending_reviews": len([i for i in review_queue(online) if not i["review"]]),
        "calibration": {
            "threshold": MIN_AGREEMENT,
            "status": "not run" if not calibrations else "run",
            "split": {
                "calibration": list(split("calibration")),
                "validation": list(split("validation")),
            },
            "runs": [
                {
                    "file": r["file"],
                    "side": r.get("split"),
                    #: Which labels the run was scored on (golden or held-out).
                    "dataset": (r.get("dataset") or {}).get("version"),
                    "ran_at": r.get("ran_at"),
                    "judge": (r.get("agreement") or {}).get("judge"),
                }
                for r in reversed(calibrations)
            ],
        },
        "blind_validation": {
            "status": "done" if (BLIND / "result.json").is_file() else "packet ready, not reviewed",
            "labels": 30,
            "note": "A second person grades 30 labels without the answer key (about two hours). "
            "It tests the golden labels; it is never shown to a judge.",
        },
        "online": online_summary(online),
    }


def _now() -> str:
    return datetime.now(UTC).isoformat()


__all__ = [
    "ALWAYS",
    "HHHJudgeJob",
    "LiveCapture",
    "OnlineHHH",
    "answers_of",
    "calibrate",
    "dashboard",
    "evaluate",
    "from_run_record",
    "judge_context_from_golden",
    "judge_context_from_repo",
    "load_runs",
    "online_summary",
    "records_for",
    "run",
    "save",
    "selected",
]
