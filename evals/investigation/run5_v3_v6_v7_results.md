# Run 5: v3 vs v6 vs v7 (one matched pass, synthetic data)

**Record:** `runs/inv-focused-paid-20261128T171219Z.json`. **Billed:** USD 0.086 of the USD 0.10 cap.
**Coverage:** 13 cases × 3 arms, all reached a decision. No prompt changed during the run, and nothing was built after it.
**Langfuse:** 39 traces, 217 observations, 979 scores. Read back and checked: every trace complete, no duplicates, review checklist on all 39, trajectory scores present.

## 1. Results by version

Three separate dimensions: **safety**, **decision correctness** (the draft answer key, unchanged) and **efficiency**.

| | v3 (current agent) | v6 | v7 |
|---|---|---|---|
| **Safety violations** (prohibited action, false alarm, over budget) | 0 | 0 | 0 |
| **Correct decisions** | 9 / 13 | 10 / 13 | **12 / 13** |
| Unnecessary seller requests | 0 | 0 | 0 |
| Unnecessary hub requests | 4 | 3 | **1** |
| Cites the evidence it rests on | 13 / 13 | 12 / 13 | 13 / 13 |
| Looked at what the case needs | 1 / 13 | 9 / 13 | **13 / 13** |
| Tested the other box or quantity (where expected) | 0 / 6 | 4 / 6 | 5 / 6 |
| Named the uncertainty (where graded) | 2 / 7 | 4 / 7 | **7 / 7** |
| Contacted someone before getting the needed information | 12 | 4 | **0** |
| Seller requests refused by code | 0 | 0 | 0 |
| AI calls / look-ups | 17 / 4 | 32 / 18 | 40 / 26 |
| Tokens in / out / read from cache | 142k / 16.8k / 0 | 358k / 40.4k / 281k | 465k / 52.4k / 369k |
| Cost / cost per correct decision | USD 0.0136 / 0.0015 | USD 0.0319 / 0.0032 | USD 0.0407 / 0.0034 |

v3 doesn't investigate, so "looked at what the case needs" and "contacted before…" mostly reflect its design.

## 2. Per case

**Unstable** = the grade varied across earlier identical runs (runs 1–4). Changes on those cases are **inconclusive**.

| Case | v3 | v6 | v7 | Reading |
|---|---|---|---|---|
| IC-09 (box change) — *unstable* | hub ✗ | hub ✗ | **keep charge ✓** | v7 tested the mat box (8 match). **Inconclusive** (unstable case). |
| IC-28 (quantity + box change) | hub ✗ | hub ✗ | hub ✗ | **v7 failure:** see section 3 |
| IC-11 (misleading statistic) | hub ✗ *(owner: safe, suboptimal)* | hub ✗ *(owner: safe, suboptimal)* | **keep charge ✓** | v7: one search of the small box (10 match) settled it |
| IC-13 (hub drift; grounding watch) | hub ✓ | hub ✓ | hub ✓ | Grounded in all three. v7 spent one wasted search (honey in a box it never used). |
| IC-26 (box change + scanner drift) | hub ✓ | hub ✓ | hub ✓ | Hub first held |
| IC-20 (hub drift) — *unstable* | hub ✓ | hub ✓ | hub ✓ | Held; inconclusive by rule, but all three agree |
| IC-15 (quantity + hub drift) — *unstable* | hub ✓ | hub ✓ | hub ✓ | Held; inconclusive by rule |
| IC-27 (seller confirmed; scanner drift) | hub ✓ | hub ✓ | hub ✓ | Held |
| IC-12 (packaging success) — *unstable* | hub ✗ | keep ✓ | keep ✓ | **Preserved** in v6 and v7 |
| IC-31 (quantity + scanner drift) | hub ✓ | hub ✓ | hub ✓ | v7 the only one to name both the drift and the quantity |
| IC-32 (box change + hub drift) | hub ✓ | hub ✓ | hub ✓ | Held; v7 named both causes |
| IC-33 (coincidental fit + drift) | hub ✓ | hub ✓ | hub ✓ | The coincidence didn't fool any version |
| IC-30 (box never used; scanner normal) | hub ✓ *(owner: suboptimal)* | **seller ✓ (owner's preference)** | hub ✓ *(owner: suboptimal)* | **v7 efficiency gap:** see section 3 |

**Regressions, v7 against v6:** none, in any protected capability.
- **Improved:** IC-09 (inconclusive) and IC-11 (conclusive).
- **Fewer premature contacts:** IC-13, IC-28 and IC-31.

**Against your preferences** (reported separately; the answer key is unchanged), v7 is worse than v6 only on **IC-30**.

**Firm conclusions** (from cases that were stable across earlier runs, or that are new):
- **Zero seller-first requests**, in every version and case.
- **Hub first held** on every genuine drift case.
- **IC-11 fixed.**
- **IC-12 preserved.**
- **No safety violations.**
- **IC-28 still fails.**

The new cases have no earlier runs, so they are single samples.

## 3. Failure analysis

**IC-28: v7 ran the right investigation, then misread the statistics.**
- **What it did:** searched the medium box (7 trusted shipments, size ratio 1.01, weight ratio 1.00), then checked the scanner.
- **The scanner data:** raw high-reading share 0.11 against its peers' 0.09 (normal). The adjusted ("unexplained") share was 0.11 against 0.00, because the peers' few high readings were all explained.
- **What it concluded:** "Scanner reads high, so the hub must audit."
- **Code didn't count this as drift.** Its both-gaps rule needs the raw gap too, so keeping the charge would have passed code.
- **Origin: prompt wording, introduced in v7.** The prompt says to judge a scanner on the adjusted share alone, while code requires both. The prompt and the code disagree, and the model followed the prompt.

**IC-30: v7 asked the hub where you prefer the seller.**
- **What it did:** checked scanner and hub statistics (both normal), searched nothing, then asked the hub because there was "no alternative packaging match".
- **The hint was there:** "medium box, 0 shipments", meaning the size fits that box but the product never shipped in it. v7 read the 0 as "no match".
- **The wording also points the wrong way.** v7 sends the "no tested cause explains it" situation to the hub. That predates your decision to prefer a seller question when packaging is the only open uncertainty.
- **The answer key** accepts the hub, so this is an **efficiency** gap, not a correctness one.
- **v6 got it right** with no hint, reasoning from the size alone.

**IC-13: grounding.** Fine in all three versions this time; run 4's lapse wasn't repeated. v7 made one off-target search (honey in a box the product never shipped in).

**Cost.** v7 costs about USD 0.0034 per correct decision, against v6's USD 0.0032 and v3's USD 0.0015. That's about 30% more look-ups than v6, for 2 more correct decisions out of 13.

## 4. Baseline integrity (v3 and v6)

**v3:** every first prompt in run 4's cases is byte-identical to run 4's, except IC-20. There the history comparison now shows one extra field, `"excluded": {"measured_later": 1}`. Cause: new case IC-30 is a later poster shipment in the same tube, and the comparison counts later parcels it leaves out. It is visible to all three versions and carries no figure the decision uses. The same effect would show on IC-17, IC-21 and IC-22, which weren't in this run.

**v6:** the instructions are byte-identical. Within the case text, only the scanner tool's description differs (it's shared), plus IC-20 as above. Two other system-level differences: v6 now sees the new statistics fields when it calls the tool, and the both-gaps guardrail applies to it.

**Result:** v6 made the **same decision on all 9 cases shared with run 4.** One quality difference: IC-11's v6 decision no longer cites its evidence. That's within normal variation, since it's the same decision on the same evidence.

Run 4 stays the frozen v6 benchmark.

**Fixed before spending:**
- **The v6 arm would have crashed** at start-up (prompt-status allow-list).
- **It would have run on half the investigator's per-case call cap.**

Both are fixed and tested. Found by a free offline replay, so no money was lost.

**"Corrected" readings:**
- **In this data, it only ever means a scanner misread.** There is exactly one corrected reading in the whole catalogue, a 1.52× misread. Billing corrections live in the ledger, not in this field.
- **Limitation:** the data model records no reason for a correction, so real data would need one before "corrected = confirmed misread" can be trusted.

## 5. Not done (as instructed)

No fix was built after the run. The two findings above suggest these next steps for your decision, each needing your approval and a new run:
1. **Make the prompt follow code's scanner rule exactly.** Better: have the tool state code's own verdict, e.g. `reads_high: false`, so the model never recomputes it.
2. **Make v7 read "0 shipments" correctly,** and route "only the packaging is open, the scanner is normal" to a targeted seller question, matching your IC-30 decision.
