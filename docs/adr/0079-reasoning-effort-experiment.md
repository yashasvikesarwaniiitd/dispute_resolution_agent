# 0079 — Reasoning effort: measured, kept at the default for investigations

Date: 2026-11-29
Status: **accepted** (owner, E1/E2). Nothing is activated. Builds on ADR 0077 and 0078.

## Decision

- **The Haiku route can send reasoning settings, off by default.** `effort` goes in `output_config.effort`; `thinking_display` goes in `thinking: {"type": "adaptive", "display": …}`. With both unset, the request is exactly what production and every earlier evaluation sent (tested).
- **Evaluation arms set them per arm,** for synthetic evaluation runs only: `investigator_v7.2@low`, plus `--thinking-display summarized`.
- **Summaries appear in Langfuse labelled** "Reasoning summary (written by another model; not the agent's exact reasoning)". They are a hint for reviewers, never the agent's exact reasoning, and never grading input.
- **A deterministic complexity rule** (`packs/weight_dispute/complexity.py`) uses code's signals only (proven error, screen flag, one-action menu, normal history with no candidate cause). It is a candidate input for per-case effort.
- **Recommendation from the experiment:** keep the default effort (`medium`) for investigations. Low effort is a candidate only for "simple" cases, and saves about 5% overall.

## Evidence (run 8: frozen v7.2, default vs low, 17 matched executions each, USD 0.067)

- **Low effort:** correct decisions 14/17 vs 16/17 at default. Four investigations were skipped or cut short. There were three premature contacts, and the alternative cause was tested in 6 of 9 cases (default: 9 of 9).
- **Cost:** low was 54% cheaper per run and 47% per correct decision. That is about 32% once the low arm's free cache reads are corrected for.
- **Simple cases:** identical decisions at both settings, 55–70% cheaper at low. But simple cases are already cheap, so dynamic effort saves only about 5%.
- **Reasoning share of output:** 77% at default, 56% at low.

## Consequences

- **The 20% target isn't met** by effort without a material loss of investigation quality on this sample.
- **Next options:** the low-risk token savings (ADR 0077 audit), or a per-turn experiment. Both need the owner's approval.
