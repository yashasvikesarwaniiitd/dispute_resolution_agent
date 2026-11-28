# Improvement 3: v7.1 fixes, token efficiency audit, evaluation reusability

**Date:** 2026-11-28
**Decision record:** [ADR 0077](../../docs/adr/0077-v7-1-and-token-audit.md)
**Status:** Part A built and verified free. Parts B and C are read-only analysis of run 5 (`runs/inv-focused-paid-20261128T171219Z.json`). No paid call, nothing committed.

---

## Part A: v7.1 (v7 and v6 kept as comparison baselines)

| Run 5 problem | Fix (v7.1 only) | Guard |
|---|---|---|
| **IC-28:** the prompt said "judge on the unexplained share"; code needs both gaps; the model called a normal scanner "high" | The scanner tool now states **code's own verdict**, `reads_high_against_peers` (true / false / insufficient_data), computed by the exact function the guardrails use. The prompt says "never work it out from the shares". | A test per case and level checks the stated verdict equals the guardrail's. IC-28 reads `false`, IC-27 `true`. |
| **IC-30:** v7 read "fits the box, 0 shipments" as "no match" and asked the hub | Each hint now says what backs it: `size_only`, `too_few_shipments` (1–4) or `confirmed_by_history` (5+). A candidate that fits but isn't confirmed, with no scanner or hub reading high, goes to **one targeted seller question** (your IC-30 decision). | Label tests on IC-30 (size only), IC-21 (too few), IC-09 (confirmed) |

- **Baselines stay as evaluated.** v6 and v7 see neither the verdict nor the labels; a test checks both.
- **Hub first is unchanged.**
- **Size:** v7.1 is 331 characters longer than v7 (about 80 tokens, almost all served from cache).
- **Infrastructure:** version names may now carry a minor number ("v7.1"). The path-safety rule still refuses `..`, `/` and other unsafe names (tested). The comparison arms are generic: `investigator_v6` and `investigator_v7` pin earlier prompts.
- **Rules:** "never work it out from the shares" is added to the approved rules, checked for v7.1 onward.

**Unpaid verification: PASS.** Lint, type-check, architecture rules, and 4,700 tests passed, with 1 expected failure (the known AUD-07). That includes 40 new v7.1 tests and every earlier regression guard. The docs and ADR checks were rerun after the README count changed: passed.

---

## Part B: token and cost audit (run 5, read-only)

**Method.**
- **Billed tokens** come from the run's own records.
- **Prices**, derived from the billed costs: input USD 0.10 per million tokens, output USD 0.50 per million, cache write 1.25×, cache read 0.1×.
- **Input sections:** within each call, input tokens are split across prompt sections in proportion to their characters.
- **Output:** output tokens are compared with the visible reply's size.

These are estimates, good to a few percent.

### B1. Where the money goes (v7: USD 0.0407 for 13 cases, USD 0.0031 per case)

| Bucket | USD | Share of v7 cost |
|---|---|---|
| **Output: model-side reasoning, not in the visible reply** | 0.0206 | **51%** |
| Output: findings | 0.0023 | 5.5% |
| Output: tool-call JSON (step, arguments, reason) | 0.0012 | 3% |
| Output: rationale | 0.0009 | 2% |
| Output: decision, plus fields code could fill or that restate code's results | 0.0013 | 3% |
| Input: cache writes (each case's briefing; the system prompt once per run) | 0.0062 | 15% |
| Input: cache reads (system prompt, policies, examples, briefing on later turns) | 0.0037 | 9% |
| Input: uncached (tool answers, loop state, latest turn) | 0.0047 | 11.5% |

**Output is 64% of the cost** in v6 and v7, and 62% in v3, because output is priced at 5× input. About **79% of v7's output tokens never appear in the reply**: the model reasons before answering. Our gateway sets no reasoning control.
- **A tool-choice turn** bills about 880 output tokens for an 80–90 token reply.
- **A decision turn** bills about 2,100 tokens for about 550 visible.

### B2. Input tokens by section (share of all input tokens, cached or not)

| Section | v3 | v6 | v7 |
|---|---|---|---|
| Business policy and decision guidance | see note | 29.8% | 29.4% |
| System: role, trust, inputs, rules of form | | 19.7% | 19.2% |
| Initial case briefing | | 16.7% | 16.4% |
| Output schema (structured output) | 14.6% | 12.7% | 12.4% |
| Examples | | 7.5% | 7.8% |
| Tool definitions | none | 7.4% | 7.2% |
| Tool answers and investigation history | 0.3% | 5.0% | 6.6% |
| Loop state and other | 0.6% | 0.9% | 0.9% |

**Note:** v3's prompt is organised differently (its procedure merges policy and steps), so its split isn't comparable line by line. Its schema share is shown.

**Caching already works as designed.**
- **System prompt:** 12 of 13 first turns read it from cache across cases.
- **Briefing:** later turns read it from cache.

Without caching, v7 would have cost USD 0.073 instead of 0.041, a 44% saving. v6 saved 43%. **Remaining input cost is small:**
- **Each case's briefing written to cache:** about 3,100 tokens.
- **Tool answers re-sent uncached on later turns:** about 12,300 tokens in all for v7.

### B3. Turns, tools, retries, complexity

- **An extra investigation turn costs about USD 0.0010** (v6 and v7), about 90% of it output, mostly reasoning.
- **v7 used 26 look-ups vs v6's 18,** for 2 more correct decisions.

**Per tool:**

| Tool | Answer size | Calls in v7 | Re-sent on later turns |
|---|---|---|---|
| Past-shipments search | ~960 tokens | 10 | 10.3k tokens |
| Scanner statistics | ~390 tokens | 16 | 1.9k tokens |

**Retries and wasted look-ups:**
- **IC-12 (v7):** an uphold was rejected for missing support; one extra turn, about USD 0.0016.
- **IC-33 (v6):** the decision claimed patterns were considered when none were shown. The `pattern_influence` field is one code could fill itself.
- **"Off-target" look-ups (3 each in v6 and v7):** mostly scanner checks on packaging cases. These are reasonable diligence and are flagged only because older cases list just past shipments as needed (a grading artefact; see decision D4).

**By case type** (v7, per case):

| Case type | v7 cost per case |
|---|---|
| Refined search | USD 0.0042 |
| Conflicting evidence | USD 0.0028 |
| Multi-tool | USD 0.0026 |
| Can't be resolved from records | USD 0.0026 |

v3 costs about USD 0.0010 per case throughout.

### B4. What is essential, redundant, verbose or computable

| Item | Verdict |
|---|---|
| Policy, decision guidance, examples, system prompt | **Essential** (they carry run 5's gains). Already cached, so cheap. |
| Case briefing | **Essential.** Some verbosity: labels, every citable id listed. |
| Output schema descriptions | **Partly verbose** (12–15% of input tokens) |
| Tool arguments as `[{"key":…,"value":…}]` lists | **Verbose encoding** forced by the structured-output schema |
| Past-shipments search answers (up to 10 records) | **Verbose** for most questions: the summary statistics carry the decision |
| Findings that restate code's results ("no billing error is proven") | **Computable**: code already knows |
| `pattern_influence` when no patterns are shown; empty manipulation flags | **Computable**, and caused a retry |
| Model-side reasoning | **Largest cost.** Value unknown until tested: it may drive quality. |

### B5. Possible savings, ranked (on v7's cost; nothing implemented)

| # | Optimisation | Estimated saving | Risk to quality / safety / observability |
|---|---|---|---|
| 1 | **Limit model-side reasoning on tool-choice turns only** (keep full reasoning when deciding), if the API offers such a control (to confirm in the docs) | **15–25%** (tool turns are about 26% of cost, ~90% of it reasoning) | **Quality: medium**; tool choice might get worse. Needs a paid A/B. Safety unchanged: code checks every decision. Observability unchanged. |
| 2 | **Let code fill** `pattern_influence` and empty flags, and stop restating code's own results as findings | ~2–3%, plus fewer retries (IC-33-type) | Low; keep evidence references for grounding |
| 3 | **Cache the growing tool-answer history** (a second cache point after the notes) | ~2–3% | None to quality. Small extra cache-write cost on short cases. |
| 4 | **Shorter search answers** (5 records by default; statistics first) | ~1.5–2% | Low-medium: less detail to cite; the agent can ask for more |
| 5 | **Trim schema descriptions; plain-object tool arguments** | ~1–2% (mostly cached) | Low; needs a schema change and re-validation |
| 6 | **Fewer unneeded look-ups** (guidance, not hard rules) | up to ~5–7% | Medium: can cut completeness. Track `alternative_tested` and `consulted`. |
| 7 | Trim examples or policy text | under 1% (cached) | **Not recommended**: high quality risk for almost no saving |

**Realistic total:**
- **Low-risk items 2–5:** about 7–10%.
- **Adding item 1, if the A/B shows no quality loss:** about 25–35%.

At v7's USD 0.0031 per case, that's about USD 0.0020–0.0023 per case, still about 2× v3's cost per case.

---

## Part C: which evaluations can run online?

**Key:** O = offline only (needs answer keys) · **R** = reusable online on production traces · S = subjective (person or calibrated LLM judge) · Outc. = needs later resolution evidence

| Evaluation or measure | Class | Why |
|---|---|---|
| Investigation eval: decision grade, unnecessary hub/seller contact, looked at what the case needs, off-target look-ups, premature contact, named the uncertainty | O | Needs per-case answers or expectations |
| Tested the alternative cause | **R** (partly) | Online: "a hint was shown, did the agent search it?" is computable from the trace |
| Within budget, failed / repeated look-ups, stopped well, rejected decisions, format failures, seller-first refused, audit wording, cost, tokens, latency, model and tool calls | **R** | Computable from the trace alone |
| Cites the evidence it rests on | **R** (partly) | "Cites only valid, answered evidence" works online. "Cites the evidence the case rests on" needs a key. |
| Recorded the seller's other concerns (keyword) | O, with S online | Online needs a judge to read the seller's note |
| Decision Quality golden set (18 points) | O | Owner's answer key |
| Decision judge (unsupported claims, suspicion stated as fact) | S | LLM judge with a calibration set: online-capable, but paid per case |
| Scenario suite (67 end-to-end scenarios) | O | Expected outcomes per scenario |
| Injection corpus | O, plus R | Corpus is offline. Online: count of manipulation flags and escalations. |
| Reply-reader and pattern-analyst evals | O | Labelled answers |
| Photo check eval | O | Labelled photos |
| Was the hub request right? Was the uphold right? | Outc. | Needs the hub's answer, seller appeals, reversals |
| Contact reduction actually achieved | Outc. + R | Needs final case resolution and contact counts |

**Trace fields needed for online evaluation.** Production tracing sends no content (ADR 0057), so these should be structured and content-free:
1. **Per decision:** the allowed actions; the action; the code-check result as a reason code; the prompt version and hash.
2. **Per look-up:** tool name; argument keys and ids (packaging or scanner ids, not free text); answered or not; its reference; whether the decision cited it.
3. **Code's own verdicts:** `reads_high_against_peers`; the hint labels shown; the history verdict.
4. **Evidence references cited,** by id only.
5. **Outcome links, added later:** the hub's answer kind (`remeasured` / `no_fault_found` / `inspected`), seller reply intent, final case state, a person overriding the agent, and any credit reversed. These enable the outcome evaluations.
6. **Already present:** tokens (including cache reads and writes), cost, latency, model, retries.

---

## Decisions needed from you

| # | Decision | Recommendation |
|---|---|---|
| D1 | Run a small paid check of v7.1 against v7 (IC-28, IC-30, plus regression cases), under USD 0.05 | **Yes**: it confirms Part A |
| D2 | Investigate and A/B **limiting model-side reasoning on tool-choice turns** (saving 1) | **Yes**: the biggest lever. Needs a docs check and a paid A/B under USD 0.10. |
| D3 | Build the low-risk savings 2–5 (about 7–10%) | Yes, after D1 |
| D4 | Add `relevant: [scanner_statistics]` to packaging cases IC-09..12, so checking the scanner isn't counted "off target" (draft-key metadata, not answers) | Yes |
| D5 | Add the content-free trace fields in Part C for production, enabling online evaluation | Yes, as a separate piece of work |
