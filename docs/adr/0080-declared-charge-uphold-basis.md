# 0080 — Keeping the charge when the seller's own declaration costs the same (E3)

Date: 2026-11-29
Status: **accepted conditionally** by the owner (E3). Implemented behind prompt v7.3 (inactive). It is not in the live workflow and not in frozen v7.2.

## Decision

- **A new uphold basis, `declared_charge_equal`** (`baseline.declared_charge_basis`). It holds only when all of these hold:
  - **complete billing verification:** eligible, charged and recalculated known, the charge on the declared size computed;
  - **no monetary discrepancy:** charged = recalculated = the charge on the declared size;
  - **no other billing error:** code proved none;
  - **no separate complaint possibly open:** no seller note, no seller reply this round, no hub request outstanding. Code can't read whether such words raise something else, so their presence disqualifies.
- **It does not establish that the scanner is correct.** The v7.3 prompt says so, and so must any message built on it.
- **Opt-in only** (`uphold_basis(..., declared_charge=True)`). The v3 workflow, the rules baseline and every earlier prompt are unchanged (tested).

## Option A (owner, 2026-11-29): no uphold while a scanner or hub concern is open

- **The free evaluation found a conflict.** As first written, the rule qualified IC-04, 06, 11, 12, 13 and 14. IC-06, 13 and 14 are genuine drift cases whose draft keys prohibit keeping the charge.
- **The owner chose option A.** `baseline.measurement_concern` blocks the basis while any of these holds:
  - a scanner or hub reads high;
  - the history comparison is anomalous;
  - the hub was asked and has not confirmed.
- **The investigator adds one requirement:** it passes the basis only after every scanner or hub check in the case returned code's verdict "does not read high" (`_scanner_cleared`; never "insufficient_data", never unchecked).
- **The v7.3 prompt says the same.** Tested in `tests/unit/packs/test_declared_charge_basis.py`.
- **Not evaluated with a model:** the owner closed this phase before a paid run. v7.3 stays inactive.
