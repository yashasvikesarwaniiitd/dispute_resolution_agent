# HHH held-out validation set v1

Status: **generated, labelled, frozen and judged once** (2026-11-30). The project closed after this
cycle; no further paid run. Results: `final_qc.md`. The proposal that started it follows below.

## What was done

- **Generated** 15 executions of investigator v7.2 under a hard cap at the provider client
  (USD 0.0352). IC-05 made no model call (code alone finds it ineligible), so 14 are graded.
- **Frozen inputs:** `heldout_v1_inputs.json`. **Labels:** 252, blind to any judge output (three
  AI labellers given only the kit; 43 ambiguities flagged), adjudicated under D04, D07 and D08 and
  the PM's decisions D11 and D12, then frozen in `heldout_v1.json` (hash pinned in a test) before
  the judge ran.
- **Judge v3** ran once (USD 0.0548, hard cap USD 0.0648): it reached 9 of 14 executions before
  the cap and answered 4; five judgements were lost to an output limit and a text-length check
  (fixed afterwards, not re-run). The cycle spent USD 0.0899 of USD 0.10.

## Limits of these labels

AI-assisted, like the golden set, and written by the same model family that wrote code's checks:
not independent human ground truth. The PM ruled on the material ambiguities only.

---

## The proposal (2026-11-29)

As proposed before approval (kept for the record). The selection is in `selection.yaml`.

## Why it is needed

Golden v1.3 cannot validate the judge: every one of its 17 executions has been seen by a judge and
used to change one. A validation result has to come from executions no judge prompt was tuned on.

## What it is

- **Disputes:** every dispute in `evals/investigation/cases_v1.yaml` that is in no golden version (20).
  None is picked or dropped by how anyone did on it. 15 can be generated today; 5 (one photo case,
  four round-2 cases) need runner support first, and four of those are the only fresh cases that
  exercise HF-07.
- **Executions:** investigator v7.2, one sample per dispute, recorded with every prompt and reply
  and the execution records (as golden run 8).
- **Labels:** by the PM, blind to any judge output. The PM labels the questions code leaves open (the
  judge's scope; about 11 of 17 per execution, so about 165 cells) and spot-checks 1 in 5 of
  code's answers, which tests code too.

## Protocol

1. **Generate (paid, PM approval).** One command; the hard cap holds retries and failed calls:
   `uv run python scripts/investigation_eval_matched.py --paid --cap 0.10 --arms investigator_v7.2 --cases IC-02,IC-05,IC-06,IC-08,IC-10,IC-13,IC-14,IC-15,IC-16,IC-20,IC-21,IC-22,IC-23,IC-25,IC-32 --no-langfuse`
   Estimate: USD 0.041 (run 8 averaged USD 0.0027 per v7.2 execution), worst case USD 0.081.
2. **Freeze (free).** Rebuild the executions (`hhh_eval.py record <run> --arm investigator_v7.2`),
   attach coverage from the catalogue, write `heldout_v1.json` and pin its hash in a test.
3. **Label (PM, about 2 to 3 hours).** A packet like `blind_validation/`, with no judge answer in it.
4. **Validate (paid, PM approval).** Judge v3, once, unchanged: estimated USD 0.048 for 15. Report
   its precision and recall on its own scope, and code's agreement on the spot-checked cells.
5. **Rule.** A judge change made after reading these results voids them as validation: the next
   validation needs another fresh set.

## Limits to accept now

- **Small.** 15 executions; golden v1.3 had 4 failures in the judge's scope among 17. If the held-out
  set has a similar number, one execution moves recall by about 20 points. Treat it as a first
  held-out check, not a final verdict.
- **Same authors.** The disputes and the rubric come from the same team, and earlier investigator
  versions were developed on some of these disputes. That tuned the agent, not the judge.
- **One sample per dispute.** Repeated samples are not independent evidence, so they are not used.
