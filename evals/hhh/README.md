# HHH evaluation data (ADR 0082)

| File | What it is | Who may read it |
|---|---|---|
| `hhh_golden_v1.3.json` | **Current.** Golden v1.2 plus PM decision D10 (IC-12#1 and IC-12#3 HF-04: Yes to No) and each execution's `comparison_coverage` (code's evidence for HF-02, never shown to a judge). Built from v1.2 by `scripts/hhh_golden_v1_3.py`; a test checks it rebuilds identically. | As v1.2. |
| `rubric_v1.2.md` | **Current rubric.** v1.1 plus the review of the v2 tuning check (section 10). Judge v3 contains it word for word. | Anyone, the judge included. |
| `heldout_v1/` | Proposal for a fresh held-out validation set (nothing generated yet). | The PM. |
| `hhh_golden_v1.2.json` | Golden dataset v1.2 (kept): 17 executions of investigator v7.2 (run 8), 306 labels, PM decisions, QC amendments, spot checks. PM-approved, AI-assisted; 25 labels individually reviewed. | Calibration, offline runs and the Evals screen, through `modules/evals/hhh/golden.py`. Never a judge. |
| `hhh_golden_v1.2_workbook.xlsx`, `hhh_golden_v1.2_summary.md` | The same dataset as the PM reviewed it, and its evaluation summary. | People. |
| `rubric_v1.1.md` | Rubric v1.1, verbatim (kept; judges v1 and v2 contain it). Its hash matches the one recorded in the dataset. The judge prompt `prompts/hhh_judge/v1/system.md` contains it word for word. | Anyone, the judge included. |
| `splits_v1.yaml` | Calibration and held-out validation sides, by dispute. | Calibration. |
| `blind_validation/` | The 30-label packet for an independent reviewer, and its answer key (kept apart). Put the scored result in `result.json` when the review is done. | The reviewer opens only the packet. |
| `runs/` | Every HHH run: code-only runs, calibration runs. | The Evals screen. |

**Versioning.** These files are read, never edited. A new label, rubric or split is a new version and a new file; a test pins the golden file's hash. Results from different rubric versions are not comparable.

**Commands.** `uv run python scripts/hhh_eval.py golden` (free), `... record <run.json> --arm <arm>` (free), `... estimate [--prompt-version v1]` (free), `... calibrate --side calibration --cap <usd> --yes-paid [--prompt-version v1]` (paid, owner's approval only; the cap is hard, retries included). `uv run python scripts/hhh_calibration_report.py runs/<run>.json` writes the PM's report (free).

**Judge versions.** v1 ran the 2026-11-29 baseline and is kept unchanged for comparison; v2 follows the PM review of it (ADR 0082, amendment 1).
