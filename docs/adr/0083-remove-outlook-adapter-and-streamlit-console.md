# 0083 — Remove the Outlook adapter and the Streamlit operations console

Date: 2026-11-30
Status: **accepted** (owner's instruction, from the lean audit `docs/audits/2026-11-29-lean-audit.md`, items 1, 2 and 4). Supersedes the Outlook part of ADR 0023 and the console of ADR 0044.

## Decision

**The Outlook (Microsoft Graph) email adapter is removed.** Gmail (ADR 0038) replaced it; the app had stopped building it and no configuration used it.

- Gone: `modules/email/outlook_graph/` (channel, auth, login, poller) and its tests, the `email-login` make target, the `graph_*` settings and `.env.example` entries, the Graph-only email settings in `config/modules*.yaml`, and the Outlook sections of `docs/SETUP_CHANNELS.md`.
- **Kernel change:** `outlook_graph` is no longer an adapter of the `email` module in `kernel/registry/module_spec.py` (and in `docs/spec/config.md`, which a test holds equal to it). A configuration that still names it is refused at start-up, as any unknown adapter is.
- Kept: the one live helper it held, `normalise`, now lives in `modules/email/write_port.py` (its only user); `msal-extensions`, which Gmail's encrypted token cache uses (`msal` is no longer a direct dependency but stays installed through it). The fake mailbox's `"outlook"` source label is a stored data value, not adapter code, and is unchanged. Historical specs and build notes keep their Outlook text as history.

**The four-screen Streamlit operations console is removed.** The Dispute Desk (ADR 0068) replaced it and is what the hosted site opens.

- Gone: `console_app.py`, `ui/app.py`, `ui/picker.py`, `ui/screens/` (including the unused "Add a shipment" dialog, audit item 2), the standalone approvals app `modules/approvals/streamlit_ui/app.py`, the `run-console` and `run-approvals` make targets, their tests, and the console-only render helpers left in shared modules (`notes_html`, `panel_html`, `task_html`, `rule_words`, five `review_view` helpers and their constants).
- Kept: every `ui` module the desk uses (`data`, `desk`, `review`, `review_view`, `trail`, `case_sheet`, `outside_notes`, `photos`, `gate`, `theme` and the rest), and `modules/approvals/streamlit_ui/console.py`, which holds the review rules the desk decides through.
- The test that the reviewer sees an outside note with its source and the screen's warning now reads the desk's case view (`ui/web/views.case_detail`) instead of the console's Review screen.

**Thirteen helpers nothing called are removed** (audit item 3). Each had no reference beyond its own definition in code, tests, config or docs.

- **Kernel change:** `ids.id_prefix`, `ids.is_valid_idempotency_key`, `ids.is_valid_payload_hash` (and the two patterns only they used), `signals.screen_flag_signal`, `Reaction.is_terminalish`, `PolicyEngine.rule_ids`. No rule, transition or verdict changes: none of them was on any path.
- Outside the kernel: `message_store.in_round`, `mapping.json_text`, the cross-case repository's `case_row`, `Redactor.redact_text`, the ledger's `receipt_from`, the fake mailbox's `send_attempts`, the eval harness's `baseline_as_catalogued`.
- If a check of idempotency keys or payload hashes is wanted later, it is written where it is called, with a test, rather than kept unused.

## Consequences

About 6,100 lines fewer, no change to what the hosted site does. The Streamlit Online switch of ADR 0082 amendment 5 went with the console; the paid-evaluation gate itself (`api/paid_evals`) is unchanged.
