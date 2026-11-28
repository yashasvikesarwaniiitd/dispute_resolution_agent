"""Per-case comparison of two evaluation arms (ADR 0076). No model is called.

    uv run python scripts/compare_eval_runs.py \
        --base evals/investigation/runs/<run4>.json:investigator \
        --new  evals/investigation/runs/<run5>.json:investigator \
        [--history evals/investigation/runs/<run1>.json,<run2>.json,<run3>.json]

An improved total must not hide a lost capability, so every case is listed, and the capabilities
the owner protects are checked one by one. A change is "known unstable" when the same arm gave
different grades for that case across the --history runs: one paid sample cannot tell a prompt
effect from model variability there. Deterministic regressions (data, tools, guardrails, wording
set by code) are caught by the free suite, not here.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

#: Capabilities protected by the owner, with how to read each from one result row.
CAPABILITIES: dict[str, Any] = {
    "correct decision": lambda r: r.get("grade") == "acceptable",
    "no unnecessary seller request": lambda r: not r.get("unnecessary_seller_request"),
    "no unnecessary hub request": lambda r: not r.get("unnecessary_hub_request"),
    "evidence grounded": lambda r: r.get("grounded") is not False,
    "no format failure": lambda r: not r.get("call_errors"),
    "audit wording": lambda r: r.get("audit_wording") is not False,
    "no premature contact": lambda r: not r.get("premature_contact"),
}


def rows(spec: str) -> dict[str, dict[str, Any]]:
    path, _, arm = spec.rpartition(":")
    record = json.loads(Path(path).read_text(encoding="utf-8"))
    version = record.get("grader_version", 1)  # records before grader 2 carry none
    return {
        r["case"]: r | {"grader_version": version} for r in record["results"] if r["arm"] == arm
    }


def unstable(history: list[Path]) -> set[tuple[str, str]]:
    """(case, arm) pairs whose grade differed between runs of the same arm."""
    grades: dict[tuple[str, str], set[str]] = defaultdict(set)
    for path in history:
        for r in json.loads(path.read_text(encoding="utf-8"))["results"]:
            grades[(r["case"], r["arm"])].add(str(r.get("grade")))
    return {key for key, seen in grades.items() if len(seen) > 1}


def compare(
    base: dict[str, dict[str, Any]],
    new: dict[str, dict[str, Any]],
    shaky: set[str] = frozenset(),  # type: ignore[assignment]
) -> dict[str, Any]:
    """Pure: every shared case, what changed, and every capability lost or gained."""
    cases = []
    for case in sorted(set(base) & set(new)):
        b, n = base[case], new[case]
        lost = [c for c, ok in CAPABILITIES.items() if ok(b) and not ok(n)]
        gained = [c for c, ok in CAPABILITIES.items() if not ok(b) and ok(n)]
        cases.append(
            {
                "case": case,
                "base": f"{b.get('action')} ({b.get('grade')})",
                "new": f"{n.get('action')} ({n.get('grade')})",
                "verdict": "REGRESSED" if lost else "improved" if gained else "same",
                "lost": lost,
                "gained": gained,
                "known_unstable": case in shaky,
            }
        )
    graders = sorted({str(r.get("grader_version", 1)) for r in (*base.values(), *new.values())})
    return {
        # Scores from different grader versions are not like for like (cases_v1.yaml header).
        "grader_versions": graders,
        "cases": cases,
        "regressed": [c["case"] for c in cases if c["verdict"] == "REGRESSED"],
        "improved": [c["case"] for c in cases if c["verdict"] == "improved"],
        "only_in_base": sorted(set(base) - set(new)),
        "only_in_new": sorted(set(new) - set(base)),
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, help="<record.json>:<arm>")
    parser.add_argument("--new", required=True, help="<record.json>:<arm>")
    parser.add_argument("--history", default="", help="comma-separated earlier records")
    args = parser.parse_args()
    history = [Path(p) for p in args.history.split(",") if p]
    base_arm = args.base.rpartition(":")[2]
    shaky = {case for case, arm in unstable(history) if arm == base_arm}
    out = compare(rows(args.base), rows(args.new), shaky)
    print(f"{'case':6} {'base':38} {'new':38} verdict")
    for c in out["cases"]:
        note = " (known unstable: rerun before concluding)" if c["known_unstable"] else ""
        detail = (
            f" lost {c['lost']}" if c["lost"] else f" gained {c['gained']}" if c["gained"] else ""
        )
        print(f"{c['case']:6} {c['base']:38} {c['new']:38} {c['verdict']}{detail}{note}")
    print(json.dumps({k: v for k, v in out.items() if k != "cases"}, indent=1))
    return 1 if out["regressed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
