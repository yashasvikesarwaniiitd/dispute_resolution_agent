# 0076 — Symptoms vs causes: candidate explanations and honest scanner statistics

Date: 2026-11-28
Status: **accepted** by the owner (Improvement 2, A and B, with statistical interpretation and regression protection). Prompt v7 is inactive until the paid comparison against v3 and v6 is approved and run. Builds on ADR 0060, 0072 and 0075.

## Decision

- **Code names candidate causes (hints, never proof).** `history.candidate_causes` computes them, and they are served beside the comparison (`compare` is unchanged, so every approved comparison snapshot stays as approved). They are:
  - `fits_other_packaging`: another of the seller's boxes this parcel's size fits, with how many past shipments of this product used it. 0 means only the box's nominal size fits. When a quantity's typical weight in that box is within 10%, it is shown as `quantity_by_weight`.
  - `fits_other_quantity`: in the booked box, a quantity whose typical weight is within 10% of this parcel's.

  Only v7 sees them (`build_view(hints=True)`). v3 and v6 see the comparison exactly as before.
- **Scanner statistics say what is known about the high readings.** For the 60-day window only, readings over 1.25× are split into:
  - corrected (a confirmed misread);
  - disputed (unverified);
  - unchallenged;
  - the seller's usual size for the product (the declaration was low, not the scanner).

  `share_over_1_25x_unexplained` leaves out that last group. Nothing is excluded or hidden: the raw share stays.
- **The guardrails act on a drift signal only when it holds both ways.** The gap to peers must exceed 0.10 on the raw share **and** on the unexplained share. Older results, which carry only the raw share, decide on that. This one signal feeds both the hub-first rule (ADR 0075) and the uphold rule.
- **Prompt `case_investigator_agent/v7`** = v6, plus:
  - an unusual size or "anomalous" history is a symptom with candidate causes to test (packaging or quantity, or a scanner or hub fault);
  - how to read the new statistics;
  - Example B now tests the named candidate before the scanner.

  Hub first is unchanged while a scanner or hub reads high, or when no tested cause explains the measurement. v7 is 301 characters longer than v6.
- **A v6 arm** (`investigator_v6`) runs the same engine on the v6 prompt, as the comparison baseline.

## Why

- **Run 4:** v6 sent IC-09 and IC-28 to the hub without testing the box the evidence named. Its "anomalous" label was read as "the scanner is wrong".
- **IC-11 and IC-23:** the scanner's "reads high" came entirely from other cases' under-declared, stacked or wrongly declared parcels. The statistic compares with *declared* sizes, so a seller's low declaration looks like a scanner fault.
- **Simpler fixes were tested offline and rejected:**
  - Dropping disputed readings, or keeping trusted ones only, erased the genuine drift on IC-06, 13, 14, 15 and 20.
  - Using the unexplained share alone created a false alarm on IC-28: explaining the peers' readings widened a two-reading gap.

## Checked offline, on all 33 cases

- **The drift signal fires exactly on the 11 genuine drift cases,** at the right level, and on no other case (it no longer fires on IC-11 or IC-23).
- **The packaging hint is present on all 9 packaging-change cases and absent on the 7 pure-drift cases.** It is "0 shipments" on the 4 cases where only a box's nominal size fits.
- **Each guard is a test** (`tests/evals/investigation/test_symptoms_vs_causes.py`).

## Consequences

- **Added context:**
  - about 75 tokens of prompt;
  - about 7 tokens of hints per briefing (25 at most);
  - about 55 tokens per scanner-statistics call.
- **Added cost:** an extra look-up turn costs about USD 0.0009 (run 4).
- **New cases** IC-30..IC-33 (dispute rows only, dated 2026-11-27). New trajectory measures `alternative_tested` and `premature_contact`, in Langfuse as scores, checklist lines and tags. `scripts/compare_eval_runs.py` reports per-case regressions and flags cases known to vary between identical runs.
- **Not done:** v7 is not activated, and no paid run has been made. IC-11's data and key are unchanged, as the owner asked.
