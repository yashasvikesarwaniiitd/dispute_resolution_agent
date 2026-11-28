# Run 8: reasoning effort, default vs low (frozen v7.2), plus E3

**Date:** 2026-11-29
**Record:** `runs/inv-focused-paid-20261128T190117Z.json`. **Billed: USD 0.067 of the USD 0.10 cap.**
**Coverage:** 34 executions (17 per arm, fresh and matched, run interleaved). All in Langfuse: 34 traces, 865 scores. 28 traces carry a labelled reasoning summary (the rest are low-effort calls where the model didn't think).
**Free regression suite:** PASS, 4,729 tests, 1 expected failure (AUD-07). Run before the paid run and again after E3.
**Activated:** nothing. Answer keys and guardrails are unchanged.

## 1. Results

| | **Default effort** (`medium`) | **Low effort** | **Dynamic** (estimated: low on simple, default on complex) |
|---|---|---|---|
| Correct / safe fallback / wrong / prohibited | **16** / 0 / 1 / 0 | 14 / 1 / 2 / 0 | 16 / 0 / 1 / 0 |
| Unnecessary seller / hub requests | 1 / 0 | 1 / 1 | 1 / 0 |
| Looked at what the case needs | **17 / 17** | **13 / 17** | 17 / 17 |
| A needed look-up skipped entirely | 0 | **2** (IC-12 #3, IC-31) | 0 |
| Contacted someone before getting the needed information | 0 | **3** | 0 |
| Tested the alternative cause | **9 / 9** | 6 / 9 | 9 / 9 |
| Grounded in cited evidence | 15 / 15 | 13 / 13 | 15 / 15 |
| Argument problems / rejected decisions | 1 / 1 | 0 / 0 | 1 / 1 |
| AI calls / look-ups | 44 / 26 | 36 / 19 | 44 / 26 |
| Output tokens: reasoning + visible | 61.8k = **47.8k (77%)** + 14.0k | 27.7k = **15.4k (56%)** + 12.2k | 60.2k |
| Input: uncached / cache read / cache write | 46.7k / 418k / 50.6k | 35.8k / 385k / **0** | — |
| Mean time per case | 20.9 s | **11.1 s** | 20.6 s |
| Cost / **cost per correct decision** | USD 0.0461 / **0.00288** | USD 0.0213 / **0.00152** (−47%) | USD 0.0438 / 0.00273 (**−5%**) |

**Caching caveat:** the low arm paid **no cache writes**, because it read the cache the default arm had just written (the arms run interleaved). On its own it would pay about USD 0.006 more. **Corrected, low is about −32% per correct decision,** not −47%.

## 2. Did low effort stop early or skip investigations? **Yes.**

| Case | Default | Low | What low effort did |
|---|---|---|---|
| IC-12 #2 | keep charge ✓ (3 look-ups) | **hub ✗** (1 look-up) | Stopped after one look-up and asked the hub needlessly |
| IC-12 #3 | keep charge ✓ (3 look-ups) | **person** (0 look-ups) | Decided with no investigation |
| IC-28 #3 | keep charge ✓ | **seller ✗** | Investigation incomplete (didn't look at what the case needs) |
| IC-31 | hub ✓ (checked the scanner) | hub ✓ (**no look-up**) | Right answer, reached without the check that justifies it |
| IC-30 | seller ✓ (owner's preference) | person (acceptable) | More cautious, less useful |

This is exactly the documented risk: at low effort the model "is more likely to skip a search, stop early, or skip a check" in long agent prompts.

**Simple cases** (IC-01, 03, 04, 24) got identical, correct decisions at both settings. Low was 55–70% cheaper on each, but these cases cost only about USD 0.001, so dynamic effort saves just 5% overall.

## 3. IC-12 and IC-28 (E4)

| | Fresh, default (run 8) | Fresh, low (run 8) | Historical, v7.2 default, summaries off (run 7) |
|---|---|---|---|
| IC-28 | 2 / 3 correct (1 needless seller question) | 2 / 3 | 2 / 3 |
| IC-12 | 3 / 3 acceptable (2 keep charge, 1 seller) | 1 / 3 (hub ✗, person) | 3 / 3 |

IC-28's single miss repeats at default effort in both runs: 2 of 3 each time. It is a **steady judgment pattern** (asking the seller despite 5+ confirming shipments), not noise. It needs a decision-quality fix, not more samples.

## 4. Reasoning summaries (evaluation only)

- **Shown in Langfuse** under "Reasoning summary (written by another model; not the agent's exact reasoning)".
- **Example (IC-28):** "…the authoritative comparison flags it as anomalous, with the medium box PKG-LL-BOX-M confirmed by seven prior shipments as the likely fit…"
- **Cost:** no extra tokens (billing is the full reasoning either way).
- **Limitations:** it's a summary by another model, missing where the model didn't think, and never graded or treated as the agent's explanation.

## 5. E3: the declared-charge basis (built, evaluated free, not activated)

- **Implemented exactly as you approved,** behind prompt v7.3 (inactive). v3 and frozen v7.2 are unchanged (tested).
- **Free evaluation on every case's real briefing:** the rule qualifies **IC-04, 06, 11, 12, 13, 14.**
- **Conflict for your decision:** IC-06, IC-13 and IC-14 are genuine drift cases whose draft keys **prohibit** keeping the charge. In them the drifted size didn't change the price (the same weight slab), so your rule would allow keeping the charge while the scanner doubt remains. Choose one:
  - **(a)** add "no scanner or hub reads high" to the rule; or
  - **(b)** accept keeping the charge there, because no money is at stake.
- **No paid E3 evaluation:** the budget went to the effort experiment.

## 6. Recommendation

1. **Keep the default effort for investigations.** Low effort met the cost target (−32% to −47% per correct decision) but caused material quality loss: 2 fewer correct, 4 investigations skipped or cut short, 3 premature contacts. That fails your "no material deterioration" condition.
2. **Low effort for "simple" cases is safe on this sample** (identical decisions), but it's worth only about 5%. Adopt it only together with other savings.
3. **The 20% target needs other levers,** in order:
   - the low-risk token savings from the audit (about 7–10%);
   - fixing IC-28's judgment pattern (fewer wasted turns and contacts);
   - possibly a per-turn experiment (low effort on look-up turns, default on the deciding turn, via per-message effort, which keeps the cache). Low effort's skipped look-ups make this risky, though.
4. **E3:** decide (a) or (b) above, then run a small paid check on v7.3 (IC-12, IC-04, plus one drift case).

**Budget:** USD 0.067 used of 0.10. The remaining USD 0.033 is not spent.
