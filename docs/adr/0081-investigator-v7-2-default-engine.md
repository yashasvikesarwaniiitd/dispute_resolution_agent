# 0081 — The investigator v7.2 is the synthetic demo's default engine

Date: 2026-11-29
Status: **accepted** (owner). Builds on ADR 0072, 0078 and 0079.

## Decision

- **Default engine:** `REASONING_ENGINE` now defaults to `investigator`, which runs prompt `case_investigator_agent/v7.2`. Its status is now `active`; the prompt text is unchanged.
- **Reasoning effort:** the model default. The gateway sends no effort setting, as in run 8's default arm (ADR 0079).
- **v3 stays:** `REASONING_ENGINE=agent` runs the v3 workflow, as the comparison baseline and fallback. Its prompt stays active.
- **When the model fails:** the rules baseline still takes over, as before. There is no automatic second paid call on v3.
- **v7.3 stays inactive,** and so do v6, v7 and v7.1.
- **Unchanged:** prompts, tools, business policies, guardrails and evaluations.

## Scope and spending

- **Synthetic data only.** The app is a demonstration, not a production deployment.
- **No new automatic model calls.** A model call still needs something a person did first: raising a dispute, a seller's emailed reply, a hub finding in Jira, or a question in the desk. A fresh host starts with an empty case store, so nothing runs at start-up.
- **The cross-case analyst** is a scheduled job. It runs only after enough raised cases form a pattern, which is unchanged by this decision.
- **Cost per case is higher than v3.** The investigator may use twice the per-case call cap (`gateway_policy`). Every call still goes through the guarded gateway and the Haiku route's spending cap.

## Evidence and limits

- **Run 8 (frozen v7.2, default effort):** 16 of 17 matched runs decided correctly, with 0 prohibited actions.
- **Run 7:** 9 of 10 correct.
- **Limits:**
  - The answer keys are drafts.
  - IC-28 asks the seller needlessly about 1 time in 3.
  - AUD-02 and AUD-07 remain open release blockers for any real deployment.
