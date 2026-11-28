# 0078 — v7.2: code owns the parcel's own product; semantic argument checks

Date: 2026-11-28
Status: **accepted** by the owner (Improvement 4, stage 1). Prompt v7.2 was inactive until the owner made it the synthetic demo's default engine on 2026-11-29 (ADR 0081). Builds on ADR 0077.

## Decision

- **The past-shipments search uses the disputed parcel's own product by default.** Code already knows it. For v7.2:
  - **The accepted-ids line says so:** "sku_id: omit it - this parcel's product, X, is searched by default".
  - **Naming the parcel's own product is dropped.**
  - **Another product needs a reason:** a search for one needs `other_product_reason`, or code refuses it before the tool runs. The step is spent and the note says why. `ALLOW_OTHER_PRODUCT_SEARCH` can forbid other-product searches outright.
- **The tool flags conflicts loudly** in its own field: `conflicts_with_this_parcel` (another product; an empty result that says nothing about the parcel's product).
- **The prompt changes in two sentences only:**
  - "Code already knows this parcel's product: leave it out unless you mean another."
  - Principle 4: correct a query whose result names a conflict or contradicts the briefing.
- **Earlier prompts are unchanged in what they see.** v6, v7 and v7.1 don't see the new argument or field (version-gated, as in ADR 0077).
- **Grader 3:** semantic tool-argument checks read from the trace alone, so the same checks can run on production traces:
  - `other_product_search` and `other_product_refused`;
  - `empty_search_not_refined`;
  - `hub_not_checked`.

  They are recorded as `argument_issues`, shown in the Langfuse checklist, scored, and tagged.
- **Repeated samples:** `--cases "IC-12*3"` runs three samples, each with its own record row (`sample`) and its own Langfuse trace.

## Why

Run 6: on IC-28, v7.1 read "sku_id: LL-HONEY, LL-TEA-TIN = this parcel" as naming LL-HONEY. It searched the wrong product, found nothing, and never refined, although its own finding noted the contradiction.

## Not done

- **IC-12:** v7.1's early hand-off came from a policy gap, not a prompt gap. A charge that is the same on the seller's own declared size is not an accepted basis for keeping the charge. Changing that is a business-policy decision for the owner.
- **Reasoning:** settings were left unchanged.
