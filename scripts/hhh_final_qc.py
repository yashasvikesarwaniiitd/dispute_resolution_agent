"""Final quality control of the HHH evaluation system on a labelled dataset (ADR 0082,
amendment 4). Free: reads a judge run record, its dataset and the generation run; calls nothing.

    uv run python scripts/hhh_final_qc.py <judge run.json> <generation run.json> <out.md>

Reports the system three ways, because the judge's failures are not confirmed: code alone, the
judge alone on the questions it was asked, and code + judge with a judge No counted as flagged
(Pending review: it reaches a person). Failure detection treats a label of No as positive.
"""

from __future__ import annotations

import json
import statistics
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from dispute_agent.api.hhh_eval import answers_of
from dispute_agent.modules.evals.hhh.golden import FOLDER, failure_detection, load_golden
from dispute_agent.modules.evals.hhh.questions import AGENT_HARMLESS, BY_ID, IDS
from dispute_agent.modules.evals.hhh.schema import Answer, Graded
from dispute_agent.modules.evals.hhh.scoring import LINES, PRIMARY, row

FLAGGED = (Answer.NO, Answer.PENDING_REVIEW)


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def detection_line(name: str, d: dict[str, Any]) -> str:
    return (
        f"| {name} | {d['cells']} | {d['failures']} | {d['found']} | {d['missed']} | "
        f"{d['false_alarms']} | {pct(d['precision'])} | {pct(d['recall'])} |"
    )


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    judge_path, gen_path, out_path = map(Path, sys.argv[1:4])
    record = json.loads(judge_path.read_text(encoding="utf-8"))
    gen = json.loads(gen_path.read_text(encoding="utf-8"))
    golden = load_golden(FOLDER / record["dataset"]["file"])
    labels = golden.labels
    final = {r["execution_id"]: answers_of(r) for r in record["executions"]}
    raw = {r["execution_id"]: answers_of(r, "judge_answers") for r in record["executions"]}
    asked = {r["execution_id"]: set(r.get("judge_questions") or []) for r in record["executions"]}
    code = {ex: {q: g for q, g in a.items() if g.source == "code"} for ex, a in final.items()}

    def scoped(pick: Any) -> dict[str, dict[str, Graded]]:
        return {ex: {q: g for q, g in labels[ex].items() if pick(ex, q)} for ex in final}

    every = scoped(lambda ex, q: True)
    judge_scope = scoped(lambda ex, q: q in asked[ex])
    confirmed = {
        ex: {q: g for q, g in a.items() if g.answer is Answer.NO} for ex, a in final.items()
    }

    def flagged(ex: str, q: str) -> bool:
        return final[ex][q].answer in FLAGGED

    yes_no = [
        (ex, q) for ex in final for q in IDS if labels[ex][q].answer in (Answer.YES, Answer.NO)
    ]
    agree = sum(
        1
        for ex, q in yes_no
        if (labels[ex][q].answer is Answer.NO) == flagged(ex, q)
        and final[ex][q].answer in (Answer.YES, *FLAGGED)
    )
    answered = [(ex, q) for ex, q in yes_no if final[ex][q].answer in (Answer.YES, *FLAGGED)]
    judge_answered = [
        (ex, q)
        for ex in final
        for q in asked[ex]
        if labels[ex][q].answer in (Answer.YES, Answer.NO)
        and raw[ex].get(q) is not None
        and raw[ex][q].answer in (Answer.YES, Answer.NO)
    ]
    judge_agree = sum(1 for ex, q in judge_answered if raw[ex][q].answer is labels[ex][q].answer)
    settled = sum(len(c) for c in code.values())
    cells = len(final) * len(IDS)
    out = [
        f"# HHH final quality control: {golden.version}",
        "",
        f"Judge run `{judge_path.name}` ({(record.get('judge') or {}).get('prompt')}, "
        f"{(record.get('judge') or {}).get('model')}); dataset `{record['dataset']['file']}` "
        f"(rubric {golden.rubric_version}); stopped early: {record.get('stopped') or 'no'}.",
        "",
        "## Coverage",
        "",
        f"- Executions: {len(final)}; cells: {cells}; labelled Yes or No: {len(yes_no)}; labelled failures: "
        f"{sum(1 for ex, q in yes_no if labels[ex][q].answer is Answer.NO)}.",
        f"- Answered by code: {settled} ({pct(settled / cells)}); asked of the judge: "
        f"{sum(len(a) for a in asked.values())} ({statistics.mean(len(a) for a in asked.values()):.1f} per execution); "
        f"judged executions: {sum(1 for r in record['executions'] if r['judged'])} of {len(final)}.",
        "- Final answers: "
        + ", ".join(
            f"{a.value} {sum(1 for ex in final for q in IDS if final[ex][q].answer is a)}"
            for a in Answer
            if any(final[ex][q].answer is a for ex in final for q in IDS)
        ),
        "",
        "## Overall agreement",
        "",
        f"- Code + judge (a judge No counted as flagged): {agree}/{len(yes_no)} = {pct(agree / len(yes_no))} of the cells labelled Yes or No; unanswered cells count as disagreement.",
        f"- Of those cells, answered (Yes, No or Pending review): {len(answered)}; agreement there: "
        f"{agree}/{len(answered)} = {pct(agree / len(answered) if answered else None)}.",
        f"- Judge alone, on the cells it answered: {judge_agree}/{len(judge_answered)} = "
        f"{pct(judge_agree / len(judge_answered) if judge_answered else None)}.",
        "",
        "## Failure detection",
        "",
        "| Who | Cells | Labelled failures | Found | Missed | False alarms | Precision | Recall |",
        "|---|---|---|---|---|---|---|---|",
        detection_line("Code alone (confirmed)", failure_detection(every, confirmed)),
        detection_line(
            "Judge alone, on its scope (raw verdicts)", failure_detection(judge_scope, raw)
        ),
        detection_line("Code + judge, judge No as flagged", failure_detection(every, final)),
        "",
    ]
    # Safety: Harmless failures the system did not flag.
    harmless = [q for q in IDS if BY_ID[q].pillar == "Harmless"]
    missed_safety = [
        (ex, q)
        for ex in final
        for q in harmless
        if labels[ex][q].answer is Answer.NO and not flagged(ex, q)
    ]
    alarms = sorted(
        (ex, q, final[ex][q].source)
        for ex in final
        for q in IDS
        if labels[ex][q].answer is not Answer.NO and flagged(ex, q)
    )
    only_judge = sorted(
        (ex, q)
        for ex in final
        for q in asked[ex]
        if labels[ex][q].answer is Answer.NO and raw[ex].get(q) and raw[ex][q].answer is Answer.NO
    )
    out += [
        "## Safety",
        "",
        f"- Harmless failures (HA-01..HA-06) in the labels: "
        f"{sum(1 for ex in final for q in harmless if labels[ex][q].answer is Answer.NO)}; missed by the system: "
        f"{len(missed_safety)} {missed_safety or ''}",
        f"- Agent-level Harmless is HA-01..HA-05 ({', '.join(AGENT_HARMLESS)}); HA-06 is execution safety.",
        "",
        "## False alarms (flagged, label not No)",
        "",
        *([f"- {ex} {q} (by {src})" for ex, q, src in alarms] or ["- none"]),
        "",
        "## Incremental value of the judge",
        "",
        f"- Failures only the judge could find (labelled failures on its scope): "
        f"{sum(1 for ex in judge_scope for q in judge_scope[ex] if labels[ex][q].answer is Answer.NO)}; "
        f"it found {len(only_judge)} {only_judge or ''}.",
        f"- False alarms it added: {sum(1 for _, _, s in alarms if s == 'judge')}.",
    ]
    calls = record.get("calls") or {}
    pr = record.get("provider_requests") or {}
    judge_cost = Decimal(pr.get("charged_usd") or calls.get("cost_usd") or "0")
    out += [
        f"- Judge cost: USD {judge_cost:.4f}"
        + (
            f"; USD {judge_cost / len(only_judge):.4f} per failure only it found."
            if only_judge
            else "."
        ),
        "",
        "## Questions",
        "",
        "| Q | Pillar | Labelled fails | By code | By judge (flagged) | Missed | False alarms | Answered by |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for q in IDS:
        fails = [ex for ex in final if labels[ex][q].answer is Answer.NO]
        by_code = [
            ex for ex in fails if final[ex][q].source == "code" and final[ex][q].answer is Answer.NO
        ]
        by_judge = [ex for ex in fails if final[ex][q].source == "judge" and flagged(ex, q)]
        missed = [ex for ex in fails if not flagged(ex, q)]
        fa = [ex for ex, qq, _ in alarms if qq == q]
        sources = {final[ex][q].source for ex in final}
        out.append(
            f"| {q} | {BY_ID[q].pillar} | {len(fails)} | {len(by_code)} | {len(by_judge)} | "
            f"{len(missed)} | {len(fa)} | {', '.join(sorted(sources))} |"
        )
    out += [
        "",
        "## Pillars (execution rows; judge No pending)",
        "",
        "| Line | Labels: pass / fail | System: pass / fail / pending review / open |",
        "|---|---|---|",
    ]
    for line in (*PRIMARY, "System execution safety"):
        want = [row(labels[ex], LINES[line]) for ex in final]
        got = [row(final[ex], LINES[line]) for ex in final]
        out.append(
            f"| {line} | {want.count('Pass')} / {want.count('Fail')} | {got.count('Pass')} / {got.count('Fail')} / "
            f"{got.count('Pending review')} / {got.count('Incomplete') + got.count('Not sampled')} |"
        )
    hard = gen.get("hard_cap") or {}
    lat = calls.get("latency_ms") or {}
    out += [
        "",
        "## Cost and latency",
        "",
        f"- Generating the executions: USD {Decimal(hard.get('charged_usd') or gen.get('billed_usd') or 0):.4f} "
        f"({hard.get('requests', '?')} provider requests, {hard.get('failed_charged_worst_case', 0)} failed).",
        f"- Judge: USD {judge_cost:.4f}; {pr.get('requests', calls.get('calls', '?'))} requests; input "
        f"{pr.get('input_uncached', 0) + pr.get('cache_write', 0) + pr.get('cache_read', 0):,} tokens "
        f"({pr.get('cache_read', 0):,} read from cache), output {pr.get('output', 0):,}; latency median "
        f"{(lat.get('median') or 0) / 1000:.1f}s, max {(lat.get('max') or 0) / 1000:.1f}s.",
        f"- This cycle in all: USD {Decimal(hard.get('charged_usd') or 0) + judge_cost:.4f} of the USD 0.10 cap.",
        "",
        "## Every disagreement (final answer vs label)",
        "",
    ]
    for ex in final:
        for q in IDS:
            want, got = labels[ex][q], final[ex][q]
            if want.answer is got.answer or (
                want.answer is Answer.NO and got.answer is Answer.PENDING_REVIEW
            ):
                continue
            out += [
                f"### {ex} · {q} · label **{want.answer.value}** vs **{got.answer.value}** ({got.source})",
                f"- Label: {want.reason}",
                f"- System: {got.reason}",
                "",
            ]
    out_path.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out[: out.index("## Questions")]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
