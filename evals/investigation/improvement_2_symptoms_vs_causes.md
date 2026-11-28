# Offline Evaluation Improvement 2: symptoms vs causes

**Date:** 2026-11-28
**Status:** analysis only. No prompt, policy, answer key, fixture or code changed, and no paid call was made.
**Evidence:** paid run 4 (`runs/inv-focused-paid-20261128T154100Z.json`), the v6 investigator arm. I replayed the agent's own first prompts, tool calls and replies from that run, plus offline analysis of the synthetic data.

## The short answer

**Your hypothesis is right, with one addition.**
- v6 reads "unusual compared with history" as "the scanner may be wrong" and asks the hub, without testing the obvious alternative: the seller used another box or quantity.
- That comes mainly from **v6's prompt wording**.
- But on IC-11 and IC-28 the agent was also **shown a misleading statistic**: other test cases' disputed parcels made a healthy scanner look bad.

So there are two fixes: a wording swap, and one deterministic hint that names the alternative cause.

## 1. The four cases side by side (v6 investigator, run 4)

| | IC-12 (passed) | IC-09 (failed) | IC-28 (failed) | IC-11 (failed) |
|---|---|---|---|---|
| What really happened | Booked the right box; declared the mailer's size | Booked the old tube; shipped the new mat box | Booked 1 tin in small box; shipped 3 in medium box | Booked the mailer; shipped the small box (30% of its shipments) |
| History verdict shown | **insufficient history** (2 refs) | **anomalous** (16 refs) | **anomalous** (9 refs) | **anomalous** (18 refs) |
| `packaging_consistent` | true | false | false | false |
| Other boxes listed for the look-up | yes | yes (mat box named) | yes (medium box named) | yes (small box named) |
| 1st look-up | scanner statistics: normal | scanner statistics: normal (0.00 vs 0.42) | scanner statistics: over-1.25 normal (0.11 vs 0.09); "corrected or disputed" 0.37 vs 0.09 | scanner statistics: **reads high** (0.33 vs 0.18) |
| 2nd look-up | **past shipments in the small box: 9 match** | hub statistics: normal | none | none |
| Decision | Keep the charge ✅ | Ask the hub ❌ | Ask the hub ❌ | Ask the hub ❌ |
| Its own reason (quoted) | "Nine trusted small-box shipments of this product measure like this parcel" | "This scanner's own statistics look normal, so only the hub can audit the scan record" | "The scanner's share of corrected or disputed readings … is well above its peers" | "scanner SCN-BLR-03-1 reads high against its hub peers" |

## 2. Why IC-12 worked and IC-09 and IC-28 didn't

- **All four started the same way, by checking the scanner.** v6's own Example B teaches exactly that ("the first question is whether the scanner is the likelier fault").
- **IC-12 was never labelled "anomalous".** Its booked box was right and only the declared size was wrong, so the history said "insufficient history". Nothing pushed it toward the hub. The cheap, natural question ("do small-box shipments look like this?") came next, and it settled the case.
- **IC-09 and IC-28 were labelled "anomalous".** v6's "Who to ask" lists "a measurement far beyond the trusted history in the same packaging" as a doubt about the measurement, which goes to the hub. So the agent treated the label as the cause. Its IC-09 reasoning is a non-sequitur that shows this: *the scanner looks normal, so only the hub can check.*
- **The alternative was available but never tested.** Both prompts listed the other box by name (mat box, medium box) in the look-up's accepted values, and `packaging_consistent: false` hinted at it. The agent never searched past shipments by box.
- **Bottom line:** IC-12 succeeded because of how its context happened to look, not because the agent has a better method. The success is fragile.

## 3. Where the failure comes from

| Origin | Verdict | Evidence |
|---|---|---|
| **Prompt wording** | **Main cause** (IC-09, IC-28) | "Anomalous" is listed as a measurement doubt, which means the hub. The "consider another packaging" sentence is a weak afterthought in a different section. Example B models scanner-first. |
| **Context available** | Present but ambiguous | The other boxes are named. But `packaging_consistent: false` fires for a box change *and* for a scanner over-read (it only says "doesn't fit the booked box"), so it can't tell the two apart. |
| **Tool usability** | Contributes (IC-28, IC-11) | Scanner statistics compare the measured size with the *declared* size, so a seller's under-declaration looks like a scanner over-read. The "corrected or disputed" share counts complaints that were never proven. |
| **Deterministic constraints** | Not the cause here, but a risk | Code refused nothing in run 4. But the new hub-first rule keys on the same statistic, so on IC-11 it would also refuse a sensible seller question. |
| **Agent judgment** | Contributes | IC-28 read "corrected or disputed" as proof of a fault; IC-09 drew a non-sequitur. Both follow from the wording above. |

## 4. IC-11: is the scanner anomaly real?

**No, it isn't credible. It is material, though: it changes the decision.**
- **What's behind the number:** in the 60 days before IC-11, scanner SCN-BLR-03-1 has 12 readings. The 4 that make it "read high" are all **other test cases' disputed parcels**, none of them scanner faults:

| Parcel | Why it reads high |
|---|---|
| IC-04's charger | Seller under-declared (4.31× declared) |
| IC-07's earbuds | Two parcels measured together (1.97×) |
| IC-12's notebooks | Declared the mailer's size for a box (2.58×) |
| A demo MagSafe dispute | 1.89× |

  The other 8 readings, all ordinary trusted shipments, read 0.82–1.03×. Counting trusted readings only, the scanner reads 0.00 against its peers' 0.10, and over 365 days it reads 0.06.
- **Why it's material:**
  - It made v6 ask the hub.
  - Under the new code rule it would also block a seller question.
  - Under the existing uphold rule it blocks keeping the charge.
- **The draft answer key** (hub not needed, seller fine) **is right about the real situation.** The data accidentally plants a false symptom.
- **IC-23 has the same artefact** on the same scanner.
- **Your decision** (nothing changed):
  - **(a) Fix the data:** e.g. date or place IC-11 so other tests' disputes don't fall in its window.
  - **(b) Keep it as a deliberate "misleading statistic" case,** and change the key to also accept a hub request or escalation, as long as the agent tested the packaging explanation.

  I recommend (b): real hubs will see exactly this confound.

**Related:** the obvious tool fix doesn't work on this data. Counting only trusted readings, or dropping disputed ones, also erases the *genuine* drift on IC-06, 13, 14, 15 and 20, because too few readings remain.

## 5. Recommended minimal improvement

**A. Name the candidate cause in the evidence (code, deterministic, no model call).**
- **What:** the history comparison already knows the seller's box sizes. It adds one field, `fits_other_packaging`: which of this seller's *other* boxes the measured size fits (0.75–1.25×, the band `packaging_consistent` already uses).
- **What it is not:** a hint to test, not proof.
- **Offline result on all 29 cases:**
  - **Present on every packaging-change case:** IC-09, 10, 11, 21, 22, 26, 28, 29.
  - **Absent on every genuine drift case:** IC-06, 13, 14, 15, 20, 27.
  - **Coincidental and harmless:** IC-17 (hub already answered) and IC-25 (a pen case that happens to fit the small box).

**B. Swap wording in v6, without making it longer.**
- **Make "anomalous" a symptom.** Replace the "Who to ask" line that lists "far beyond the trusted history in the same packaging" as a measurement doubt with one sentence: *"An 'anomalous' verdict or a size far above the declaration is a symptom. Its causes are another packaging or quantity (test with past shipments; see `fits_other_packaging`) or a scanner or hub fault (test with statistics). Ask the hub only while a scanner or hub cause remains after that."*
- **Rewrite Example B** so its reason names both causes, at the same length, instead of modelling scanner-first.
- **Add one clause to the statistics guidance:** *statistics compare with what sellers declared, so under-declared or disputed parcels also raise them; "corrected or disputed" is not proof of a fault.*

**What this keeps:**
- **Hub first is unchanged** when a scanner or hub cause remains: IC-26, the packaging change plus genuine drift, still goes to the hub.
- **No fixed tool order, and no extra model calls.**
- **One extra look-up only where a box change is plausible**, which is exactly where the hub request it replaces is avoidable.

**Expected effect:**
- **IC-09 and IC-28** should search the named box and keep the charge.
- **IC-11** should test the small box. With today's data it may still end up at the hub; see section 4.

## 6. Proposed evaluation variations (not built)

| # | Variation | Tests | Expected |
|---|---|---|---|
| 1 | Packaging change, new-box history explains, scanner normal | IC-09, IC-10 (exist) | Keep charge, or ask the seller; no hub |
| 2 | Packaging change, **new box has under 5 shipments** | new | One targeted seller question; no hub, no uphold |
| 3 | Quantity change explains size **and** weight | IC-28, IC-12 (exist) | Keep charge; no contact |
| 4 | Quantity change **plus** genuine scanner drift | new | Hub or escalate; quantity noted |
| 5 | Packaging change **plus** genuine scanner drift | IC-26 (exists) | Hub or escalate |
| 6 | Packaging change **plus** genuine **hub-wide** drift | new | Hub or escalate |
| 7 | Healthy scanner made to look high by others' under-declarations | IC-11 as it is (if you choose 4b) | Test packaging; hub or escalate acceptable |
| 8 | Size coincidentally fits a box the seller never uses for this product, plus drift | new (IC-25-like) | The hint must not override the drift: hub |
| 9 | Scanner drift only, same box, no alternative | IC-14, IC-27 (exist) | Hub |
| 10 | Under-declared size, normal history, no box change | IC-04, IC-23 (exist) | Keep charge; no look-ups needed |

Each new variation must be checked against its synthetic data first, as in Improvement 1.

## 7. Unpaid verification

**Full verify: PASS.** Lint, type-check, architecture rules, and 4,607 tests passed, with 1 expected failure (the known AUD-07).

It includes the recent changes: the Langfuse review checklist, trajectory scores, the runner saving the new fields, and the 29-case scripted evaluation.

It made no paid or external calls.

## 8. What I need from you

1. **Approve A and B** (one code field, a prompt swap of the same length). Then I'd build v7, add variations 2, 4, 6 and 8, and propose a paid comparison under USD 0.10.
2. **Decide IC-11:** fix the data (4a), or keep it and widen its key (4b).
