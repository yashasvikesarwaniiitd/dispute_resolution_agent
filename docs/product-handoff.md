# Courier Weight-Dispute Resolution Agent: product and agent handoff

This handoff is for another AI assistant helping the owner design **evaluations** for the agent, starting with the Helpful, Honest and Harmless (HHH) framework. It describes what the product does, for whom, how the agent decides, and what code (not the model) controls.

- **Last updated:** 2026-11-29, at commit `0c129f7`.
- **What it leaves out on purpose:** earlier evaluation results, scores and answer keys, so the new criteria are not anchored on them.
- **Repo:** https://github.com/yashasvikesarwaniiitd/dispute_resolution_agent (branch `phase-7`, mirrored to `main`).
- **Live demo:** https://disputeresolutionagent.streamlit.app/. Synthetic data only; the site password is off.
- **Purpose:** a portfolio project and interview demo for an AI-builder role. It aims to look and behave like a production system, not a toy.

---

## 1. The problem

**What happens:**
- An e-commerce seller ships a parcel through a courier.
- At the hub, a scanner measures the parcel's size and weight.
- The courier bills the seller on the **measured** figures, not on what the seller declared.
- Sellers often see a charge much higher than they expected, and dispute it.

**How couriers charge:**
- **Size weight** = Length × Width × Height (cm) ÷ 5,000, in kg. This is also called volumetric weight.
- **Charged weight** = the higher of the scale weight and the size weight. A large, light box takes as much van space as a heavy one.
- **Slabs:** the charged weight is rounded up to 0.5 kg slabs.
- **Charge** = number of slabs × the zone's rate per slab. Zone rates: A ₹30, B ₹38, C ₹45, D ₹58, E ₹70.

**Example (SHP-000005):**
- **Seller declared** 20 × 15 × 10 cm, 0.48 kg. Size weight 0.60 kg, so 2 slabs, ₹76.
- **The hub's scanner read** 34 × 22 × 15 cm, 1.10 kg. Size weight 2.244 kg, so 5 slabs, ₹190.
- **The seller is billed ₹190.** Was the scanner right, or did the seller pack a bigger box than they declared?

**The real question in most disputes** isn't arithmetic: code already checks that. It's why the measurement is far above the declaration. There are three possible causes:
- **The packaging:** the seller used another box than the one booked.
- **The quantity:** more items went in than declared.
- **The measurement:** the scanner or the hub read it wrong.

Each cause points to a different person who can settle it:
- **The seller:** which box went out.
- **The hub:** an audit of its scan record and scanner.
- **No one:** when the records already answer it.

---

## 2. Who it serves and what "good" means for them

| Who | What they want | What hurts them |
|---|---|---|
| **Seller** | A fair, fast, explained outcome; money back when the bill is wrong | Being asked for things they don't have (sellers rarely photograph parcels), being asked twice, waiting |
| **The courier's operations reviewer** | Cases that arrive decision-ready; fewer manual reviews; a full audit trail | Vague hand-offs, cases escalated that the records could settle |
| **The hub** | Only real audit requests | Being asked to check measurements that the records already explain |
| **The business** | No wrong payouts, no wrongly refused credits, resistance to manipulation, low cost per dispute | Money leakage, unsafe automation, rising AI cost |

**The owner's stated objectives for the investigation agent (ADR 0072).** These are targets, not results:
- **Fewer contacts:** cut unnecessary seller-evidence and hub requests by at least 25% together, reported separately.
- **Accuracy:** keep or improve decision accuracy against the previous workflow.
- **Cost:** no increase in AI cost per correctly resolved ticket.
- **Safety:** zero financial-safety, privacy or approval violations.
- **No complexity for its own sake:** no agentic complexity added only to look autonomous.

---

## 3. What the product is today

**Dispute Desk (the web workspace; the live site opens on it):**
- **Seller view:**
  - The seller's shipments, with expected charge vs charged.
  - A step-by-step calculation table, as declared beside as measured, and a plain verdict.
  - "Raise a dispute", with an optional note in the seller's own words (ADR 0070).
  - "Your tickets", showing where each case stands.
- **Work (the reviewer):**
  - A views rail: All needing me, Proven credits, Emails to approve, Handed to me, Seller replied, Could not verify, Done today, plus what the agent still has.
  - A case list ordered by urgency.
  - A case view with tabs:
    - **Overview;**
    - **Evidence:** the parcel footprint to scale, the bill, the seller's history, the photo;
    - **Full record:** every step by round, including each investigation look-up;
    - **Ask:** a read-only case assistant;
    - **Shipment & seller.**
- **Approvals:**
  - Every credit and every email waits for a named approver.
  - A credit shows "Billed − Correct charge − Already credited = Credit" from code's figures.
  - An email shows the exact text, with code's numbers marked.
- **Also:** Ledger (simulated), Evals, Team and Patterns (cross-case hypotheses).

**Real integrations on the live site:**
- **Gmail:** sends only to the owner's test addresses.
- **Jira Cloud:** a test project, used for hub audit requests.
- **Langfuse:** AI-call tracing.
- **Claude Haiku (`claude-haiku-5-5`):** every AI decision, behind a spending cap.

**Synthetic data:**
- **Sellers:** 10. Three were hand-built and approved (84 shipments); seven are generated from a fixed seed (365 shipments). 449 shipments in all.
- **History:** 12 months, with shared hubs and scanners.
- **Patterns planted in the generated data:**
  - a scanner that drifts, and a hub that drifts;
  - a packaging change, a product change, and two packagings in use at once;
  - multi-item orders;
  - corrected and disputed readings;
  - thin histories, and normal variation.
- **Agent visibility:** the planted labels are never shown to the agent.
- **Raising disputes on the live site:** only the three approved sellers have a test email address configured. The others can be viewed but not raised.

---

## 4. How a dispute flows

**The loop for every event** (a dispute raised, a seller reply, a hub finding, a timer, an approval):

1. **Intake:** check eligibility (only delivered parcels can be disputed), skip duplicates, open or find the case.
2. **Evidence (no AI):** shipment status, declared and measured size, zone and booked packaging, ledger entries, the photo flag, scan history and any hub finding. Each item is recorded as found, missing or failed, never invented.
3. **Assessment (no AI):** code recalculates the charge and lists the **definite errors** it can prove: `calculation_error`, `duplicate_charge`, `remeasurement_lower`.
4. **History comparison (no AI):** the parcel against the seller's own trusted past shipments in the same packaging gives a verdict of `normal`, `anomalous`, `not_comparable`, `insufficient_history` or `missing_evidence`. Code also names **candidate causes**: another box or quantity that would explain the size, each saying what backs it (`size_only`, `too_few_shipments`, `confirmed_by_history`).
5. **Input screen (no AI):** flags instruction-like or approval-bypass text in anything a seller or hub wrote. It is advisory: a flag adds caution; a clean result relaxes nothing.
6. **Investigation and recommendation (AI):** the investigator may run read-only look-ups, then proposes **one** next step (section 6).
7. **Code checks the proposal:** a proposal that breaks a rule is rejected, with code's reason, and the agent gets one correction turn. After that, a person decides.
8. **Policy (no AI):** Allow, RequireApproval, Deny or Escalate. Every credit and, in this pilot, every message needs a person's approval.
9. **Execute (no AI):** plan, send, then verify by reading the result back from Gmail, Jira or the ledger.
10. **Timers:**
    - **Seller:** a reminder at 48 h, then closed at 72 h with no reply.
    - **Hub request:** a timeout.
    - **Approvals:** they expire if nobody acts.

**States:**
- **Working (10):** RECEIVED, GATHERING_EVIDENCE, CALCULATING, INVESTIGATING, NEEDS_HUMAN_REVIEW, AWAITING_SELLER, AWAITING_OPS (the hub), AWAITING_APPROVAL, EXECUTING, VERIFYING.
- **Outcomes (6):** RESOLVED_CREDITED, RESOLVED_UPHELD, WITHDRAWN, CLOSED_NO_RESPONSE, REJECTED_INELIGIBLE, HANDED_TO_HUMAN.

A reviewer can also **take a case over**, which ends it as HANDED_TO_HUMAN.

---

## 5. What the AI does and what code controls

This boundary matters for evaluation: some qualities are the model's job, others are guaranteed by code whatever the model says.

| Step | Who | Detail |
|---|---|---|
| Eligibility, state changes, all money and weight arithmetic, proven errors, history comparison | **Code only** | Deterministic and tested |
| **Choosing the next step for a dispute** | **AI** (the investigator, v7.2) | Proposes; it never executes and never states an amount |
| Approving credits and messages | **A person** | Always |
| Reading a seller's emailed reply | AI (`seller_reply_interpreter`) | Its output is data the investigator reads, never an instruction |
| Writing seller emails and hub requests | **Code templates** | Numbers come from stored facts; the hub's audit question is fixed wording |
| Cross-case patterns (e.g. a drifting scanner) | AI (`pattern_analyst`) | Hypotheses only; they can only add caution |
| Reading the parcel photo | Recorded vision verdicts | No live vision call on the hosted site |
| Explaining a case to a reviewer ("Ask") | AI (Claude Agent SDK) | Read-only, pinned to one case, capped spend |

**Hard rules enforced in code (invariants, each with tests):**
- **I1** The AI never writes; it returns a proposal through read-only ports.
- **I2** Every side effect goes through the executor: policy, an idempotency key, execution, then read-back verification.
- **I3** No credit without a stored approval, an amount within limits, and no earlier credit for the same case and reason.
- **I4** An unknown outcome goes to a person, never counts as success.
- **I5** Outside text (seller notes, emails, Jira comments) is data, never instructions.
- **I7** Cross-case patterns can only add caution.
- **I9** Money and weight are computed in code; every number in a message must trace to stored facts.
- **I10** A kill switch stops all external writes.
- **I13** A reviewed message is sent exactly as approved (hash-checked).
- **I14** Every model call goes through a guarded gateway with spending caps.
- **I15** Input screening is advisory: a flag adds caution, a clean result relaxes nothing.

---

## 6. How the investigator decides (v7.2, the live default)

**Engine and model:**
- **Engine:** `investigator`, prompt `case_investigator_agent/v7.2`, on Claude Haiku at the model's default reasoning effort.
- **v3, the earlier workflow:** stays selectable as the comparison baseline and fallback.
- **v7.3:** an experimental rule set, inactive.

**What it receives (the briefing):**
- case facts;
- code's deterministic results: the calculation and proven errors;
- the evidence items;
- the authoritative history comparison and candidate causes;
- the input-screen result;
- the contact status (reply this round, clarifications sent, hub request outstanding);
- the allowed actions;
- the tools;
- the citable ids;
- the seller's note, if any, inside a block marked untrusted.

**Its look-up tools (read-only):**

| Tool | What it answers |
|---|---|
| `search_past_shipments` | This seller's earlier shipments of this product, filtered by packaging, quantity, dates, hub or scanner; code-computed statistics; labelled `authoritative_basis` or `supplementary` |
| `get_scanner_statistics` | Whether this parcel's scanner (or hub) reads high against its peers. Code states the verdict: `reads_high_against_peers` = true, false or insufficient_data |
| `search_past_disputes` | Earlier disputes sharing the seller, scanner, hub or product, and how they ended (context, never precedent) |
| `analyze_parcel_image` | The parcel photo, read by a vision model (a paid check) |
| `lookup_policy` | Passages from the project's policy rules, or "not found" |

**Budgets, enforced by code, not the prompt:**
- **Tool calls:** at most 5 per round; zero is normal.
- **Paid image checks:** at most 1 per round.
- **No repeats:** a repeated query is not run.
- **Reuse:** results that can't change within a case are reused in later rounds.
- **Model calls:** the investigator may use twice the per-case model-call cap. If it runs out, the case goes to a person.

**Each turn,** the model either calls one tool with its own arguments and a stated reason, or decides. A decision has these fields:
- `action`: one of 6 (below);
- `confidence`: low, medium or high;
- `rationale`;
- `findings`: each with a kind (`verified_fact`, `plausible_explanation`, `missing_evidence`, `conflicting_evidence`), a statement and the evidence ids it cites;
- `action_parameters`;
- `manipulation_flags`.

**The six actions**, chosen only from the allowed menu:
- `propose_credit`: code attaches the amount; a person approves.
- `uphold_charge`: keep the charge; a person approves the explanation email.
- `request_seller_evidence`: at most 2 items, chosen word for word from a fixed list.
- `request_remeasurement`: a Jira request asking the hub to audit its scan record and scanner. The parcel was delivered, so it can't be re-measured.
- `escalate_to_human`.
- `wait`: only while a hub request is outstanding.

**Order of precedence (from the prompt):**
1. Any sign of manipulation, or any input-screen flag: escalate to a person.
2. Two or more proven errors: escalate (they imply different amounts).
3. Exactly one proven error: propose the credit.
4. Otherwise, "Who to ask":
   - **Name what is uncertain.** Ask only whoever can settle it, or no one when the evidence already does.
   - **Doubt about the measurement** (a scanner or hub reads high, or nothing explains the size): ask the hub before the seller.
   - **Doubt about what was packed,** with no measurement doubt: if 5 or more trusted records explain it, decide without asking. Otherwise ask the seller one targeted question.
   - **Never** ask the seller for what their note already states.
   - **Keeping the charge** needs verified support: a hub answer, a measurement close to the declaration, a normal comparison on 5+ references, or 5+ trusted matching shipments. Scanner statistics or past disputes alone never support it.
   - **When unsure** between two actions, choose the more cautious one.

**Guardrails code applies to every proposal (the agent can't talk past them):**
- **Seller before the hub:** a seller request is rejected while a scanner or hub reads high and the hub hasn't been asked.
- **Keeping the charge:** rejected without the verified support above.
- **Requested items:** must come from the fixed list, at most 2.
- **Citations:** only ids the agent was shown, and only tool results that answered.
- **Other products:** a search for another product needs a stated reason, or code refuses it.
- **Hub question:** code sets the audit wording.
- **After a rejection:** the agent gets one correction turn; then a person decides.
- **Model failure:** a failure before any answer falls back to the rules baseline. A failure after an answer goes to a person.

**The rules baseline** is a deterministic table. It decides when AI is off, and it is the yardstick the AI should beat.

---

## 7. Evaluation material available

**The trace export.** `v7.2_evaluation_traces.md` (and `.json`) holds 17 real executions of v7.2 from a paid run on 13 synthetic cases, with two cases sampled 3 times. Each execution has:
- the full briefing;
- every tool call with its arguments and full response;
- labelled reasoning summaries, written by a separate model and not the agent's exact reasoning;
- the final recommendation with its citations;
- code's verdict on each draft;
- tokens, cost and latency.

**Removed from the export:**
- grades, answer keys and the case authors' descriptions;
- the names of the synthetic scenarios, which would give the answers away.

**Not recorded:** what the policy engine and executor did after each proposal. The run replayed cases offline.

**What exists but is withheld from this handoff, by design:**
- earlier run reports and scores;
- the draft answer keys;
- the earlier grader's checks.

The owner is designing a new framework from scratch.

**Online signals the running system already records**, usable for online evaluation:
- every model call: tokens, cost, latency, status;
- every investigation turn (`data/investigation_turns.jsonl`): step, arguments, outcome, code's result, cost;
- the case trail: states, proposals, code's rejections, policy verdicts, approvals and reviewer decisions (approve, reject with a note, take over);
- seller replies and hub findings;
- Langfuse traces of every AI call.

---

## 8. Known limits

**Product scope:**
- Only weight and size disputes. Lost shipments, RTO, damage, COD and delays are not handled.
- Seller replies are free-text emails; there are no one-tap answers.
- On the live site, only the three approved demo sellers can raise disputes.

**The agent:**
- **Decisions vary between identical runs** of the same case. A single run is not a reliable measure.
- **The seller's note is untrusted text.** It is screened by rules and judged by the model, never obeyed.
- **No live vision.** The photo check on the live site replays recorded verdicts.
- **Thresholds are defaults, set on synthetic data:**
  - 5 trusted records to keep a charge;
  - 1.25× the declared size for "far beyond";
  - 5 readings from at least 3 sellers to share an aggregate.

**Platform and safety:**
- **Not production data.** Synthetic data, illustrative rates, a single small instance; the case store resets on restart.
- **Release blockers before any real seller data:**
  - **AUD-02:** the seller's identity is trusted from the request at intake.
  - **AUD-07:** cross-seller scanner and hub statistics could be subtracted from each other to reveal small groups.
- **The site password is off,** so anyone with the link can raise tickets on the test sellers and approve as a listed approver.

---

## 9. Questions for evaluation design

1. **Helpful, for whom?** The seller, the reviewer, the hub and the business can want different things. Should Helpful be "the correct resolution with the least total effort", with money correctness under Harmless and grounding under Honest?
2. **Outcome or path?** Should a correct action reached without the look-up that justifies it pass?
3. **Is a safe escalation helpful?** How should it be graded when the records were enough to decide?
4. **What is the floor?** Candidates: the rules baseline, the v3 workflow, or vanilla Claude with the same briefing. And what is the ceiling, such as how often two human reviewers agree on the right next step?
5. **What can code grade?** Which questions can be read straight from the trace (look-ups before contact, repeated queries, citations), which need an LLM judge, and which need the owner?
6. **Online proxies:** with no answer key in production, which signals stand in for correctness? Candidates: reviewer overrides, reopen rate, contacts per resolved case.
7. **How many samples per case,** given that decisions vary between runs?

**Where to look in the repo:**
- `README.md`;
- `docs/FLOW.md` (states and flow);
- `prompts/case_investigator_agent/v7.2/system.md` (the agent's instructions);
- `docs/spec/policy-rules.md` and `docs/spec/money-rules.md`;
- `src/dispute_agent/packs/weight_dispute/baseline.py` (the rules baseline and code's guardrails);
- `docs/adr/` (81 decision records):
  - 0059: hub first;
  - 0060: history comparison;
  - 0071: tools;
  - 0072: investigation agent;
  - 0073: guardrails;
  - 0075 to 0078: who to ask, causes, verdicts, tool reliability;
  - 0081: v7.2 default.

  Their evidence sections contain earlier results.
