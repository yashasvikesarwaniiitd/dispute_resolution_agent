# 0077 — v7.1: code states its verdicts; hints say what backs them

Date: 2026-11-28
Status: **accepted** by the owner (Improvement 3, Part A). Prompt v7.1 is inactive until a paid check against v7 is approved and run. Builds on ADR 0075 and 0076.

## Decision

- **The scanner tool states code's own drift verdict,** `reads_high_against_peers` (true / false / insufficient_data). It is computed by the same function the hub-first and uphold guardrails use, so the model never recomputes it. A test checks the two agree for every case and level.
- **Each candidate-cause hint says what backs it,** worded by code:
  - `size_only`: the box's size fits, but this product never shipped in it;
  - `too_few_shipments`: fewer than 5 shipments;
  - `confirmed_by_history`: 5 or more.
- **Prompt `case_investigator_agent/v7.1` = v7, plus:**
  - read code's verdict; never work it out from the shares;
  - a candidate backed by `size_only` or `too_few_shipments`, while no scanner or hub reads high, is a packaging question for one targeted seller request (the owner's IC-30 decision).

  Hub first is unchanged. v7.1 is 331 characters longer than v7.
- **Earlier prompts see their inputs as evaluated.** v6 and v7 don't get the verdict field in tool answers or the labels on hints.
- **Infrastructure:**
  - Prompt versions may carry one minor number ("v7.1"). The path-safety rule still refuses `..`, `/` and other unsafe names.
  - Investigator arms are generic: `investigator_vN[.M]` pins an earlier prompt, with the same per-case call cap and trial permission as the current one.

## Why

Run 5: on IC-28 v7 judged a normal scanner "high" because its prompt and code used different rules. On IC-30 it read "fits the box, never shipped in it" as "no match" and asked the hub. Both come from what the model was told, not from the data.

## Consequences

- **The token audit** (`evals/investigation/improvement_3_token_audit.md`) found:
  - output is 64% of cost, and most of it is model-side reasoning not in the reply;
  - prompt caching already works across cases.

  Savings options are ranked there; none is implemented.
- **Not done:** v7.1 is not activated, and no paid run has been made.
