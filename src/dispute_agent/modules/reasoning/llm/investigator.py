"""The investigation agent: the model chooses investigation tools, then decides (ADR 0072).

Code still gathers the core evidence and computes every amount (the briefing). This engine adds
the autonomous layer on top: each turn the model either calls one of the Toolbox's
investigation tools with arguments it builds, or decides. Code runs the tool and shows the
result on the next turn, until the model decides or a budget ends the investigation.

**Budgets, in code (not in the prompt).**
- At most MAX_TOOL_CALLS tool calls per decision round. Zero is fine and expected.
- At most MAX_PAID_CALLS calls to a paid tool (the parcel image check) per round.
- The same tool with the same arguments is never run twice in a round: the model is pointed at
  the earlier result instead. A result from an earlier round of the same case is reused, not
  fetched again, when the tool's answer cannot have changed (history before the parcel, the
  policy text, the same photo).
- A decision that fails code's checks gets one more turn; then the case goes to a person.

**Cheap turns.** An investigation turn returns only the tool, its arguments and a short reason.
The complete structured proposal is written once, when the model decides.

**Safety.** Tools are read-only and see only this case (ADR 0071). The decision passes exactly
the checks the single-call engine applies, and policy, approvals and execution are unchanged:
nothing an investigation finds can make an action more allowed (I1). Every turn is a normal call
through the guarded ModelGateway: caps, call log, failover and screening apply (I14).

**Enriched mode** (`ENRICHED`) is the comparison arm: the default free look-ups are run by code
before the single call, so the model sees the same evidence without choosing it.
"""

from __future__ import annotations

import dataclasses
import json
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from dispute_agent.kernel.domain.errors import (
    InvalidModelOutput,
    ModuleUnavailable,
    TransientPortError,
)
from dispute_agent.kernel.domain.hashing import payload_hash
from dispute_agent.kernel.domain.reasoning import PROMPT_CACHE_BREAK, ModelRequest
from dispute_agent.kernel.domain.tools import ToolContext, ToolOutput
from dispute_agent.modules.reasoning.llm.briefing_view import build_view
from dispute_agent.modules.reasoning.llm.reasoner import allowed_items, check, to_proposal
from dispute_agent.modules.reasoning.templates import neutralise
from dispute_agent.packs.weight_dispute.baseline import (
    DELIVERED_AUDIT_QUESTION,
    comparable_support,
    seller_before_hub,
    tool_contradictions,
)
from dispute_agent.packs.weight_dispute.eligibility import DELIVERED, STATUS_KEY

#: Code's own drift verdict in a scanner-statistics result (tools.ScannerStatisticsTool).
VERDICT_KEY = "reads_high_against_peers"

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from dispute_agent.kernel.domain.reasoning import (
        CaseBriefing,
        ModelResponse,
        Proposal,
        RenderedPrompt,
    )
    from dispute_agent.kernel.orchestrator.toolbox import Toolbox
    from dispute_agent.kernel.ports import Clock, IdGenerator, ModelGateway, PromptRegistry
    from dispute_agent.modules.reasoning.llm.briefing_view import BriefingView

ADAPTER = "investigator"
PROMPT = "case_investigator_agent"
VERSION = "v7.2"  # the evaluated benchmark (ADR 0079); v7.3 is experimental: "investigator_v7.3"
#: The first prompt that explains the comparison's hints (fits_other_packaging, ...).
HINTS_FROM = 7.0
#: The first prompt that reads code's own scanner verdict and the hints' evidence labels
#: (ADR 0077). Earlier prompts see their tool results and hints exactly as they were evaluated.
VERDICTS_FROM = 7.1
#: The first prompt that relies on code knowing the parcel's own product (ADR 0078): the search
#: defaults to it, another product needs `other_product_reason`, and conflicts are flagged.
OWN_PRODUCT_FROM = 7.2
#: The first prompt whose uphold may rest on the owner's E3 rule (ADR 0080): the charge on the
#: seller's own declared size equals the charge, with nothing else open.
DECLARED_CHARGE_FROM = 7.3
#: May an investigation search another product than the parcel's at all (with a reason)?
ALLOW_OTHER_PRODUCT_SEARCH = True
#: Tool-result fields each prompt version first reads; earlier versions never see them.
FIELDS_FROM = {VERDICT_KEY: VERDICTS_FROM, "conflicts_with_this_parcel": OWN_PRODUCT_FROM}
#: Tool arguments each prompt version first knows; earlier versions are not shown them.
ARGUMENTS_FROM = {"other_product_reason": OWN_PRODUCT_FROM}
MAX_TOOL_CALLS = 5
MAX_PAID_CALLS = 1
MAX_DECISION_RETRIES = 1
MAX_RESULT_CHARS = 4000
#: What the turn log keeps of a result, for reviewers (trusted data only, never outside text).
MAX_LOGGED_RESULT_CHARS = 1500
PAID_TOOLS = frozenset({"analyze_parcel_image"})
#: Tools whose answer cannot change within a case: history and statistics before the parcel,
#: the policy text, the parcel's photo. Their results are reused across the case's rounds.
STABLE_TOOLS = frozenset(
    {"search_past_shipments", "get_scanner_statistics", "lookup_policy", "analyze_parcel_image"}
)
#: The comparison arm's look-ups, run by code (free tools only, default arguments).
ENRICHED_DEFAULTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("search_past_shipments", {"packaging_id": "any"}),
    ("get_scanner_statistics", {}),
    ("search_past_disputes", {"match": "scanner"}),
)
REMEMBERED_CASES = 500


@dataclass(frozen=True)
class Note:
    """One investigation step, shown to the model on the next turn. `ref` is citable."""

    ref: str
    tool: str
    arguments: str
    result: str
    untrusted: bool = False
    #: Only a result that answered can be cited (audit AUD-22).
    ok: bool = False
    #: What the tool answered, for code's own checks (never rendered from here).
    data: Mapping[str, Any] | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "step": self.ref,
            "tool": self.tool,
            "argument": self.arguments,
            "result": self.result,
            "untrusted": self.untrusted,
        }


@dataclass
class Turn:
    """What one model turn cost and did - the per-case observability record."""

    case_id: str
    gather_round: int
    turn: int
    step: str
    arguments: str
    tool_ok: bool | None
    tool_ms: int
    reused: bool
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    latency_ms: int
    cost_usd: str
    #: The citable reference of a tool result ("T1.2": round 1, second call) and what it said,
    #: so a reviewer can follow what the recommendation rests on (audit AUD-13).
    ref: str = ""
    result: str = ""


@dataclass
class InvestigatorReasoner:
    """Implements Reasoner. Investigation tools in a bounded loop through the guarded gateway."""

    prompts: PromptRegistry
    gateway: ModelGateway
    ids: IdGenerator
    clock: Clock
    toolbox: Toolbox
    version: str = VERSION
    max_output_tokens: int = 4000
    #: False: the comparison arm (code runs ENRICHED_DEFAULTS, the model decides in one call).
    agentic: bool = True
    #: Where each turn's record goes (a log in the running app; a list in tests and evals).
    record: Callable[[Turn], None] | None = None
    #: The last case's turns, for tests and the eval report.
    trace: list[Turn] = field(default_factory=list)
    _memory: OrderedDict[str, dict[tuple[str, str], ToolOutput]] = field(
        default_factory=OrderedDict
    )

    def propose(self, briefing: CaseBriefing) -> Proposal:
        view = build_view(
            briefing,
            reading_block=True,  # v4's reply-reading block (AUD-05)
            hints=_number(self.version) >= HINTS_FROM,
            hint_labels=_number(self.version) >= VERDICTS_FROM,
        )
        ctx = ToolContext(
            case_id=briefing.case_id,
            facts=briefing.facts,
            evidence=tuple(i.result for i in briefing.evidence.items),
        )
        memory = self._memory.setdefault(str(briefing.case_id), {})
        self._memory.move_to_end(str(briefing.case_id))
        while len(self._memory) > REMEMBERED_CASES:
            self._memory.popitem(last=False)
        self.trace = []
        round_ = briefing.evidence.gather_round
        notes: list[Note] = []
        run: dict[tuple[str, str], str] = {}  # (tool, args) -> the note that holds its result
        calls = paid = rejected = 0
        # The ids this case accepts, only where the model chooses its own arguments.
        accepted = self.toolbox.accepted(ctx) if self.agentic else {}
        if not self.agentic:
            for tool, args in ENRICHED_DEFAULTS:
                if tool in self.toolbox.names:
                    calls += 1
                    notes.extend(
                        self._run(ctx, tool, args, f"T{round_}.{calls}", memory, run, briefing, 0)
                    )
                    if tool == "get_scanner_statistics" and _scanner_unknown(notes[-1]):
                        # Too few readings is not a clean record: look one level up (ADR 0075).
                        calls += 1
                        notes.extend(
                            self._run(
                                ctx,
                                tool,
                                {"level": "hub"},
                                f"T{round_}.{calls}",
                                memory,
                                run,
                                briefing,
                                0,
                            )
                        )
        turn = 0
        while True:
            turn += 1
            budget_left = 0 if not self.agentic else MAX_TOOL_CALLS - calls
            must_decide = budget_left <= 0
            response, rendered = self._ask(
                briefing, view, notes, budget_left, paid, must_decide, turn, accepted
            )
            try:
                step, arguments, draft = _parse(response.output)
            except InvalidModelOutput:
                self._log(briefing, turn, response, "invalid", "", False, 0, reused=False)
                raise
            if step == "decide":
                cited = dataclasses.replace(view, citable_ids=view.citable_ids | _note_ids(notes))
                items = allowed_items(rendered.output_schema)
                found = tuple(
                    c for n in notes if n.ok and n.data for c in tool_contradictions(n.tool, n.data)
                )
                try:
                    check(
                        draft,
                        briefing,
                        cited,
                        allowed_items=items,
                        history_support=_history_support(draft, notes),
                        contradictions=found,
                        # E3 (ADR 0080, option A): only after the scanner itself was checked and
                        # code's verdict is that it does not read high.
                        declared_charge=_number(self.version) >= DECLARED_CHARGE_FROM
                        and _scanner_cleared(notes),
                    )
                    premature = (
                        seller_before_hub(briefing, found)
                        if draft.get("action") == "request_seller_evidence"
                        else None
                    )
                    if premature:
                        raise InvalidModelOutput(premature)
                except InvalidModelOutput as problem:
                    reason = str(problem.args[0])
                    # The exact reason, for the reviewer and the evaluation (ADR 0073).
                    self._log(
                        briefing,
                        turn,
                        response,
                        "decide",
                        "",
                        None,
                        0,
                        reused=False,
                        result=f"rejected: {reason}{_uncitable(draft, cited.citable_ids)}",
                    )
                    if rejected >= MAX_DECISION_RETRIES:
                        raise
                    # Code's own check, given back once with how to fix it: only code's own ids
                    # and lists, never the model's words quoted back.
                    rejected += 1
                    hint = _how_to_fix(reason, _note_ids(notes), items)
                    notes.append(
                        Note(f"R{round_}.{rejected}", "decide", "", f"rejected: {reason}.{hint}")
                    )
                    continue
                self._log(
                    briefing, turn, response, "decide", "", None, 0, reused=False, result="accepted"
                )
                return self._proposal(draft, response, briefing, rendered)
            if must_decide:
                self._log(
                    briefing,
                    turn,
                    response,
                    step,
                    arguments,
                    False,
                    0,
                    reused=False,
                    result="rejected: no tool calls left in this round",
                )
                if rejected >= MAX_DECISION_RETRIES:
                    raise InvalidModelOutput("the investigation used its budget without deciding")
                rejected += 1
                notes.append(
                    Note(
                        f"R{round_}.{rejected}",
                        step,
                        "",
                        "not run: no tool calls are left in this round. Decide now from the"
                        " briefing and the results above.",
                    )
                )
                continue
            calls += 1
            ref = f"T{round_}.{calls}"
            if step not in self.toolbox.names:
                # A tool this run does not offer (its module is off): a step spent, not a crash.
                notes.append(Note(ref, step, arguments, "not available in this run"))
                self._log(
                    briefing, turn, response, step, arguments, False, 0, reused=False, ref=ref
                )
                continue
            if step in PAID_TOOLS and paid >= MAX_PAID_CALLS:
                notes.append(
                    Note(
                        ref,
                        step,
                        arguments,
                        "not run: the paid-check limit for this round is reached",
                    )
                )
                self._log(
                    briefing, turn, response, step, arguments, False, 0, reused=False, ref=ref
                )
                continue
            paid += 1 if step in PAID_TOOLS else 0
            asked = json.loads(arguments)
            if step == "search_past_shipments" and _number(self.version) >= OWN_PRODUCT_FROM:
                asked, refused = _own_product(asked, _parcel_product((accepted or {}).get(step)))
                if refused:
                    notes.append(Note(ref, step, arguments, refused))
                    self._log(
                        briefing,
                        turn,
                        response,
                        step,
                        arguments,
                        False,
                        0,
                        reused=False,
                        ref=ref,
                        result=refused,
                    )
                    continue
            notes.extend(self._run(ctx, step, asked, ref, memory, run, briefing, turn, response))

    # -- one model turn --------------------------------------------------------------------------

    def _ask(
        self,
        briefing: CaseBriefing,
        view: BriefingView,
        notes: list[Note],
        budget_left: int,
        paid: int,
        must_decide: bool,
        turn: int,
        accepted: dict[str, str] | None = None,
    ) -> tuple[ModelResponse, RenderedPrompt]:
        variables: dict[str, Any] = {
            "b": view.b,
            "notes": [n.as_json() for n in notes],
            "tools": [
                {
                    "name": s.name,
                    "description": s.description,
                    "arguments": _arguments(
                        s.input_schema,
                        hide={a for a, v in ARGUMENTS_FROM.items() if _number(self.version) < v},
                    ),
                    "accepted": _own_product_first((accepted or {}).get(s.name, ""))
                    if _number(self.version) >= OWN_PRODUCT_FROM
                    else (accepted or {}).get(s.name, ""),
                }
                for s in self.toolbox.specs()
                if self.agentic
            ],
            "citable": sorted(view.citable_ids),
            "has_statement": briefing.facts.statement is not None,
            "steps_left": max(budget_left, 0),
            "paid_left": max(MAX_PAID_CALLS - paid, 0),
            "must_decide": "true" if must_decide else "false",
            # Only where a round can take several turns: a one-call arm would pay the cache
            # write's premium and never read it back.
            "cache_break": PROMPT_CACHE_BREAK if self.agentic else "",
        }
        rendered = self.prompts.load(PROMPT, self.version, variables, view.untrusted)
        try:
            response = self.gateway.complete(
                ModelRequest(
                    case_id=briefing.case_id,
                    purpose="case_investigator",
                    prompt=rendered,
                    max_output_tokens=self.max_output_tokens,
                )
            )
            return response, rendered
        except InvalidModelOutput as invalid:
            # An answer that failed the output schema twice (the gateway's own retry): why, for
            # the reviewer. Not shown to the model; the station hands the case to a person.
            self._log(
                briefing,
                turn,
                None,
                "invalid_output",
                "",
                False,
                0,
                reused=False,
                result=str(invalid.args[0] if invalid.args else "")[:MAX_LOGGED_RESULT_CHARS],
            )
            raise
        except (TransientPortError, ModuleUnavailable):
            # Recorded either way; the guarded gateway's call log holds the call and its cost.
            self._log(briefing, turn, None, "model_error", "", False, 0, reused=False)
            if turn > 1:
                # The model answered before and stopped mid-investigation: a person decides.
                raise InvalidModelOutput("the model stopped answering mid-investigation") from None
            # No model turn yet (whatever code looked up first): the same fallback as every
            # engine - the rules baseline, where the station has one (audit AUD-10).
            raise

    # -- running a tool --------------------------------------------------------------------------

    def _run(
        self,
        ctx: ToolContext,
        tool: str,
        args: dict[str, Any],
        ref: str,
        memory: dict[tuple[str, str], ToolOutput],
        run: dict[tuple[str, str], str],
        briefing: CaseBriefing,
        turn: int,
        response: ModelResponse | None = None,
    ) -> list[Note]:
        canon = json.dumps(args, sort_keys=True, default=str)
        # {} and {"level": "scanner"} are one query: compare with the tool's defaults filled in.
        key = (tool, json.dumps(self._defaults(tool) | args, sort_keys=True, default=str))
        if key in run:
            note = Note(ref, tool, canon, f"same query as {run[key]}: cite {run[key]}")
            self._log(briefing, turn, response, tool, canon, True, 0, reused=True, ref=ref)
            return [note]
        reused = tool in STABLE_TOOLS and key in memory
        started = time.monotonic()
        output = memory[key] if reused else self.toolbox.call(tool, ctx, args)
        elapsed = int((time.monotonic() - started) * 1000)
        if tool in STABLE_TOOLS and output.ok:
            memory[key] = output
        run[key] = ref
        body: dict[str, Any] = {"ok": output.ok}
        if output.ok:
            body["data"] = output.data
            hidden = {k for k, v in FIELDS_FROM.items() if _number(self.version) < v}
            if hidden & set(output.data or {}):
                # An earlier prompt sees the result as it was evaluated; code still reads it.
                body["data"] = {k: v for k, v in output.data.items() if k not in hidden}
        else:
            body["error"] = output.error
            if output.data:
                body["data"] = output.data
        # The tool's own order: summary fields first, bulky records last, so a cut loses records.
        text = json.dumps(body, default=str)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + ' ... [cut: narrow the query or lower "limit"]'
        prefix = "(reused from an earlier round) " if reused else ""
        self._log(
            briefing,
            turn,
            response,
            tool,
            canon,
            output.ok,
            elapsed,
            reused=reused,
            ref=ref,
            result=text[:MAX_LOGGED_RESULT_CHARS],
        )
        notes = [Note(ref, tool, canon, prefix + text, ok=output.ok, data=output.data)]
        for n, outside in enumerate(output.untrusted):
            notes.append(
                Note(
                    f"{ref}.{n}",
                    tool,
                    canon,
                    neutralise(outside.text)[:MAX_RESULT_CHARS],
                    untrusted=True,
                )
            )
        return notes

    def _defaults(self, tool: str) -> dict[str, Any]:
        spec = next((s for s in self.toolbox.specs() if s.name == tool), None)
        properties = (spec.input_schema.get("properties") or {}) if spec else {}
        return {name: p["default"] for name, p in properties.items() if "default" in p}

    # -- observability ---------------------------------------------------------------------------

    def _log(
        self,
        briefing: CaseBriefing,
        turn: int,
        response: ModelResponse | None,
        step: str,
        arguments: str,
        ok: bool | None,
        tool_ms: int,
        *,
        reused: bool,
        ref: str = "",
        result: str = "",
    ) -> None:
        usage = response.usage if response is not None else None
        entry = Turn(
            case_id=str(briefing.case_id),
            gather_round=briefing.evidence.gather_round,
            turn=turn,
            step=step,
            arguments=arguments,
            tool_ok=ok,
            tool_ms=tool_ms,
            reused=reused,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cache_write_tokens=usage.cache_write_tokens if usage else 0,
            cache_read_tokens=usage.cache_read_tokens if usage else 0,
            latency_ms=usage.latency_ms if usage else 0,
            cost_usd=str(usage.cost_usd) if usage else "0",
            ref=ref,
            result=result,
        )
        self.trace.append(entry)
        if self.record is not None:
            self.record(entry)

    # -- the decision ----------------------------------------------------------------------------

    def _proposal(
        self,
        draft: Mapping[str, Any],
        response: ModelResponse,
        briefing: CaseBriefing,
        rendered: RenderedPrompt,
    ) -> Proposal:
        decided = response.model_copy(update={"output": _audit_if_delivered(draft, briefing)})
        return to_proposal(
            decided,
            briefing,
            briefing_hash=payload_hash(rendered.messages[-1].content),
            prompt_name=PROMPT,
            prompt_version=self.version,
            prompt_hash=rendered.hash,
            ids=self.ids,
            clock=self.clock,
        )


def _parse(output: Mapping[str, Any]) -> tuple[str, str, Mapping[str, Any]]:
    """(step, canonical arguments, draft). A draft is required only with `decide`. Which tools
    this run offers is the loop's question, not the parser's (audit AUD-09)."""
    step = str(output.get("step", ""))
    if not step:
        raise InvalidModelOutput("a turn must name a step")
    arguments = output.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise InvalidModelOutput("arguments must be an object")
    draft = output.get("draft")
    if step == "decide" and not isinstance(draft, dict):
        raise InvalidModelOutput("a decision must carry the complete proposal in 'draft'")
    return step, json.dumps(arguments, sort_keys=True, default=str), draft or {}


def _number(version: str) -> float:
    """ "v7.1" -> 7.1, for ordering prompt versions."""
    return float(version.lstrip("v"))


def _audit_if_delivered(draft: Mapping[str, Any], briefing: CaseBriefing) -> dict[str, Any]:
    """A hub request for a delivered parcel asks for an audit, never a re-measure (ADR 0075):
    code sets the approved wording, as the pack already replaces any unapproved one."""
    out = dict(draft)
    if (
        out.get("action") == "request_remeasurement"
        and briefing.facts.pack_facts.get(STATUS_KEY) == DELIVERED
    ):
        out["action_parameters"] = dict(out.get("action_parameters") or {}) | {
            "remeasurement_question": DELIVERED_AUDIT_QUESTION
        }
    return out


def _scanner_cleared(notes: list[Note]) -> bool:
    """The investigation looked at the scanner or hub statistics and every verdict code gave was
    "does not read high": none reading high, none "insufficient_data" (too few readings is not
    a clean record), so no scanner or hub concern is left open (ADR 0080, option A)."""
    verdicts = [
        (n.data or {}).get(VERDICT_KEY)
        for n in notes
        if n.ok and n.tool == "get_scanner_statistics"
    ]
    return bool(verdicts) and all(v is False for v in verdicts)


def _scanner_unknown(note: Note) -> bool:
    """The scanner-level look-up answered, but this scanner had too few recent readings."""
    windows = (note.data or {}).get("windows") or {}
    return note.ok and (windows.get("last_60_days") or {}).get("this_scanner") == (
        "insufficient_data"
    )


def _history_support(draft: Mapping[str, Any], notes: list[Note]) -> int:
    """The most trusted comparable shipments in a past-shipments search the decision cites."""
    cited = {
        str(r)
        for f in draft.get("findings") or []
        if isinstance(f, dict)
        for r in f.get("evidence_refs") or []
    }
    return max(
        (
            comparable_support(n.data or {})
            for n in notes
            if n.ok
            and n.tool == "search_past_shipments"
            and (n.ref in cited or "tool:search_past_shipments" in cited)
        ),
        default=0,
    )


def _uncitable(draft: Mapping[str, Any], citable: frozenset[str]) -> str:
    """For the turn log only: which cited ids were refused (model-written, so cut short)."""
    refs = [
        str(r)[:40]
        for f in draft.get("findings") or []
        if isinstance(f, dict)
        for r in f.get("evidence_refs") or []
        if r not in citable
    ]
    return f"; not citable: {', '.join(refs[:5])}" if refs else ""


def _how_to_fix(reason: str, answered: frozenset[str], items: frozenset[str] | None) -> str:
    """What a rejected decision should change, from code's own ids and lists."""
    if "cites an id" in reason:
        tools = ", ".join(sorted(answered)) or "none yet"
        return (
            " Cite only ids shown in the briefing, or a tool result that answered"
            f" (citable tool results: {tools}). A result that did not answer cannot be cited."
        )
    if ("requested item" in reason or "requested_items" in reason) and items:
        return " Choose 1 or 2 items word for word from: " + "; ".join(sorted(items)) + "."
    return ""


def _note_ids(notes: list[Note]) -> frozenset[str]:
    """What the model may cite: a tool result that answered, by its reference ("T1.2") or by
    tool ("tool:get_scanner_statistics"). Not a refused, missing or "same query" note (AUD-22)."""
    answered = [n for n in notes if n.ok and not n.untrusted]
    return frozenset({n.ref for n in answered} | {f"tool:{n.tool}" for n in answered})


def _parcel_product(accepted: str | None) -> str | None:
    """The disputed parcel's product, from the tool's own accepted-ids line ("... X = this
    parcel ..."): code's knowledge, never the model's."""
    for part in (accepted or "").split(";"):
        name, _, values = part.strip().partition(": ")
        if name == "sku_id":
            for value in values.split(", "):
                if value.endswith(" = this parcel"):
                    return value.removesuffix(" = this parcel")
    return None


def _own_product_first(accepted: str) -> str:
    """v7.2's wording of the product ids: the parcel's product is the default, named first."""
    mine = _parcel_product(accepted)
    if not mine:
        return accepted
    parts = []
    for part in accepted.split("; "):
        name, _, values = part.partition(": ")
        if name == "sku_id":
            others = [v for v in values.split(", ") if not v.endswith(" = this parcel")]
            part = f"sku_id: omit it - this parcel's product, {mine}, is searched by default" + (
                f"; another product only with other_product_reason: {', '.join(others)}"
                if others
                else ""
            )
        parts.append(part)
    return "; ".join(parts)


def _own_product(asked: dict[str, Any], mine: str | None) -> tuple[dict[str, Any], str]:
    """(the search to run, or why it was not run) for v7.2 (ADR 0078). The parcel's own product
    is the default, so naming it is dropped; another product needs a reason, and is allowed
    only where ALLOW_OTHER_PRODUCT_SEARCH."""
    sku = asked.get("sku_id")
    if not sku or mine is None or sku == mine:
        return {k: v for k, v in asked.items() if k != "sku_id"}, ""
    if not ALLOW_OTHER_PRODUCT_SEARCH:
        return asked, f"not run: searching another product ({sku}) is not permitted"
    if not str(asked.get("other_product_reason") or "").strip():
        return asked, (
            f"not run: {sku} is not this parcel's product ({mine}). Omit sku_id to search this "
            "parcel's product; to search another, give other_product_reason."
        )
    return asked, ""


def _arguments(schema: Mapping[str, Any], hide: set[str] | frozenset[str] = frozenset()) -> str:
    """A tool's arguments in one line for the prompt: each name with its type or values."""
    parts = []
    for name, spec in (schema.get("properties") or {}).items():
        if name in hide:
            continue
        if "enum" in spec:
            shown = "|".join(map(str, spec["enum"]))
        elif "anyOf" in spec:
            options = [s for s in spec["anyOf"] if s.get("type") != "null"]
            shown = "|".join(
                str(s.get("const", s.get("format", s.get("type", "")))) for s in options
            )
        else:
            shown = str(spec.get("format", spec.get("type", "")))
        # The same bounds the tool validates: a limit the prompt hides is a limit the model breaks.
        if "minimum" in spec or "maximum" in spec:
            shown += f" {spec.get('minimum', '')}-{spec.get('maximum', '')}"
        parts.append(f"{name} ({shown})")
    return ", ".join(parts) or "none"


__all__ = [
    "ADAPTER",
    "ENRICHED_DEFAULTS",
    "MAX_PAID_CALLS",
    "MAX_TOOL_CALLS",
    "PROMPT",
    "VERSION",
    "InvestigatorReasoner",
    "Turn",
]
