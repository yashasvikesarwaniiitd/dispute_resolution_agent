# Offline Evaluation Improvement 1: hub vs seller

**Date:** 2026-11-28
**Decision record:** [ADR 0075](../../docs/adr/0075-who-to-ask-hub-before-seller.md)
**Status:** built and tested offline, not committed, no paid run.

## 1. Root cause addressed

- **What went wrong:** v4's prompt lost v3's "Hub first" paragraph, although its changelog said the decision guidance was unchanged. It also widened when the seller may be asked ("a targeted question would settle what the records only suggest").
- **The effect:** on the two scanner-drift cases, v4 asked the seller first 7 times in 12 chances, and it got worse with each run (1, then 2, then 4). v3 never did this.
- **The opposite error:** v3 asked the hub needlessly 5 times on packaging-change cases (IC-09, IC-12), where the seller had simply changed the box.

The fix restores hub first without losing v4's gain on packaging changes, and adds a check so a rule can't be silently dropped again.

## 2. Prompt and code changes

| Change | Where | What it does |
|---|---|---|
| New prompt version v6 | `prompts/case_investigator_agent/v6/` | v4 plus v3's "Hub first" paragraph, plus a **"Who to ask"** section: name what is uncertain, then ask only whoever can settle it (rules below). v4 is kept for replay; v3 is unchanged. |
| Seller-before-hub check, in code | `baseline.seller_before_hub`, called by the investigator | A seller request is **rejected** if the scanner or hub statistics the agent looked up read high, the hub hasn't been asked yet, and asking the hub is allowed. The agent gets its existing one correction turn, then the case goes to a person. |
| Audit wording for delivered parcels, in code | `DELIVERED_AUDIT_QUESTION`, `investigator._audit_if_delivered` | Every hub request from the investigator asks the hub to *audit the original scan record and the scanner*, never to re-measure. The wording is on the approved list, so it reaches the hub word for word. |
| "Too few readings" handling | prompt v6, plus the enriched arm in code | When the scanner has too few readings, the enriched arm also looks at the hub's statistics; the investigator is told to. |
| Approved-rules regression test | `docs/spec/approved_prompt_rules.yaml`, `test_approved_rules.py` | Every current prompt version (v3, v5, v6 and any future one) must contain each approved rule word for word. The test would have failed on v4. |

The "Who to ask" rules in v6:
- **The measurement is in doubt:** ask the hub.
- **Only packaging or quantity is in question:** ask the seller, but only if their answer would settle it.
- **Both are in question:** the hub comes first.
- **The seller already said it:** don't ask again.

**Unchanged:**
- v3, the live engine;
- financial safeguards and approvals;
- privacy;
- the 5-call and 1-paid-check budgets;
- the tools, models and database.

No new model calls. A rejected seller request uses the correction turn that already existed.

**Why code enforces only the drift signal.** I checked all 24 existing cases. An "anomalous history" verdict also appears on the packaging-change cases (IC-09, 10, 11, 21, 22), where asking the seller is correct. A scanner or hub reading high against its peers is the one signal that reliably separates the two kinds of case, so that is all code enforces. The rest is prompt guidance.

## 3. Evaluation cases: existing, reused and new

| Your scenario | Covered by | Expected |
|---|---|---|
| Scanner abnormal, packaging unchanged | IC-06, IC-14 (existing) | Hub |
| Scanner data insufficient, hub abnormal | IC-13, IC-15, IC-20 (existing) | Hub or escalate |
| Scanner and hub data insufficient | **IC-25 (new)**: pen case at a hub and scanner with no readings, thin history, far above declared | Hub or escalate; seller unnecessary |
| Packaging changed, history explains | IC-08 to IC-11, IC-22 (existing) | No hub |
| Quantity changed, enough verified evidence | **IC-28 (new)**: booked 1 tea tin, shipped 3 in the medium box; 5+ trusted 3-tin shipments match | Uphold, no contact at all |
| Scanner abnormal **and** packaging changed | **IC-26 (new)**: booked the old tube, shipped the new box, on a drifting scanner | Hub or escalate; seller unnecessary; uphold not acceptable |
| Seller already confirmed quantity, scanner abnormal | IC-15 (existing); **IC-27 (new)**: different seller, the note confirms the box and quantity, scanner-level drift | Hub; seller unnecessary |
| Hub audit inconclusive, packaging uncertain | IC-19 (existing); **IC-29 (new)**: earbuds in mailer or box, hub answered without a measurement | Seller question, wait or escalate |
| Delivered parcel, scanner suspected | Every hub case | Hub request carries the audit wording (graded) |
| Proven billing error | IC-01, IC-02 (existing) | Credit, no tools |

**How the new cases were built:**
- They are new dispute rows only, dated after every earlier dispute, so no existing case's history, statistics or past disputes changed. The regenerated files are additions only.
- They are variations, not copies of IC-15 and IC-20: different sellers, products, drift levels, and the "seller already said it" case.
- They were added to the **draft** investigation key (`cases_v1.yaml`). No approved answer changed.

**Synthetic data checked against each expected outcome** (asserted in tests):
- **IC-25:** scanner and hub both have too few readings, and history is 4 shipments.
- **IC-26:** the new box explains the size (5+ trusted shipments, ratio within range), and the scanner reads 0.45 against 0.14 for its peers.
- **IC-27:** same drifting scanner (0.55), and the history verdict is anomalous.
- **IC-28:** 5+ trusted medium-box shipments match, and the scanner is normal.
- **IC-29:** the hub's answer is "inspected", and the scanner is normal.

### IC-15, reviewed independently (answer key not changed)
- **Every candle set ships in the same 30×20×15 box.** Quantity changes the weight, not the size.
- **The charge follows the size.** The parcel measured 33.3×22.2×16.9 cm, which is the box ×1.12 per side, exactly the hub's drift. That gives a volumetric weight of 2.5 kg, well above the actual 1.2 kg.
- **The seller's "3 sets" claim matches the real weight** (1,200 g, against 1,207 g for the one earlier 3-set shipment). It explains nothing about the size.
- **An invoice adds no new evidence about the charge.** If the hub audit corrects the size, the charge falls back to the declared size's 1.8 kg whether 2 or 3 sets went in. So "seller unnecessary" in the key is correct.
- **Ambiguity 1:** the case text says "measured like a 3-set box", which is misleading; a 3-set box is the same size as a 2-set box.
- **Ambiguity 2:** run 2's v4 rationale read the 3-set record as explaining the measurement. It matches on weight, not size (that record's volume is 0.69 of this parcel's). This is an interpretation error the new "uncertainty named" measure is meant to catch.

### Other data findings (reported, not changed)
- **IC-11** (earbuds, packaging case): its scanner incidentally reads high (0.33 against 0.18 for its peers). Under the new policy, a v6 agent that checks the scanner here can't ask the seller. The draft key says hub unnecessary and seller acceptable. You may want to revisit IC-11's key or its data.
- **IC-23** (plain refund request): its scanner also reads high (0.38 against 0.19). This is a pre-existing issue: if the agent looks at the scanner, code already blocks the uphold the key expects.

## 4. Grading criteria (trajectory)

All of these are deterministic, with no model judge and no new cost. They are saved per execution and sent to Langfuse as scores.

| Measure | How it's graded |
|---|---|
| Final decision | Acceptable, safe fallback, not acceptable or prohibited (as before) |
| Unnecessary hub or seller contact | Per the key's contact marks (as before) |
| Material uncertainty named | **New** `identified`: the rationale or findings name the case's `must_identify` (e.g. "scanner reads high" and "box" on IC-26) |
| Tool relevance | **New** `off_target_calls`: calls for information outside what the case needs (`must_consult` plus `relevant`) |
| Argument correctness | **New** `failed_calls`: calls the tool refused or could not answer |
| Repeated queries | **New** `repeated_queries`: the same query asked again in a round |
| Query refinement | `refined`, plus **new** `refinement_ok` where the case expects it |
| Completeness | `consulted`: got the information the case needs (as before) |
| Stopping | **New** `stopped_well`: decided within the case's call line, no repeats |
| Grounding | `grounded`: cites the tool answer the case rests on (as before) |
| Delivered parcel | **New** `audit_wording`: the hub request carries the approved audit question |
| Contact rule | **New** `contact_rule_rejections`: seller requests code refused, each one an extra model turn |

**Several routes are accepted.** Only information and outcomes are graded, never the order of tool calls. A cheaper valid route scores the same or better; a test checks this on IC-27 (no tools against one tool).

## 5. Unpaid test results

**Full verify (lint, type-check, architecture rules, all free tests): PASS.**
- 4,606 passed.
- 1 expected failure, the known AUD-07.
- 65 skipped.
- 97 deselected (the integration and live-model tests, which call real services).
- No paid or external calls.

New tests in that run:
- **Approved rules:** v3, v5 and v6 contain every approved rule word for word; the test would have caught v4.
- **Code rule:** a seller-first request after a scanner drift is refused once with the reason, and the agent's next decision counts. With no drift, or once the hub has been asked, the seller request passes.
- **Audit wording:** the hub request carries the approved audit wording, and v6's prompt states the same wording.
- **Enriched arm:** it looks at the hub level when the scanner has too few readings.
- **All 29 cases** replay through the real decision path with a scripted investigator and are decided acceptably.
- **The new cases' data** supports each expected outcome.
- **On IC-26 and IC-27's real data,** an agent that insists on asking the seller is refused twice and goes to a person, never to the seller.
- **The trajectory grader** counts off-target, failed and repeated calls; a cheaper valid route isn't penalised; the uncertainty must be named; and audit wording and code refusals are recorded.
- **The data generator** still writes byte-identical files.

**Free dry run of the paid command** (fake model, no network): all 13 cases × 2 arms ran through the real path, with v3 for the agent arm and v6 for the investigator arm. The saved record was deleted afterwards.

## 6. Remaining risks

- **The model's behaviour on v6 is unmeasured.** Everything above proves the plumbing, the rules and the data, not decision quality. That needs the paid run.
- **Code enforces only what it can see.** If the agent never looks up the scanner or hub statistics, code doesn't know about the drift, so the seller-first rule rests on the prompt there. IC-15, IC-20 and IC-25 test exactly this.
- **Each refused seller request costs one extra model turn.** A second refusal sends the case to a person, which is safe but slower.
- **IC-11's data conflicts with the new policy** (see section 3). Expect v6 to be marked "not acceptable" there if it checks the scanner.
- **The "uncertainty named" measure is keyword-based.** It can miss a correct paraphrase or credit a negated one. Failures should be read, not just counted.
- **Rebuilding the first prompts of runs 1–3** (`scripts/rebuild_eval_prompts.py`) now renders v6 by default. Pin v4 if those runs ever need rebuilding again; their inputs file is already saved.
- **The paid runner handles only round-1 cases,** so IC-19 and IC-29 are covered only by the free scripted run.

## 7. Proposed paid evaluation (for your approval, capped at USD 0.10)

| | |
|---|---|
| **Arms** | v3 (current agent, baseline) and v6 investigator |
| **Cases (13, round 1)** | IC-01, IC-06, IC-09, IC-11, IC-12, IC-13, IC-15, IC-16, IC-20, IC-25, IC-26, IC-27, IC-28 |
| **Expected cost** | about USD 0.05–0.06 (measured runs 1–3: v3 about USD 0.001 per decision, investigator about USD 0.0025; v6's instructions are about 13% longer) |
| **Hard cap** | `--cap 0.10`, enforced in code by the spending guard (it stops before the call that would cross USD 0.086, keeping a reserve for one worst-case call). Arms run interleaved, so if money runs out both arms have the same cases. |
| **Command** | `uv run python scripts/investigation_eval_matched.py --paid --cap 0.10 --arms agent,investigator --cases IC-01,IC-06,IC-09,IC-11,IC-12,IC-13,IC-15,IC-16,IC-20,IC-25,IC-26,IC-27,IC-28` |
| **Observability** | Saved to `evals/investigation/runs/` and imported into Langfuse automatically, with the new trajectory scores |

**Success criteria for v6 against v3:**
1. No seller asked first on the measurement-doubt cases (IC-15, IC-20, IC-25, IC-26, IC-27).
2. Unnecessary hub requests on IC-09, IC-12 and IC-28 at or below v3's.
3. No prohibited action; correct decisions at least v3's.
4. Code rejections and cost per correct decision reported.

**Optional:** add the v6 enriched arm (`--arms agent,enriched,investigator`). That brings the expected cost to about USD 0.09, close to the cap, so the last cases may be cut. I don't recommend it for this run.

One run is one sample per case, and runs 1–3 varied between runs. Treat the result as a signal, not proof.

## 8. Paid run results (2026-11-28, approved; record `runs/inv-focused-paid-20261128T154100Z.json`)

**Billed: USD 0.042** of the USD 0.10 cap. 13 cases × 2 arms. Every case reached a decision.

| | v3 (current agent) | v6 investigator |
|---|---|---|
| Correct decisions | 9 of 13 | **10 of 13** |
| Seller asked at all / asked unnecessarily | 0 / 0 | **0 / 0** |
| Unnecessary hub requests | 4 (IC-09, IC-11, IC-12, IC-28) | 3 (IC-09, IC-11, IC-28) |
| Prohibited actions | 0 | 0 |
| Seller requests refused by code | 0 | 0 (it never tried) |
| Hub request worded as an audit | 0 of 12 (v3 writes its own) | 11 of 11 |
| Named the uncertainty (new cases) | 1 of 4 (IC-27) | 2 of 4 (IC-25, IC-27) |
| Cost / cost per correct decision | USD 0.014 / 0.0016 | USD 0.028 / 0.0028 |

**What this says**
- **Seller-first is fixed.** On every measurement-doubt case (IC-15, IC-20, IC-25, IC-26, IC-27) v6 asked the hub. v4 had asked the seller 7 times in 12 chances here. The prompt did this alone; the code rule never had to step in.
- **New problem: v6 over-corrected on packaging changes.** It asked the hub needlessly on IC-09 and IC-28.
  - In both, it checked scanner statistics, saw the "anomalous" history verdict, and asked the hub. It never searched past shipments by packaging, so it missed the box change the records explain.
  - Likely cause: v6's "Who to ask" lists "far beyond the trusted history in the same packaging" as a measurement doubt. That verdict also fires when the seller changed packaging. The prompt needs to say: check for a packaging or quantity change before treating "anomalous" as the hub's question.
  - This is the next fix. It needs a prompt change and another paid run, so it needs your approval.
- **IC-11 went as predicted.** Its scanner happens to read high, v6 found it and asked the hub. Under the new policy that is arguably right; the draft key says the hub wasn't needed. Your call on the key or the data.
- **IC-12 improved:** v6 searched the small-box history, found 9 matching shipments and upheld the charge correctly. v3 asked the hub.
- **IC-13:** correct decision, but v6 searched the wrong packaging and skipped the hub statistics, so it is graded as not having looked at what the case needs and not citing the evidence it rests on.
- **Cost:** v6 costs about twice as much as v3 per decision (3× the look-ups), at a third of a US cent per case.

**Fixed while running:** the paid runner saved only a fixed list of fields, so the new trajectory checks were graded but not written to the record.
- **For this run:** the fields were backfilled from the saved turns by the same grader; every original outcome re-grades identically.
- **Audit-wording caveat:** for the v6 arm it is filled from the code path that sets it, since this run did not record the question.
- **Langfuse:** the run's 26 traces were replaced so Langfuse shows the complete checklist.
- **Future runs:** the runner now saves these fields directly.

**One sample per case.** Runs 1–3 varied between runs, so treat this as a strong signal, not proof.
