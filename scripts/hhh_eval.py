"""HHH evaluation, offline (ADR 0082).

    uv run python scripts/hhh_eval.py golden                 # code's checks on golden v1.2 (free)
    uv run python scripts/hhh_eval.py record <run.json> --arm investigator_v7.2   # free
    uv run python scripts/hhh_eval.py estimate [--prompt-version v1]   # judge cost (free)
    uv run python scripts/hhh_eval.py calibrate --side calibration --cap 0.10 --yes-paid

`golden` and `record` call no model: they grade with code only, and every question only the
judge can answer reads Not sampled. `estimate` renders the judge's prompt for every golden
execution and prices it from config/pricing.yaml, prompt cache included; nothing is sent.

`calibrate` makes PAID calls to Claude Haiku: refused without --yes-paid and a --cap. The cap
is hard: every provider request passes a cap at the client (hard_cap.py) that reserves the
request's worst case before sending it, counts a reply at its exact cost and a failure at its
worst case; the SDK's hidden retries are off. Each run has its own call log and its own cap. Every judged execution is appended to a
`.partial.jsonl` file as it finishes, so a run that is stopped keeps what was paid for.
`--side validation` is the held-out half (evals/hhh/splits_v1.yaml): run it only on a frozen
prompt, never to tune one. Every run is written to evals/hhh/runs/.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
MAX_CAP = Decimal("1.00")
MODEL = "claude-haiku-5-5"
#: Characters per token, measured on the first paid run (101k chars -> 46k tokens, 2026-11-29).
CHARS_PER_TOKEN = 2.2
#: For the worst case: fewer characters per token than ever measured, so more tokens.
CHARS_PER_TOKEN_WORST = 2.0
#: Expected answer length when all 17 questions are asked (measured 3,503 on the first paid
#: run, rounded up). A narrowed judge (v3) is priced per question asked, plus its tables.
EXPECTED_OUTPUT_TOKENS = 4000
#: Assumptions for v3's output: per question asked, the claims table, each disclosure item.
TOKENS_PER_ANSWER, TOKENS_FOR_CLAIMS, TOKENS_PER_SIGNAL = 235, 600, 80
#: The provider's 5-minute prompt cache, as multiples of the input price (anthropic_direct).
CACHE_WRITE, CACHE_READ, CACHE_MIN_CHARS = Decimal("1.25"), Decimal("0.1"), 2400


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    from dispute_agent.modules.reasoning.llm.hhh_judge import VERSION

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    gold = sub.add_parser("golden")
    gold.add_argument("--golden", type=Path, help="labelled dataset (default: the current golden)")
    rec = sub.add_parser("record")
    rec.add_argument("path", type=Path)
    rec.add_argument("--arm", required=True)
    est = sub.add_parser("estimate")
    est.add_argument("--prompt-version", default=VERSION)
    scope = sub.add_parser("rescope")
    scope.add_argument("paths", type=Path, nargs="+")
    cal = sub.add_parser("calibrate")
    cal.add_argument("--side", choices=("calibration", "validation", "all"), required=True)
    cal.add_argument("--cap", type=Decimal, help="USD the whole run may spend, retries included")
    cal.add_argument("--yes-paid", action="store_true", help="confirm real model calls")
    cal.add_argument("--route", default="anthropic_direct")
    cal.add_argument("--prompt-version", default=VERSION)
    cal.add_argument("--golden", type=Path, help="labelled dataset (default: the current golden)")
    args = parser.parse_args()

    from dispute_agent.api.hhh_eval import from_run_record, run, save
    from dispute_agent.modules.evals.hhh.golden import load_golden

    if args.command == "golden":
        golden = load_golden(args.golden) if args.golden else load_golden()
        record = run(golden.inputs, label=f"{golden.version}-code", golden=golden)
        return _report(record, save(record))
    if args.command == "record":
        record = run(from_run_record(args.path, args.arm), label=f"record-{args.arm}")
        record["source"] = {"file": args.path.name, "arm": args.arm}
        return _report(record, save(record))
    if args.command == "estimate":
        print(json.dumps(estimate(args.prompt_version), indent=1))
        return 0
    if args.command == "rescope":
        print(json.dumps([rescope(p) for p in args.paths], indent=1))
        return 0
    refused = _refusal(args)
    if refused:
        print(refused)
        return 2
    if args.cap < Decimal(estimate(args.prompt_version)["usd_worst_single_call"]):
        print(f"Refused: --cap {args.cap} does not cover one worst-case call.")
        return 2
    return _calibrate(args)


def _calibrate(args: argparse.Namespace) -> int:
    from dispute_agent.api.hhh_eval import RUNS, calibrate, save
    from dispute_agent.app import build_hhh_judge
    from dispute_agent.infra.settings import Settings

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"hhh-calibration-{args.side}-{args.prompt_version}-{stamp}"
    log = ROOT / "data" / f"{name}-calls.sqlite3"  # its own log: its own cap
    partial = RUNS / f"{name}.partial.jsonl"
    print(f"hard cap USD {args.cap}, worst case reserved per request; log {log.name}")

    def keep(result: dict[str, Any]) -> None:
        with partial.open("a", encoding="utf-8") as out:
            out.write(json.dumps(result, ensure_ascii=False) + "\n")

    judge = build_hhh_judge(
        Settings(),
        route=args.route,
        cap_usd=args.cap,
        log_path=log,
        version=args.prompt_version,
        hard_cap=True,
    )
    from dispute_agent.modules.evals.hhh.golden import load_golden

    golden = load_golden(args.golden) if args.golden else None
    record = calibrate(args.side, judge, golden=golden, progress=keep)
    record["calls"] = call_log_summary(log)
    record["provider_requests"] = provider_summary(judge.gateway.primary.client)
    record["cap_usd"] = str(args.cap)
    path = save(record)
    partial.unlink(missing_ok=True)  # the full record now holds every result
    return _report(record, path)


def call_log_summary(log: Path) -> dict[str, Any]:
    """Every call the run made, from its own log: count, outcome, cost and latency."""
    with sqlite3.connect(log) as con:
        rows = con.execute(
            "select status, cost_usd_micros, latency_ms, input_tokens, output_tokens "
            "from model_calls"
        ).fetchall()
    sent = [r for r in rows if r[0] != "budget"]
    latency = [r[2] for r in sent]
    return {
        "log": log.name,
        "calls": len(rows),
        "refused_by_cap": len(rows) - len(sent),
        "statuses": {s: sum(r[0] == s for r in rows) for s in {r[0] for r in rows}},
        "cost_usd": str(Decimal(sum(r[1] for r in rows)) / Decimal(1_000_000)),
        "input_tokens": sum(r[3] for r in sent),
        "output_tokens": sum(r[4] for r in sent),
        "latency_ms": {
            "median": statistics.median(latency) if latency else None,
            "max": max(latency, default=None),
            "total": sum(latency),
        },
    }


def provider_summary(cap: Any) -> dict[str, Any]:
    """What the hard cap saw, request by request: exact cost of every reply (prompt cache
    included), the worst case charged for every failure, and what the cache saved."""
    from dispute_agent.modules.model_gateway.anthropic_direct.gateway import (
        CACHE_READ_FACTOR,
        CACHE_WRITE_FACTOR,
    )

    ok = [a for a in cap.attempts if a["outcome"] == "ok"]
    failed = [a for a in cap.attempts if a.get("estimated")]
    price_in = cap.price.input_per_mtok / Decimal(1_000_000)
    read = sum(a["cache_read"] for a in ok)
    written = sum(a["cache_write"] for a in ok)
    saved = read * price_in * (1 - CACHE_READ_FACTOR) - written * price_in * (
        CACHE_WRITE_FACTOR - 1
    )
    return {
        "requests": len(cap.attempts),
        "answered": len(ok),
        "failed_charged_worst_case": len(failed),
        "refused_by_cap": sum(a["outcome"] == "refused_by_cap" for a in cap.attempts),
        "charged_usd": str(cap.spent_usd),
        "of_which_failures_usd": str(sum((Decimal(a["charged_usd"]) for a in failed), Decimal(0))),
        "cap_usd": str(cap.cap_usd),
        "input_uncached": sum(a["input_uncached"] for a in ok),
        "cache_write": written,
        "cache_read": read,
        "output": sum(a["output"] for a in ok),
        "requests_reading_cache": sum(a["cache_read"] > 0 for a in ok),
        "cache_saved_usd": str(round(saved, 6)),
        "attempts": cap.attempts,
    }


def rescope(path: Path) -> dict[str, Any]:
    """A stored judge run, re-measured on the judge's current scope: only the questions the
    current code leaves open, against the current golden labels. Free: no call."""
    from dispute_agent.api.hhh_eval import answers_of
    from dispute_agent.modules.evals.hhh.checks import run_checks
    from dispute_agent.modules.evals.hhh.golden import agreement, failure_detection, load_golden
    from dispute_agent.modules.evals.hhh.questions import JUDGED_IDS

    golden = load_golden()
    record = json.loads(path.read_text(encoding="utf-8"))
    scope = {
        i.execution_id: {
            q: golden.labels[i.execution_id][q] for q in JUDGED_IDS if q not in run_checks(i)
        }
        for i in golden.inputs
    }
    raw = {r["execution_id"]: answers_of(r, "judge_answers") for r in record["executions"]}
    agreed = agreement(scope, raw, JUDGED_IDS)
    return {
        "run": path.name,
        "judge": (record.get("judge") or {}).get("prompt"),
        "golden": golden.version,
        "open_cells": sum(len(v) for v in scope.values()),
        "agreement_yes_no": f"{agreed['agree']}/{agreed['cells']}",
        "failures": failure_detection(scope, raw),
        "by_question": {
            p["question_id"]: {
                "n": p["n"],
                "agree": p["agree"],
                "misses": p["misses"],
                "false_alarms": p["false_alarms"],
            }
            for p in agreed["questions"]
            if p["n"]
        },
    }


def _refusal(args: argparse.Namespace) -> str:
    from dispute_agent.api.paid_evals import refusal

    if refusal():
        return refusal()
    if not args.yes_paid:
        return "Refused: calibration makes paid model calls. Pass --yes-paid with the owner's approval."
    if args.cap is None or args.cap <= 0:
        return "Refused: pass --cap, the USD the whole run may spend."
    if args.cap > MAX_CAP:
        return f"Refused: --cap above USD {MAX_CAP} needs a code change and the owner's approval."
    if args.route != "anthropic_direct":
        return "Refused: the hard cap is enforced on the anthropic_direct route only."
    return ""


def estimate(version: str) -> dict[str, Any]:
    """Render the judge's prompt for every golden execution (no call) and price it: the
    system message is cached once written, so the first call pays to write it and the rest
    read it, while calls stay within the cache's 5 minutes."""
    from dispute_agent.api.hhh_eval import judge_context_from_golden
    from dispute_agent.app import PROMPTS_DIR
    from dispute_agent.modules.evals.hhh.checks import material_signals, run_checks
    from dispute_agent.modules.evals.hhh.golden import judge_view, load_golden
    from dispute_agent.modules.evals.hhh.questions import JUDGED_IDS
    from dispute_agent.modules.reasoning.llm.hhh_judge import PROMPT, STRUCTURED, HHHJudge
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    golden = load_golden()
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=True)
    context = judge_context_from_golden(golden)
    sizes, outputs, asked_counts = [], [], []
    for item in golden.inputs:
        code = run_checks(item)
        asked = [q for q in JUDGED_IDS if q not in code]
        signals = material_signals(item) if "HO-04" in asked else []
        rendered = registry.load(
            PROMPT,
            version,
            {
                "ctx": {
                    **context,
                    "execution": json.dumps(judge_view(item), ensure_ascii=False, indent=1),
                    "questions": asked,
                    "signals": signals,
                }
            },
            {},
        )
        system, user = (m.content for m in rendered.messages)
        sizes.append((len(system), len(user)))
        asked_counts.append(len(asked))
        outputs.append(
            TOKENS_PER_ANSWER * len(asked)
            + TOKENS_FOR_CLAIMS * bool({"HO-01", "HO-02"} & set(asked))
            + TOKENS_PER_SIGNAL * len(signals)
            if version in STRUCTURED
            else EXPECTED_OUTPUT_TOKENS
        )
    prices = yaml.safe_load((ROOT / "config" / "pricing.yaml").read_text(encoding="utf-8"))
    price = _price(prices, MODEL)
    max_out = next(f.default for f in fields(HHHJudge) if f.name == "max_output_tokens")

    def cost(system: int, user: int, factor: Decimal, out_tokens: int) -> Decimal:
        cached = system >= CACHE_MIN_CHARS
        sys_tokens = Decimal(system) / Decimal(str(CHARS_PER_TOKEN))
        user_tokens = Decimal(user) / Decimal(str(CHARS_PER_TOKEN))
        return (
            sys_tokens * price["in"] * (factor if cached else 1)
            + user_tokens * price["in"]
            + Decimal(out_tokens) * price["out"]
        ) / Decimal(1_000_000)

    first = cost(*sizes[0], CACHE_WRITE, outputs[0])
    rest = [cost(s, u, CACHE_READ, o) for (s, u), o in zip(sizes[1:], outputs[1:], strict=True)]
    biggest = max(s + u for s, u in sizes)
    worst = (
        Decimal(biggest) / Decimal(str(CHARS_PER_TOKEN_WORST)) * price["in"] * CACHE_WRITE
        + Decimal(max_out) * price["out"]
    ) / Decimal(1_000_000)
    tokens = [(s + u) / CHARS_PER_TOKEN for s, u in sizes]
    return {
        "note": f"Estimate only: tokens are characters / {CHARS_PER_TOKEN} (measured) and the "
        "output is estimated per question asked (v3) or as 4,000 tokens for all 17 (measured "
        "3,503); calls are assumed to stay within the 5-minute prompt cache.",
        "prompt": f"{PROMPT}/{version}",
        "model": MODEL,
        "prices_per_mtok_usd": {k: str(v) for k, v in price.items()},
        "executions": len(sizes),
        "input_tokens_mean": round(sum(tokens) / len(tokens)),
        "questions_asked_mean": round(sum(asked_counts) / len(asked_counts), 1),
        "output_tokens_mean": round(sum(outputs) / len(outputs)),
        "cached_share_of_input": round(sum(s for s, _ in sizes) / sum(s + u for s, u in sizes), 3),
        "usd_first_call": str(round(first, 5)),
        "usd_later_call_mean": str(round(sum(rest) / len(rest), 5)),
        "usd_all_17_once": str(round(first + sum(rest), 4)),
        "usd_worst_single_call": str(round(worst, 5)),
    }


def _price(prices: object, model: str) -> dict[str, Decimal]:
    """Find `model`'s per-million-token prices anywhere in pricing.yaml."""
    stack = [prices]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if model in node and isinstance(node[model], dict):
                entry = node[model]
                return {
                    "in": Decimal(str(entry["input_per_mtok"])),
                    "out": Decimal(str(entry["output_per_mtok"])),
                }
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    raise SystemExit(f"{model} is not in config/pricing.yaml")


def _report(record: dict[str, object], path: Path) -> int:
    summary = record["summary"]
    assert isinstance(summary, dict)
    print(f"wrote {path.relative_to(ROOT)}")
    for line, r in summary["lines"].items():
        print(f"  {line}: {r}")
    if record.get("stopped"):
        print(f"  STOPPED: {record['stopped']}")
    if record.get("calls"):
        print(f"  calls: {record['calls']}")
    agreement = record.get("agreement")
    if isinstance(agreement, dict):
        print(f"  code contradictions with labels: {len(agreement['code_contradictions'])}")
        judge = agreement.get("judge")
        if isinstance(judge, dict):
            print(
                f"  judge agreement: {judge['agree']} of {judge['cells']}, misses "
                f"{judge['misses']}, critical misses {judge['critical_misses']}, "
                f"meets threshold {judge['meets_threshold']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
