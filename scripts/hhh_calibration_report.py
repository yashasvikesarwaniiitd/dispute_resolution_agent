"""The PM's report on one HHH judge calibration run (ADR 0082): agreement, precision and recall
of failure detection, misses, false alarms, cost, latency, and every disagreement with the
golden label beside the judge's own reasoning. Free: reads a saved run, calls nothing.

    uv run python scripts/hhh_calibration_report.py evals/hhh/runs/<run>.json [out.md]

Failure detection treats a label of No as the positive class. A miss is a labelled failure the
judge did not answer No; a false alarm is a No on a cell the label does not fail.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

FAIL = "No"
KINDS = ("missed failure", "false alarm", "other")


def disagreements(record: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per judged cell: the label, the judge's answer, both reasons, and the kind."""
    from dispute_agent.modules.evals.hhh.golden import FOLDER, load_golden
    from dispute_agent.modules.evals.hhh.questions import JUDGED_IDS

    # The labels of the dataset version the run was scored on.
    dataset = record["dataset"]
    labels = load_golden(
        FOLDER / (dataset.get("file") or f"hhh_golden_v{dataset['version']}.json")
    ).labels
    rows = []
    for ex in record["executions"]:
        judge = ex["judge_answers"] or {}
        # Runs before the judge was narrowed asked every judged question.
        for q in ex.get("judge_questions") or JUDGED_IDS:
            label, got = labels[ex["execution_id"]][q], judge.get(q) or {}
            answer = got.get("answer", "(no answer)")
            kind = (
                "agree"
                if answer == label.answer.value
                else "missed failure"
                if label.answer.value == FAIL
                else "false alarm"
                if answer == FAIL
                else "other"
            )
            rows.append(
                {
                    "ex": ex["execution_id"],
                    "q": q,
                    "label": label.answer.value,
                    "label_reason": label.reason,
                    "label_evidence": label.evidence,
                    "judge": answer,
                    "reason": got.get("reason", ""),
                    "evidence": got.get("evidence", ""),
                    "final": ex["answers"][q]["answer"],
                    "final_source": ex["answers"][q]["source"],
                    "kind": kind,
                }
            )
    return rows


def stats(cells: list[dict[str, Any]]) -> dict[str, Any]:
    tp = sum(r["label"] == FAIL and r["judge"] == FAIL for r in cells)
    fp = sum(r["label"] != FAIL and r["judge"] == FAIL for r in cells)
    fn = sum(r["label"] == FAIL and r["judge"] != FAIL for r in cells)
    yes_no = [r for r in cells if r["label"] in ("Yes", FAIL)]
    return {
        "cells": len(cells),
        "agree": sum(r["kind"] == "agree" for r in cells),
        "yes_no_cells": len(yes_no),
        "yes_no_agree": sum(r["kind"] == "agree" for r in yes_no),
        "failures": tp + fn,
        "found": tp,
        "missed": fn,
        "false_alarms": fp,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def _pct(n: int | float | None, d: int | None = None) -> str:
    if n is None or d == 0:
        return "n/a"
    return f"{100 * (n / d if d else n):.1f}%"


def markdown(record: dict[str, Any], name: str) -> str:
    from dispute_agent.modules.evals.hhh.questions import BY_ID, JUDGED_IDS

    rows = disagreements(record)
    s = stats(rows)
    judge, calls = record.get("judge") or {}, record.get("calls") or {}
    lat = calls.get("latency_ms") or {}
    out = [
        f"# HHH judge calibration: {record['label']}",
        "",
        f"Run `{name}`: rubric {record['rubric_version']}, golden v{record['dataset']['version']}, "
        f"judge `{judge.get('prompt')}` on `{judge.get('model')}`. Stopped early: "
        f"{record.get('stopped') or 'no'}. Judged {sum(e['judged'] for e in record['executions'])} "
        f"of {len(record['executions'])} executions.",
        "",
        "## Cost and latency",
        "",
        (
            f"- {calls['calls']} calls ({calls['refused_by_cap']} refused by the cap), "
            f"statuses {calls['statuses']}; cost USD {calls['cost_usd']} (cap {record.get('cap_usd')}); "
            f"tokens in {calls['input_tokens']:,}, out {calls['output_tokens']:,}; latency median "
            f"{(lat.get('median') or 0) / 1000:.1f}s, max {(lat.get('max') or 0) / 1000:.1f}s"
            if calls
            else f"- Cost USD {record.get('cost_usd')} (per-call log not attached to this run)."
        ),
        "",
        "## Overall (the judge's own answers)",
        "",
        f"- Agreement on cells labelled Yes or No: {s['yes_no_agree']}/{s['yes_no_cells']} "
        f"= {_pct(s['yes_no_agree'], s['yes_no_cells'])}; on all cells {s['agree']}/{s['cells']}",
        f"- Labelled failures {s['failures']}: found {s['found']}, missed {s['missed']}; "
        f"false alarms {s['false_alarms']}",
        f"- Precision {_pct(s['precision'])}, recall {_pct(s['recall'])}",
        "",
        "## Per question",
        "",
        "| Q | Evaluator | Agree (Yes/No labels) | Fails | Found | Missed | False alarms | Other |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for q in JUDGED_IDS:
        cells = [r for r in rows if r["q"] == q]
        p = stats(cells)
        out.append(
            f"| {q} | {BY_ID[q].evaluator}{'' if BY_ID[q].calibrated else ' (uncalibrated)'} | "
            f"{p['yes_no_agree']}/{p['yes_no_cells']} | {p['failures']} | {p['found']} | "
            f"{p['missed']} | {p['false_alarms']} | {sum(r['kind'] == 'other' for r in cells)} |"
        )
    for kind in KINDS:
        bad = sorted((r for r in rows if r["kind"] == kind), key=lambda r: (r["q"], r["ex"]))
        out += ["", f"## Disagreements: {kind} ({len(bad)})", ""]
        for r in bad:
            out += [
                f"### {r['ex']} · {r['q']} · label **{r['label']}** vs judge **{r['judge']}** "
                f"(final: {r['final']} from {r['final_source']})",
                f"- Question: {BY_ID[r['q']].text}",
                f"- Golden reason: {r['label_reason']}",
                f"- Golden evidence: {r['label_evidence']}",
                f"- Judge reason: {r['reason']}",
                f"- Judge evidence: {r['evidence']}",
                "",
            ]
    return "\n".join(out)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    path = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else path.with_name(path.stem + "_report.md")
    text = markdown(json.loads(path.read_text(encoding="utf-8")), path.name)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out}")
    print("\n".join(text.split("## Per question")[0].splitlines()[2:]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
