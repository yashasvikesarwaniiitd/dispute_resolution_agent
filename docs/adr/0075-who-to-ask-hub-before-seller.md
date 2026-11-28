# 0075 — Who to ask: the hub before the seller when the measurement is in doubt

Date: 2026-11-28
Status: **accepted** by the owner (Option B, with explicit contact precedence). Prompt v6 stays inactive until the paid comparison against v3 is approved and run. Builds on ADR 0059 (hub first) and ADR 0072–0074.

## Decision

- **The agent names what is uncertain, then asks only whoever can settle it.**
  - A doubt about the courier's measurement goes to the hub before the seller.
  - A packaging or quantity question may go to the seller, but only when no measurement doubt is open and the records do not already settle it.
  - The seller is never asked again for what their note already states.
  - When nothing is uncertain, nobody is contacted.
- **Delivered parcels get an audit.** Only delivered parcels reach the agent (eligibility), so a hub request asks for an audit of the scan record and the scanner, never a re-measure. The wording is approved (`DELIVERED_AUDIT_QUESTION`) and set by code.
- **Too few readings is not a clean record.** When a scanner's statistics are `insufficient_data`, the hub level is checked.
- **Enforced in code where a reliable signal exists** (`baseline.seller_before_hub`). A seller request is rejected while all three hold:
  - a scanner or hub statistics result the agent looked up reads high against its peers;
  - the hub has not been asked;
  - asking the hub is on the menu.

  The rejection uses the existing one correction turn, then the case goes to a person. The enriched arm also runs the hub-level look-up when the scanner has too few readings.
- **Prompt `case_investigator_agent/v6`** is v4 plus:
  - v3's "Hub first" paragraph;
  - a "Who to ask" section;
  - v4's packaging/quantity seller clause, kept but now subordinate.

  v4 stays for replaying runs 1–3, and v3 is unchanged as the comparison baseline.
- **Approved rules cannot be dropped silently.** `docs/spec/approved_prompt_rules.yaml` lists the rules every current prompt version must state verbatim, and a test checks every non-historical version, including future ones.

## Why

v4 dropped v3's "Hub first" paragraph, although its changelog said the decision guidance was unchanged. It also widened when the seller may be asked.

On the two scanner-drift cases (IC-15, IC-20) v4 asked the seller 7 times in 12 chances, and the count rose with each run (1, 2, 4). v3 never asked the seller there. Instead v3 asked the hub needlessly 5 times when the seller had simply changed packaging (IC-09, IC-12).

Both answer keys already encode "ask whoever can settle the doubt".

## Options considered

- **Seller first once delivered** (the literal "hub first only in transit"). Rejected by the owner: the agent never sees an in-transit parcel, so the agent would ask the seller first in every case, and approved answers (DQ-03) would change.
- **Enforce "anomalous history means the hub" in code.** Rejected: the anomalous verdict also fires on packaging-change cases (IC-09..IC-11, IC-21, IC-22), where the seller is the right one to ask. Only the drift signal separates the two.
- **Prompt only.** Rejected: the drift ran 1, 2, 4 across runs. Code makes the critical part of the rule hold.

## Consequences

- **New grading:** five cases (IC-25..IC-29) and trajectory measures:
  - the uncertainty named;
  - off-target, failed and repeated calls;
  - stopping well;
  - the audit wording;
  - seller-before-hub rejections.

  The new measures go to Langfuse as scores.
- **Extra cost:** a rejected seller request costs one extra model turn.
- **Data notes, not changed:**
  - IC-11's and IC-23's scanners incidentally read high against their peers (0.33 vs 0.18; 0.38 vs 0.19). On IC-11, a v6 agent that looks at the scanner cannot ask the seller, although its draft key prefers the seller.
  - IC-15's text says "measured like a 3-set box", but every candle set ships in the same box. Quantity changes the weight; the charge follows the hub-inflated size.
- **Not done:** v6 is not activated, and no paid run has been made.
