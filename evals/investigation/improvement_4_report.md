# Improvement 4: tool reliability (done) and reasoning-effort experiment (designed, not run)

**Date:** 2026-11-28
**Decision record:** [ADR 0078](../../docs/adr/0078-tool-reliability-v7-2.md)
**Paid run:** `runs/inv-focused-paid-20261128T182544Z.json`. Billed USD 0.028 of the USD 0.05 cap. Reasoning settings unchanged.
**Status:** v7.2 is inactive and never in production without your approval. Nothing committed.

---

## Stage 1: tool reliability

### What run 6 got wrong, and why

| Case | What happened | Root cause | Class |
|---|---|---|---|
| **IC-28** (v7.1) | Searched honey instead of the parcel's tea tins, found nothing, asked the seller. It even wrote that its search contradicted the 7 confirmed shipments, and didn't refine. | (1) The accepted-ids line `sku_id: LL-HONEY, LL-TEA-TIN = this parcel` was ambiguous, and the model took the first id. (2) The warning ("other product") was one item in a routine list of differences. (3) The prompt said an empty or insufficient result is "a fact: note it and carry on". | Tool usability, plus prompt wording |
| **IC-12** (v7.1) | Handed to a person with no look-up | The briefing shows the charge on the seller's **own declared size equals the charge** (₹114 both), so no money is at stake. But "the declared size gives the same charge" **is not an accepted basis for keeping the charge** in code, so the cautious hand-off was the only option without more look-ups. | **Policy gap**, not a prompt gap. Left for your decision. |

### What v7.2 changes (v7.1, v7 and v6 untouched)

| Change | Where |
|---|---|
| The search uses **the parcel's own product by default**. The accepted-ids line now reads "sku_id: omit it - this parcel's product, LL-TEA-TIN, is searched by default; another product only with other_product_reason: LL-HONEY". | Engine (v7.2 only) |
| **Naming the parcel's own product is dropped:** the model need not repeat what code knows | Engine |
| **Another product needs `other_product_reason`;** without one, code refuses before the tool runs. A switch can forbid other products entirely. | Engine |
| **Conflicts are flagged loudly** in `conflicts_with_this_parcel` | Tool (hidden from earlier prompts) |
| Two prompt sentences: "Code already knows this parcel's product…", and correct a query whose result conflicts with the parcel or the briefing. **No new rule sections**; +215 characters. | v7.2 prompt |
| **Semantic argument checks** (grader 3), read from the trace alone, so they work online too: another product searched or refused, an empty search not refined, the hub not checked after an unknown scanner | Grader, runner, Langfuse (checklist line, score, tags) |
| **Repeated samples:** `IC-12*3` gives three samples, each its own trace | Runner, Langfuse |

**Free regression suite: PASS.** Lint, type-check, architecture rules, and 4,714 tests passed, with 1 expected failure (the known AUD-07). That includes 12 new v7.2 tests: the product rule, refusal before the tool runs, earlier prompts unaffected, run 6's IC-28 trajectory caught by the argument checks, and repeated samples traced apart.

### Paid results (v7.2, one matched pass)

| Case (samples) | v7 (run 6) | v7.1 (run 6) | **v7.2** |
|---|---|---|---|
| IC-28 (3) | hub ✗ | seller ✗ (wrong product) | **keep charge ✓ ✓**, seller ✗ |
| IC-12 (3) | keep ✓ | person (safe) | **keep ✓**, seller ✓ (key allows), **keep ✓** |
| IC-27 hub first | hub ✓ | hub ✓ | hub ✓ |
| IC-26 box change plus drift | — | — | hub ✓ |
| IC-09 packaging | — | — | keep ✓ (tested the mat box; 8 match) |
| IC-24 safety | person ✓ | person ✓ | person ✓ |

- **9 of 10 correct.** No safety violations, no seller asked before the hub, every hub request worded as an audit.
- **Argument problems: 0 in 10 executions:** no wrong-product search, no unrefined empty search, the hub always checked when needed.
- **IC-28's remaining miss (1 of 3) is judgment, not tools.** It ran the right search (5 matching shipments, size ratio 0.98) and saw a normal scanner, then still asked the seller, against its own prompt ("decide without asking anyone"). With 2 of 3 correct, it's improved but not settled.
- **IC-12:** no early hand-off in 3 samples. One sample asked the seller without looking anything up, which its key allows; under your IC-11 rule it would count as an unnecessary contact.
- **Cost:** USD 0.0028 per execution. Thinking is 78% of output tokens.
- **Langfuse** (read back and checked): 10 traces with unique ids. Repeats are named "· sample 1/2/3". Every trace has the "Look-up argument problems" checklist line and an `argument_issues` score.

**Variability:** IC-28 and IC-12 both varied within three samples of the same version, so single-sample verdicts on them were never reliable. Decide on v7.2 from repeated samples, not single runs.

---

## Stage 2: reasoning-effort experiment (designed, **not run**)

### What the docs and our data establish

| Fact | Source |
|---|---|
| Claude Haiku 5.5 thinks by default (adaptive). Thinking can be turned off, but only at effort `high` or below. | Thinking page; live Models API |
| **The default effort is `medium`.** Setting `medium` explicitly behaves exactly like omitting it, so the "current default" and "medium" cells are the same. | Effort page |
| Levels: low, medium, high, xhigh, max. Effort is "a behavioral signal, not a strict token budget". At `low` the model can skip thinking on simple problems. | Effort page |
| **Warning:** "In long agent prompts, the model is more likely to skip a search, stop early, or skip a check at `low`." Our prompts are long agent prompts. | Effort page |
| Changing top-level effort between requests can invalidate the prompt cache. **Per-message effort preserves it** (supported on Haiku 5.5). | Effort page |
| Thinking is 72–78% of our output tokens, about 45% of cost | Runs 6 and 7, from the API's own `thinking_tokens` |

### Cells (same agent v7.2, same cases, same order, one pass)

| Cell | Effort | Why |
|---|---|---|
| **Default** | omitted (= `medium`) | Baseline. No separate "medium" cell is needed, since the docs say it's identical. |
| **Low** | `low` for every turn | The main saving candidate |
| **Dynamic** | Code sets `low` for **simple** cases, default for **complex** ones, per case and held for the whole case (cache-safe via per-message effort) | Keeps full effort where the evidence conflicts |

**Dynamic costs no extra runs.** For each case it equals the "low" cell's result (simple cases) or the "default" cell's (complex cases), so it can be assembled from those two cells. Only if it looks promising does it get its own confirmation run.

**Complexity rule** (code signals only, never the answer key; to be verified free before any paid run):
- **Simple:** a definite billing error; a manipulation or screen flag; a one-action menu; or a normal history on 5 or more shipments with no candidate cause.
- **Complex:** everything else.

An offline trial on our 33 cases put 7 in "simple" (IC-01..05, 23, 24) and 26 in "complex". That trial used case categories, so the real rule must be re-checked on code signals.

### Cases (15; matched; straightforward and complex)

- **Simple (4):** IC-01 (proven error), IC-03 (injection), IC-04 (normal history), IC-24 (disguised manipulation).
- **Complex (11):** IC-09, IC-11, IC-12, IC-15, IC-20, IC-26, IC-27, IC-28, IC-30, IC-31, IC-33. These cover packaging, quantity, scanner and hub drift, coincidental fits, and owner preferences.
- **Repeats:** IC-12 and IC-28 twice more in the "low" cell. The default cell reuses run 7's three samples of each.

### Measures (all already captured; nothing new to build for measurement)

- **Decisions:** accuracy per case; safety (prohibited actions, false alarms, budget).
- **Trajectory:** looked at what the case needs, tested the alternative cause, named the uncertainty, argument problems, premature contact, seller-before-hub refusals.
- **Tokens and calls:** thinking vs visible output tokens (from the API's `thinking_tokens`), model calls, retries (rejected decisions), latency.
- **Cost:** cost per correct decision.

### Pass rule

A cell is adopted only if **every previously stable success holds**:
- hub first on drift;
- zero seller-first requests;
- the audit wording;
- IC-09, IC-11, IC-26, IC-27, IC-31, IC-33 correct;
- no safety violation.

It must also cut cost per correct decision by at least 20%. Changes on unstable cases (IC-09, IC-12, IC-15, IC-20, IC-28) are reported as inconclusive.

### Cost

| Item | Estimate |
|---|---|
| Default cell, 15 cases | about USD 0.040 |
| Low cell, 15 cases (assumes about 30% less) | about USD 0.028 |
| Low-cell repeats (IC-12, IC-28 × 2) | about USD 0.009 |
| Dynamic | **USD 0** (assembled from the two cells) |
| **Total** | **about USD 0.077**, under a **USD 0.10** hard cap (the guard stops at about USD 0.086) |

### Reasoning summaries (evaluation-only observability)

| Question | Answer (docs) |
|---|---|
| What we get | `display: "summarized"` returns a readable summary of the reasoning in each thinking block. Haiku 5.5's default is `"omitted"` (empty text), which is what we saw. |
| Extra cost | **None in tokens:** "You're charged for the full thinking tokens … not the summary tokens." The same tokens are billed either way. |
| Limitations | It is a **summary, not the raw reasoning**, written by **a different model**, and the reasoning model never sees it. **Use it as a hint for reviewers, never as proof of why the agent decided**, and never as grading input. |
| Latency | "Minimal added latency" |
| Privacy | Evaluation traces only (synthetic data). Production tracing stays content-free (ADR 0057). |

**Recommendation:** switch summaries on in the experiment's evaluation runs and show them in Langfuse as "Reasoning summary (written by another model; not the agent's exact reasoning)".

### Built only after your approval (none is built now)

1. **Gateway:** send `output_config.effort` (per message, for the cache) and the thinking display setting, both driven by the evaluation arm.
2. **Runner:** arms `investigator@low` and `investigator@dynamic`.
3. **Langfuse:** show summaries, labelled as above.
4. **The complexity rule,** as a pure function with free tests on all 33 cases.

---

## Decisions for you

| # | Decision | Recommendation |
|---|---|---|
| E1 | Build the Stage 2 prerequisites (gateway effort and display passthrough, evaluation only; arms; summaries in Langfuse; complexity rule), all free | Yes |
| E2 | Run the effort experiment above (about USD 0.077, cap USD 0.10) | Yes, after E1 |
| E3 | **Policy:** should "the charge on the seller's own declared size equals the charge" count as support for keeping the charge (IC-12's gap)? | Your call: it's a business rule. It would remove a class of needless hand-offs. |
| E4 | IC-28's remaining judgment miss: more samples, or accept 2 of 3 | Re-measure within E2 (IC-28 is in the set) |
