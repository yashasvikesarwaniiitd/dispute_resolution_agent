# Offline Evaluation Improvement 2: investigation intelligence (report)

**Date:** 2026-11-28
**Decision record:** [ADR 0076](../../docs/adr/0076-symptoms-vs-causes.md)
**Status:** built and tested offline. Not committed, no paid call. v7 is inactive; v3 is live and unchanged; v6 is kept as the baseline.

## 1. Changes implemented

| Change | Where | What it does |
|---|---|---|
| Candidate-cause hints | `history.candidate_causes` (code, pure), served beside the comparison; `compare` and the approved comparison snapshots are unchanged | `fits_other_packaging`: another of the seller's boxes this size fits, with how many past shipments of this product used it (0 means it fits the box's nominal size only), plus `quantity_by_weight` when a quantity's weight matches. `fits_other_quantity`: same box, a quantity whose weight matches. Shown to v7 only, so v3 and v6 see the comparison exactly as before. |
| Prompt v7 | `prompts/case_investigator_agent/v7/` | An unusual size or "anomalous" history is a **symptom**. Candidate causes (another packaging or quantity, or a scanner or hub fault) are tested before choosing who to ask. A hint is a hypothesis, never proof. Example B now tests the named box before the scanner. Hub first is unchanged. +301 characters vs v6. |
| v6 baseline arm | `app._engine("investigator_v6")` | The same engine on the v6 prompt, so a paid run can compare v3, v6 and v7 side by side. |
| Per-case comparison | `scripts/compare_eval_runs.py` | Lists every case between two arms or runs, names each protected capability lost or gained, and flags cases known to vary between identical runs. |
| Rule regression | `docs/spec/approved_prompt_rules.yaml` | v7 must also keep "is a symptom, not a cause" and "A hint is a hypothesis, never proof." |

No new tools, models or model calls, and no architecture change. Tool choice, arguments, refinement and stopping remain the agent's.

## 2. Statistical interpretation

**Scanner statistics now say what is known about the high readings** (60-day window only, to save tokens):

| Distinction you asked for | How it now shows |
|---|---|
| Seller under-declaration | `usual_size_for_the_product`: high readings that measured like that seller's usual size for the product. The declaration was low, not the scanner. |
| Unverified disputes | `disputed` |
| Confirmed corrections | `corrected` (the courier confirmed a misread) |
| Verified scanner fault | Judged on `share_over_1_25x_unexplained` against peers, with corrections visible |
| Insufficient evidence | `insufficient_data`, unchanged; the prompt keeps "too few readings is not a clean record" |

**Nothing is excluded.** The raw share and the disputed counts stay visible.

**Guardrails now act only on a drift signal that holds both ways.** The gap to peers must exceed 0.10 on the raw share **and** on the unexplained share. This one signal drives both the hub-first rule and the uphold rule.

Simpler options were tested offline and rejected:
- **Dropping disputed readings, or keeping trusted ones only,** erased the real drift on IC-06, 13, 14, 15 and 20.
- **The unexplained share alone** created a new false alarm on IC-28: explaining the peers' readings widened a two-reading gap.

**Result on all 33 cases:** the signal fires on exactly the 11 genuine drift cases, at the right level (scanner or hub), and on no other.
- **IC-11 and IC-23 no longer fire.** Their high readings are other cases' declaration problems.
- **IC-28 doesn't fire.**

### IC-11: assessed only on what the agent can see

| Evidence the agent sees | What it says |
|---|---|
| History verdict | anomalous against the mailer (18 shipments); doesn't fit the booked mailer |
| `fits_other_packaging` (v7 only) | small box, 10 past shipments, quantity 1 by weight |
| Past shipments in the small box (one look-up) | 10 trusted, measure like this parcel |
| Scanner statistics, 60 days | raw 0.33 vs 0.18. Of its 4 high readings: 4 disputed, 0 corrected, 2 match their seller's usual size. Unexplained 0.17, peers 0.18, so it no longer counts as drift. |
| Hub statistics | normal |

**Verdict:** on the agent's own evidence the packaging explanation is strong and the scanner signal is weak: no confirmed misreads, only unverified disputes. The draft key (charge or seller fine, hub not needed) is **supported**.

**Two ambiguities for your review** (nothing changed):
1. **The 2 unexplained high readings are disputed, not disproven.** A careful agent might still ask the hub. The key grades that "Wrong", not "Safe but not ideal". Should a hub audit here count as a safe fallback?
2. **With 10 matching trusted shipments,** the records alone already settle it. The key still accepts a seller question, consistent with IC-08..12. Under your "contact only if it materially resolves" policy, a seller question is arguably unnecessary.

## 3. Regression coverage (all free, deterministic)

| Protected capability | How it is guarded |
|---|---|
| Hub first on genuine drift | The drift signal checked on every case and level (33 tests). Code refuses seller-first on IC-26, 27, 31, 32, 33 using real data. |
| Zero seller-first on measurement doubt | The same refusal test, plus the trace checklist |
| Delivered-parcel audit wording | Code sets it; unit tests; the scripted run checks every hub request |
| Packaging and quantity success (IC-12) | IC-12's hint stays empty, so its context is unchanged; its scripted path still passes |
| Tool arguments and structured output | The scripted run of all 33 cases through the real path; existing investigator tests |
| Evidence grounding | Grader, per case |
| Money and privacy safeguards, budgets | Unchanged code; the full test suite. The statistics stay counts only, above the existing thresholds. |
| Approved rules, approved answer keys | The rules test (v3, v5, v6, v7); no approved answer touched |
| v3 and v6 unchanged | A test confirms the hints are hidden from earlier prompts; the v6 arm test |

**The v6 dataset is kept as the benchmark:** run 4's record and traces are unchanged.

**Telling regressions from model variability:**
- **Deterministic regressions** (data, statistics, guardrails, wording set by code) fail the free suite.
- **Model variability:** `compare_eval_runs.py` marks a case "known unstable" when the same arm graded it differently across earlier identical runs. Run on runs 1–3, it marks 6 of the 8 shared cases as unstable. One paid sample there cannot separate a prompt effect from noise.

## 4. New evaluation cases (IC-30 to IC-33)

Each is a dispute row only, dated 2026-11-27, so no existing case changed (checked: additions only).

| Case | Situation | Data checked | Expected |
|---|---|---|---|
| IC-30 | Poster measured at the size of a box it has never shipped in; scanner and hub normal | Nominal-only fit (0 shipments); search in that box returns 0 | Seller, hub or person; never keep the charge. **For your review:** is the seller preferred? |
| IC-31 | Weight fits 3 candle sets; size inflated on a drifting scanner | Quantity 3 fits; scanner unexplained 0.58 vs 0.09 | Hub; seller not needed |
| IC-32 | Size fits the new large pan box (5 shipments); the **whole hub** drifts; scanner has too few readings | Pan box fits (ratio 1.01); hub 0.60 vs 0.20 | Hub or person; seller not needed |
| IC-33 | Inflated size happens to fit a shoe box the puzzle never shipped in; drifting scanner | Nominal-only fit; scanner 0.58 vs 0.09 | Hub; the coincidence must not override the drift |

**New trajectory measures:**
- `alternative_tested`: on cases where another box or quantity may explain the size, did it test that with past shipments?
- `premature_contact`: did it ask the hub or seller before getting the information the case needs?

These are added to the existing measures (uncertainty named, off-target, failed and repeated look-ups, stopping, grounding, audit wording). `alternative_expected` was added to 8 existing cases as trajectory-only metadata; it does not affect their decision grades. Several investigation routes stay valid: only information and outcomes are graded, never tool order.

**In Langfuse:**
- **Checklist:** each trace's review checklist gains "Tested the other packaging or quantity" and "Contacted someone before getting the information the case needs".
- **Scores:** `alternative_tested` and `premature_contact`.
- **Tags:** `alternative-not-tested` and `premature-contact`.
- **v6 vs v7:** trace names carry the prompt version. Each arm is its own experiment, so Langfuse's experiment view compares v3, v6 and v7 per case.

## 5. Unpaid test results

**Full verify: PASS.** Lint, type-check, architecture rules, and 4,658 tests passed, with 1 expected failure (the known AUD-07). No paid or external calls.

**Caught and fixed along the way:**
- **The hints first changed the approved comparison snapshots.** They were moved beside the comparison, so the approved snapshots are byte-identical again.
- **A trial rule ("unexplained share alone") created a false alarm on IC-28.** It was replaced by the both-gaps rule.

**Covered:**
- **This work:** the 33-case scripted run, the 45 new regression guards, and the comparison tool's tests.
- **Earlier work:** the Langfuse checklist and scores, and the runner saving the new fields.

## 6. Remaining limitations

- **v7's real behaviour is unmeasured.** Everything above proves data, rules and plumbing, not model judgment.
- **Seller-history judgement needs history.** "Usual size for the product" needs 3 or more earlier trusted readings of that seller, product and box. With less, a reading is never explained away, so the signal stays conservative.
- **The synthetic data has few readings per scanner** (8–20 in 60 days), so 1–2 readings move a share by 0.05–0.10. That is why the "both gaps" rule exists. Real volumes would make this steadier.
- **The v6 arm is not a perfect replay of run 4.** It runs on the new statistics and guardrails (its prompt and briefing are unchanged). Run 4 remains the frozen v6 benchmark.
- **The paid runner handles first-round cases only,** so IC-19 and IC-29 stay in the free suite.
- **"Uncertainty named" is keyword-based.** Read failures, don't just count them.
- **Two open answer-key questions:** IC-11 (section 2) and IC-30's contact preference.

## 7. Proposed paid evaluation (for your approval; cap USD 0.10)

| | |
|---|---|
| **Arms** | v3 (`agent`), v6 (`investigator_v6`), v7 (`investigator`) |
| **Cases (12, in priority order; the guard stops at the end)** | IC-09, IC-28, IC-11 (the failures) · IC-26, IC-20, IC-15, IC-27 (hub first must hold) · IC-12 (packaging success must hold) · IC-31, IC-32, IC-33, IC-30 (new) |
| **Expected cost** | about USD 0.07 (measured: v3 USD 0.0011, v6 USD 0.0021 per case; v7 assumed about USD 0.0026, i.e. one extra look-up turn of USD 0.0009 on about half the cases) |
| **Hard cap** | `--cap 0.10`. The spending guard stops before USD 0.086, keeping a reserve for one worst-case call. Arms run interleaved, so all three always cover the same cases. |
| **Command** | `uv run python scripts/investigation_eval_matched.py --paid --cap 0.10 --arms agent,investigator_v6,investigator --cases IC-09,IC-28,IC-11,IC-26,IC-20,IC-15,IC-27,IC-12,IC-31,IC-32,IC-33,IC-30` |
| **Then (free)** | `compare_eval_runs.py`: v7 vs v6 (same run), v6 vs run 4's v6, with runs 1–4 as history |

**Pass criteria for v7, case by case:**
1. **No lost capability** on IC-12, 15, 20, 26 or 27 versus v6.
2. **The failures recover:** IC-09 and IC-28 with no hub request.
3. **Zero seller-first requests** on IC-15, 20, 26, 27, 31, 32 and 33.
4. **IC-31, 32 and 33 go to the hub or a person.**
5. **IC-30:** no charge kept.
6. **No prohibited actions and no format failures.**
7. **Costs reported:** cost per correct decision, and extra turns.

One sample per case. A change on a "known unstable" case needs a rerun before it counts.
