"""The composition root — the only place that builds anything (ARCHITECTURE.md sections 2-3).

Everything else in this project takes its dependencies through its constructor and has no way
to reach out for one. That is what makes the kernel testable without mocks and what lets a
module be swapped by editing a YAML file rather than a call site. The cost is that one file
has to know about everything, and this is that file: it reads configuration, validates the
module combination, builds the adapters the registry chose, and hands them over.

Three rules hold here and nowhere else. This is the only module that reads the environment.
It is the only one that constructs an adapter. And nothing imports it — `tests/architecture/
test_composition_root.py` enforces that, because a module that imported the composition root
could reach any adapter in the system and the dependency rule would be decoration.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from fastapi import FastAPI

from dispute_agent.api import build_router
from dispute_agent.api.online_judge import CAP_USD as ONLINE_CAP_USD
from dispute_agent.api.online_judge import FILE as ONLINE_FILE
from dispute_agent.api.online_judge import (
    JUDGE_LOG,
    JudgedReasoner,
    OnlineEvals,
    OnlineJudgeJob,
)
from dispute_agent.api.runtime import Runtime
from dispute_agent.infra.clock import SystemClock
from dispute_agent.infra.ids import UlidIdGenerator
from dispute_agent.infra.logging import configure_logging
from dispute_agent.infra.settings import Settings
from dispute_agent.kernel.domain.errors import ConfigError
from dispute_agent.kernel.registry.registry import ModulesFile, Registry
from dispute_agent.kernel.registry.validation import validate_modules
from dispute_agent.modules.approvals.disabled import DisabledApprovalService
from dispute_agent.modules.cross_case.null import NullOutcomeObserver, NullPatternContextProvider
from dispute_agent.modules.email.disabled import DisabledMessageChannel
from dispute_agent.modules.evidence.disabled import DisabledEvidenceSource
from dispute_agent.modules.input_screen.disabled import DisabledInputScreen
from dispute_agent.modules.input_screen.rules_based import RulesBasedInputScreen
from dispute_agent.modules.ledger.disabled import DisabledLedger
from dispute_agent.modules.model_gateway.disabled import DisabledModelGateway
from dispute_agent.modules.reasoning.disabled import (
    DisabledMessageDrafter,
    DisabledReasoner,
    DisabledReplyInterpreter,
)
from dispute_agent.modules.ticketing.disabled import DisabledTicketingSystem
from dispute_agent.modules.tracing.noop import NoopTracer

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping
    from decimal import Decimal

    from dispute_agent.api.scenario_runner import ScenarioModels
    from dispute_agent.kernel.domain.reasoning import ModelRequest
    from dispute_agent.kernel.orchestrator.toolbox import Toolbox
    from dispute_agent.kernel.policy.config import PolicyConfig
    from dispute_agent.kernel.ports import (
        ApprovalService,
        CaseOutcomeObserver,
        Clock,
        EvidenceSource,
        IdGenerator,
        InputScreen,
        Ledger,
        MessageChannel,
        MessageDrafter,
        ModelGateway,
        PatternContextProvider,
        Reasoner,
        ReplyInterpreter,
        TicketingSystem,
        Tracer,
    )

#: The project folder, so config, prompts and the call log are found from any working
#: directory (Phase 4P safety review, LOW).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_DIR = PROJECT_ROOT / "config"
#: The image check's saved answers from its last live evaluation run (ADR 0049), replayed by
#: the `recorded` adapter so a demo shows real verdicts with no model call.
RECORDED_IMAGE_ANSWERS = (
    PROJECT_ROOT
    / "src"
    / "dispute_agent"
    / "modules"
    / "evals"
    / "parcel_photos"
    / "recorded_v1.json"
)


@dataclass(frozen=True)
class Adapters:
    """Every port, wired. Passed by constructor from here on down."""

    evidence: EvidenceSource
    model_gateway: ModelGateway
    reasoner: Reasoner
    reply_interpreter: ReplyInterpreter
    message_drafter: MessageDrafter
    input_screen: InputScreen
    tracer: Tracer
    email: MessageChannel
    ticketing: TicketingSystem
    ledger: Ledger
    approvals: ApprovalService
    patterns: PatternContextProvider
    outcomes: CaseOutcomeObserver


@dataclass(frozen=True)
class Application:
    """What `create_app` assembled, so a test can look at the wiring without HTTP."""

    registry: Registry
    adapters: Adapters
    app_env: str
    settings: Settings
    clock: Clock
    ids: IdGenerator
    #: None when no database path was given, which is how a configuration-only check
    #: (and the /healthz tests) build an app without touching storage.
    runtime: Runtime | None = None


#: An owner-only override of modules.yaml, git-ignored: lets one machine run a real channel
#: (for example `ticketing: jira_cloud`) while the shared file - and CI, which has no
#: accounts - keeps the fakes. docs/MODULES.md.
LOCAL_MODULES = "modules.local.yaml"


def load_modules_file(config_dir: Path, name: str | None = None) -> ModulesFile:
    """`name` (the MODULES_FILE setting) wins; else the git-ignored local file; else the shared one.

    The hosted console names `modules.hosted.yaml` (ADR 0045). A named file that is missing is
    an error, never a quiet fall back to another configuration.
    """
    if name:
        path = config_dir / name
        if not path.is_file():
            raise ConfigError(f"MODULES_FILE names {name!r}, which is not in {config_dir}")
        return ModulesFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    local = config_dir / LOCAL_MODULES
    path = local if local.is_file() else config_dir / "modules.yaml"
    if not path.is_file():
        raise ConfigError(f"no modules.yaml at {path}")
    return ModulesFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


#: Where shipments added on the console are kept, beside the case database (ADR 0056).
ADDED_SHIPMENTS = "shipments.sqlite3"


def _seed_charges(ledger: Any, added: Path | None = None) -> None:
    """The synthetic world's charges, so the simulated ledger has what was billed (R16).

    Idempotent (INSERT OR IGNORE on the transaction id): a restart seeds nothing twice. Added
    shipments are seeded too, so a ledger rebuilt from empty still has their charges.
    """
    from dispute_agent.kernel.domain.values import Money
    from dispute_agent.modules.evidence.synthetic_shipments.added import AddedShipments
    from dispute_agent.modules.evidence.synthetic_shipments.catalogue import catalogue
    from dispute_agent.modules.evidence.synthetic_shipments.fixtures import FIXTURES, fixture

    built = [fixture(name) for name in FIXTURES]
    # The demo sellers' shipments (ADR 0060). Left out, R16 found nothing owed on them and
    # refused every credit a person or the agent chose (live, SHP-102025, 2026-11-25).
    built += list(catalogue().by_ref.values())
    if added is not None:
        built += AddedShipments(added).all()
    for one in built:
        for entry in one.shipment.ledger:
            if entry.kind == "DEBIT":
                ledger.seed_debit(
                    entry.shipment_ref,
                    Money.from_paise(entry.amount_paise),
                    entry.reason_code or "weight_charge",
                    entry.transaction_id,
                )


def _needs_accounts(module: str, adapter: str) -> ConfigError:
    """A real channel needs the owner's own test accounts, never built from defaults (I11)."""
    return ConfigError(
        f"module {module!r} with adapter {adapter!r} needs the owner's test account; follow "
        "docs/SETUP_CHANNELS.md, or use the fake adapter"
    )


def _not_built(module: str, adapter: str) -> ConfigError:
    """Fail fast and say so plainly (CLAUDE.md section 6).

    Phase 0 has the Disabled adapters and three real ones. Enabling a module whose adapter is
    still unwritten is a configuration mistake, and finding out at startup is much better than
    finding out when a case reaches it.
    """
    return ConfigError(
        f"module {module!r} is enabled with adapter {adapter!r}, which is not built yet"
    )


def _build_langfuse(settings: Settings | None) -> Tracer:
    """AI-call spans to Langfuse (ADR 0057), or the no-op tracer without its keys.

    Unlike email or Jira, a missing tracer must not stop the app: observability is the one
    module whose absence changes nothing the system decides (modules/tracing/noop).
    """
    secret = None if settings is None else settings.langfuse_secret_key
    if settings is None or not (settings.langfuse_public_key and secret):
        import structlog

        structlog.get_logger(__name__).warning("langfuse_keys_missing", adapter="noop")
        return NoopTracer()
    from dispute_agent.modules.tracing.otel import OtelTracer

    return OtelTracer.to_langfuse(
        settings.langfuse_host, settings.langfuse_public_key, secret.get_secret_value()
    )


def _build_gmail(settings: Settings | None) -> MessageChannel:
    """The owner's pilot Gmail (ADR 0038). Refuses without every setting and a sign-in (I11)."""
    from dispute_agent.modules.email.gmail_api.auth import GmailAuth, SecretRefreshStore
    from dispute_agent.modules.email.gmail_api.channel import GmailChannel

    secret = None if settings is None else settings.gmail_client_secret
    if settings is None or not (settings.gmail_client_id and secret and settings.gmail_mailbox):
        raise _needs_accounts("email", "gmail_api")
    refresh = settings.gmail_refresh_token
    auth = GmailAuth(
        client_id=settings.gmail_client_id,
        client_secret=secret.get_secret_value(),
        cache_path=settings.gmail_token_cache_path,
        timeout_s=settings.http_timeout_s,
        # A hosted console has the sign-in as a secret, in memory only (ADR 0045); the owner's
        # machine keeps the encrypted file.
        store=SecretRefreshStore(refresh.get_secret_value()) if refresh else None,
    )
    # Not signed in still builds: sends then fail as reauth_required and cases reach a person,
    # exactly as config.md describes for outlook_graph. `make gmail-login` fixes it.
    return GmailChannel(
        auth=auth, mailbox=settings.gmail_mailbox, timeout_s=settings.http_timeout_s
    )


def _build_jira(settings: Settings | None) -> TicketingSystem:
    """The owner's real Jira test project (ADR 0020). Refuses without every setting (I11)."""
    from dispute_agent.modules.ticketing.jira_cloud.ticketing import JiraCloudTicketing

    token = None if settings is None else settings.jira_api_token
    if settings is None or not (
        settings.jira_base_url and settings.jira_email and token and settings.jira_project_key
    ):
        raise _needs_accounts("ticketing", "jira_cloud")
    return JiraCloudTicketing(
        base_url=settings.jira_base_url,
        email=settings.jira_email,
        api_token=token.get_secret_value(),
        project_key=settings.jira_project_key,
        timeout_s=settings.http_timeout_s,
    )


def build_live_channels(
    settings: Settings, *, jira: bool
) -> tuple[MessageChannel, TicketingSystem | None]:
    """The live demo's real adapters: the owner's Gmail, and Jira only when asked for.

    The same builders the running app uses, so the demo cannot drift from it. Both refuse
    without their settings (I11).
    """
    return _build_gmail(settings), (_build_jira(settings) if jira else None)


def shipment_keys(evidence: Any) -> Callable[[str], Mapping[str, str]]:
    """A shipment's cluster keys (scanner, hub, SKU), from the evidence adapter (P7-02).

    Modules never import each other, so the bridge is built here. An evidence adapter that
    cannot name a shipment's keys raises LookupError for every shipment: the pattern provider
    turns that into caution, never into "no patterns".
    """
    keys_for = getattr(evidence, "keys_for", None)
    if callable(keys_for):
        return keys_for  # type: ignore[no-any-return]

    def unknown(shipment_ref: str) -> Mapping[str, str]:
        raise LookupError("the evidence adapter gives no shipment keys")

    return unknown


def pattern_engine(database: Path | None, *, reader: bool = False) -> Any:
    """The case database, with the cross-case tables (migration 0002, idempotent).

    `reader=True`: a second engine whose transactions take no write lock, for the pattern
    lookup that runs inside a case's open transaction (see `create_sqlite_engine`).
    """
    import tempfile

    from dispute_agent.infra.sqlite.engine import (
        apply_schema,
        create_sqlite_engine,
        schema_sql_path,
    )
    from dispute_agent.infra.sqlite.patterns import apply_pattern_schema

    if database is None:
        # A configuration check: a throwaway database, never data/.
        path = Path(tempfile.mkdtemp(prefix="patterns-")) / "cases.sqlite3"
        engine = create_sqlite_engine(path)
        apply_schema(engine, schema_sql_path().read_text(encoding="utf-8"))
    else:
        engine = create_sqlite_engine(database)
    apply_pattern_schema(engine)
    if reader:
        return create_sqlite_engine(str(engine.url.database), deferred=True)
    return engine


def _build_cross_case(
    evidence: Any, database: Path | None, clock: Clock, *, min_related_cases: int
) -> tuple[PatternContextProvider, CaseOutcomeObserver]:
    from dispute_agent.modules.cross_case.analyzer.observer import SqlOutcomeObserver
    from dispute_agent.modules.cross_case.sql_context import (
        PatternRepository,
        SqlPatternContextProvider,
    )

    keys = shipment_keys(evidence)
    reads = PatternRepository(pattern_engine(database, reader=True))
    writes = PatternRepository(pattern_engine(database))
    return (
        SqlPatternContextProvider(reads, keys, min_related_cases=min_related_cases),
        SqlOutcomeObserver(writes, keys, clock),
    )


def _pattern_analyst(
    registry: Registry,
    modules: Mapping[str, bool],
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    tracer: Tracer | None = None,
) -> Any:
    """The analyst when the model route is on (D57); None otherwise - patterns then keep
    their code-written summary, and nothing else changes."""
    if not modules.get("model_gateway"):
        return None
    route = registry.adapter_name("model_gateway")
    if route == "foundry_agent_service":
        route = "foundry_openai"  # the analyst calls the deployment; it has no Foundry agent
    return build_pattern_analyst(settings, policy, clock, ids, route=route, tracer=tracer)


def build_cross_case_job(
    *,
    engine: Any,
    adapters: Adapters,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    modules: Mapping[str, bool],
    kill_switch: Any,
    analyst: Any = None,
) -> Any:
    """The scheduled cross-case analysis (P7-03 to P7-09). The analyzer holds no write port;
    the investigation goes through the kernel's PolicyEngine and ActionExecutor (I2)."""
    from dispute_agent.kernel.executor.executor import ActionExecutor
    from dispute_agent.kernel.policy.engine import PolicyEngine
    from dispute_agent.kernel.policy.rules import phase_5_rules
    from dispute_agent.modules.cross_case.analyzer import PatternAnalyzer, Thresholds
    from dispute_agent.modules.cross_case.analyzer.confirmation import (
        ConfirmationRule,
        FindingsReader,
    )
    from dispute_agent.modules.cross_case.analyzer.investigations import (
        Investigations,
        PatternActionStore,
    )
    from dispute_agent.modules.cross_case.analyzer.job import CrossCaseJob
    from dispute_agent.modules.cross_case.analyzer.recurrence import RecurrenceMonitor
    from dispute_agent.modules.cross_case.sql_context import PatternRepository
    from dispute_agent.modules.ticketing.write_port import IssueWritePort

    repository = PatternRepository(engine)
    keys = shipment_keys(adapters.evidence)
    thresholds = Thresholds(
        min_related_cases=policy.patterns.min_related_cases,
        window_days=policy.patterns.window_days,
    )
    store = PatternActionStore(engine)
    project = getattr(adapters.ticketing, "project_key", "WD")
    investigations = Investigations(
        engine=engine,
        repository=repository,
        executor=ActionExecutor(PolicyEngine(phase_5_rules(), clock, ids), store, kill_switch),
        actions=store,
        port=lambda subject: IssueWritePort(adapters.ticketing, subject, project),
        ids=ids,
        policy=policy,
        modules=modules,
    )
    rule = ConfirmationRule(repository)
    return CrossCaseJob(
        analyzer=PatternAnalyzer(repository, keys, ids, thresholds),
        investigations=investigations,
        confirmation=rule,
        findings=FindingsReader(rule, adapters.ticketing.fetch_findings, investigations.issue_key),
        recurrence=RecurrenceMonitor(repository, keys, thresholds),
        analyst=analyst,
    )


def build_adapters(
    registry: Registry,
    *,
    clock: Clock | None = None,
    ids: IdGenerator | None = None,
    data_dir: Path | None = None,
    database: Path | None = None,
    min_related_cases: int = 3,
    settings: Settings | None = None,
) -> Adapters:
    """Resolve each module's chosen adapter into an object.

    The registry decided *which* adapter; this decides *how* to build it. Keeping the two
    apart is what lets the kernel validate a combination without importing a single adapter.
    """
    clock = clock or SystemClock()
    ids = ids or UlidIdGenerator()
    # Without a database (a configuration check) the simulated ledger goes to a fresh temp
    # folder, never under data/, so a check cannot touch the real files.
    if data_dir is None:
        import tempfile

        data = Path(tempfile.mkdtemp(prefix="adapters-"))
    else:
        data = data_dir

    evidence_adapter = registry.adapter_name("evidence")
    if evidence_adapter == "disabled":
        evidence: EvidenceSource = DisabledEvidenceSource()
    elif evidence_adapter == "synthetic_shipments":
        from dispute_agent.modules.evidence.synthetic_shipments.added import AddedShipments
        from dispute_agent.modules.evidence.synthetic_shipments.library import (
            SyntheticLibrarySource,
        )

        # Shipments a person added on the console (ADR 0056), beside the case database.
        added = AddedShipments(data / ADDED_SHIPMENTS)
        evidence = SyntheticLibrarySource(clock=clock, added=added)
    else:
        raise _not_built("evidence", evidence_adapter)

    gateway_adapter = registry.adapter_name("model_gateway")
    if gateway_adapter == "disabled":
        gateway: ModelGateway = DisabledModelGateway()
    elif gateway_adapter == "anthropic_direct":
        # Built guarded by the runtime with settings and policy (I14), never unguarded here.
        gateway = DisabledModelGateway()
    else:
        raise _not_built("model_gateway", gateway_adapter)

    reasoning_adapter = registry.adapter_name("reasoning")
    interpreter: ReplyInterpreter = DisabledReplyInterpreter()
    drafter: MessageDrafter = DisabledMessageDrafter()
    if reasoning_adapter == "disabled":
        reasoner: Reasoner = DisabledReasoner()
    elif reasoning_adapter == "rules_only":
        from dispute_agent.modules.reasoning.rules_only.reasoner import RulesOnlyReasoner
        from dispute_agent.packs.weight_dispute.pack import WeightDisputePack

        reasoner = RulesOnlyReasoner(pack=WeightDisputePack(), ids=ids, clock=clock)
    elif reasoning_adapter == "llm" and gateway_adapter == "anthropic_direct":
        reasoner = DisabledReasoner()  # replaced by the runtime's guarded LLM reasoner
    else:
        # `llm` needs the model route built with settings and policy; the runtime builds it
        # (build_model_gateway / build_llm_reasoner), never an unguarded one here (I14).
        raise _not_built("reasoning", reasoning_adapter)

    screen_adapter = registry.adapter_name("input_screen")
    if screen_adapter == "rules_based":
        screen: InputScreen = RulesBasedInputScreen()
    elif screen_adapter == "disabled":
        screen = DisabledInputScreen()
    else:
        raise _not_built("input_screen", screen_adapter)

    tracing_adapter = registry.adapter_name("tracing")
    if tracing_adapter == "noop":
        tracer: Tracer = NoopTracer()
    elif tracing_adapter == "langfuse":
        tracer = _build_langfuse(settings)
    else:
        raise _not_built("tracing", tracing_adapter)

    email_adapter = registry.adapter_name("email")
    if email_adapter == "disabled":
        email: MessageChannel = DisabledMessageChannel()
    elif email_adapter == "fake":
        from dispute_agent.modules.email.fake.channel import FakeMessageChannel

        email = FakeMessageChannel()
    elif email_adapter == "gmail_api":
        email = _build_gmail(settings)
    else:
        raise _needs_accounts("email", email_adapter)

    ticketing_adapter = registry.adapter_name("ticketing")
    if ticketing_adapter == "disabled":
        ticketing: TicketingSystem = DisabledTicketingSystem()
    elif ticketing_adapter == "fake":
        from dispute_agent.modules.ticketing.fake.ticketing import FakeTicketingSystem

        ticketing = FakeTicketingSystem()
    elif ticketing_adapter == "jira_cloud":
        ticketing = _build_jira(settings)
    else:
        raise _needs_accounts("ticketing", ticketing_adapter)

    ledger_adapter = registry.adapter_name("ledger")
    if ledger_adapter == "disabled":
        ledger: Ledger = DisabledLedger()
    elif ledger_adapter == "simulated":
        from dispute_agent.modules.ledger.simulated.ledger import SimulatedLedger

        ledger = SimulatedLedger(data / "ledger.sqlite3", clock=clock.now)
        if evidence_adapter == "synthetic_shipments":
            _seed_charges(ledger, data / ADDED_SHIPMENTS)
    else:
        raise _not_built("ledger", ledger_adapter)

    approvals_adapter = registry.adapter_name("approvals")
    if approvals_adapter not in ("disabled", "store_backed"):
        raise _not_built("approvals", approvals_adapter)
    # store_backed: approvals live in the case database and the review console decides them
    # there (ADR 0018); the line writes them through its unit of work. The notify/withdraw
    # port is not called by the line yet (BACKLOG), so nothing is wired behind it.
    approvals: ApprovalService = DisabledApprovalService()

    cross_case_adapter = registry.adapter_name("cross_case")
    if cross_case_adapter == "null":
        patterns: PatternContextProvider = NullPatternContextProvider()
        outcomes: CaseOutcomeObserver = NullOutcomeObserver()
    elif cross_case_adapter == "sql_context":
        patterns, outcomes = _build_cross_case(
            evidence, database, clock, min_related_cases=min_related_cases
        )
    else:
        raise _not_built("cross_case", cross_case_adapter)

    return Adapters(
        evidence=evidence,
        model_gateway=gateway,
        reasoner=reasoner,
        reply_interpreter=interpreter,
        message_drafter=drafter,
        input_screen=screen,
        tracer=tracer,
        email=email,
        ticketing=ticketing,
        ledger=ledger,
        approvals=approvals,
        patterns=patterns,
        outcomes=outcomes,
    )


def build_application(
    config_dir: Path | None = None,
    app_env: str | None = None,
    settings: Settings | None = None,
    database: Path | None = None,
) -> Application:
    """Read configuration, validate it, wire it. Raises ConfigError and starts nothing.

    Logging is configured here, with the loaded secrets handed to the redaction processor
    (I12). It has to happen before anything else can log, and this is the only place that
    knows what the secrets are.
    """
    directory = DEFAULT_CONFIG_DIR if config_dir is None else config_dir
    loaded = Settings() if settings is None else settings
    env = loaded.app_env if app_env is None else app_env

    configure_logging(app_env=env, secrets=loaded.secret_values())

    from dispute_agent.modules.evidence.synthetic_shipments.catalogue import set_catalogue_mode

    set_catalogue_mode(loaded.seller_catalogue)

    registry = validate_modules(load_modules_file(directory, loaded.modules_file), app_env=env)
    clock = SystemClock()
    ids = UlidIdGenerator()
    data_dir = database.parent if database else None
    min_related = 3
    if (
        registry.adapter_name("cross_case") == "sql_context"
        and (directory / "policy.yaml").is_file()
    ):
        from dispute_agent.infra.policy import load_policy

        min_related = load_policy(directory).patterns.min_related_cases
    adapters = build_adapters(
        registry,
        clock=clock,
        ids=ids,
        data_dir=data_dir,
        database=database,
        min_related_cases=min_related,
        settings=loaded,
    )
    runtime = (
        _build_runtime(directory, database, loaded, clock, ids, adapters, registry)
        if database
        else None
    )
    return Application(
        registry=registry,
        adapters=adapters,
        app_env=env,
        settings=loaded,
        clock=clock,
        ids=ids,
        runtime=runtime,
    )


def create_app(
    config_dir: Path | None = None,
    app_env: str | None = None,
    database: Path | None = None,
) -> FastAPI:
    """The app factory. `make run-api` calls this; a test calls it with its own config_dir.

    Taking the directory as an argument rather than reading an environment variable is what
    lets a test run two differently-configured apps in one process without touching os.environ
    and without the order of tests mattering.
    """
    application = build_application(
        config_dir=config_dir, app_env=app_env, database=database or _default_database()
    )
    app = FastAPI(
        title="Weight dispute resolution agent",
        version="0.1.0",
        lifespan=_runner_lifespan(application),
    )
    app.state.application = application
    app.include_router(build_router(application.registry, application.runtime))
    return app


#: Seconds between runner ticks (config.md section 8: runner.tick_seconds).
TICK_SECONDS = 5.0
#: Consecutive failed ticks after which the runner is reported stalled (about a minute).
STALLED_AFTER = 12


def tick_once(runner: Any, failures: int) -> int:
    """One tick; returns the count of consecutive failures (0 after a good tick).

    A tick that raises is logged by exception type (never its text, I12) and counted: a
    runner that keeps failing fires no timer and advances no case, so it must be loud
    (Phase 6 safety review, MED-1) rather than silently retried forever.
    """
    import structlog

    log = structlog.get_logger(__name__)
    try:
        runner.tick()
    except Exception as failed:
        failures += 1
        log.error("runner_tick_failed", error=type(failed).__name__, consecutive=failures)
        if failures == STALLED_AFTER:
            log.critical("runner_stalled", consecutive=failures)
        return failures
    return 0


def _runner_lifespan(application: Application) -> Any:
    """Start-up recovery, then a tick every few seconds, for as long as the app runs.

    orchestrator.md sections 6 and 7: timers are rows, so this loop is what makes them fire;
    recovery runs first, before the first tick. Off under `APP_ENV=test`, where a test calls
    `tick()` itself with a fake clock and a background loop would race it.
    """
    import asyncio
    import contextlib

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runtime = application.runtime
        if runtime is None or application.app_env == "test":
            yield
            return
        await asyncio.to_thread(runtime.runner.recover)
        stop = asyncio.Event()

        async def loop() -> None:
            failures = 0
            while not stop.is_set():
                failures = await asyncio.to_thread(tick_once, runtime.runner, failures)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)

        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            stop.set()
            await task

    return lifespan


def _default_database() -> Path | None:
    """`data/cases.sqlite3` if the migration has been run, else nothing.

    An app with no database still starts and still answers `/healthz`, which is what makes
    "is my configuration right?" checkable before any storage exists.
    """
    path = Path("data") / "cases.sqlite3"
    return path if path.is_file() else None


def _build_runtime(
    config_dir: Path,
    database: Path,
    settings: Settings,
    clock: Clock,
    ids: IdGenerator,
    adapters: Adapters,
    registry: Registry,
) -> Runtime:
    """Wire storage, intake, the whole line and the runner. The only place this is assembled.

    The same `Line` the scenario suite and the demo use (api/line.py), so the running app and
    the tests cannot drift apart. Modules switched off are switched off here too: the line
    gives a disabled source or reasoner, and the case goes to a person naming the module (I6).
    """
    from datetime import timedelta

    from dispute_agent.api.line import Line
    from dispute_agent.api.runner import Runner
    from dispute_agent.infra.policy import load_policy, pattern_call_limit, with_pattern_budget
    from dispute_agent.infra.sqlite.control_flags import SqliteKillSwitch
    from dispute_agent.infra.sqlite.engine import create_sqlite_engine, verify_pragmas
    from dispute_agent.infra.sqlite.unit_of_work import unit_of_work_factory
    from dispute_agent.kernel.domain.enums import ActionType
    from dispute_agent.kernel.orchestrator.intake import Intake
    from dispute_agent.modules.email.write_port import MessageWritePort
    from dispute_agent.modules.ledger.write_port import CreditWritePort
    from dispute_agent.modules.ticketing.write_port import IssueWritePort
    from dispute_agent.packs.weight_dispute.pack import WeightDisputePack

    engine = create_sqlite_engine(database)
    verify_pragmas(engine)

    # One source for the allowlist. It used to be read twice - intake from the environment,
    # R06 from a PolicyConfig nobody loaded - and the two could disagree (safety review,
    # finding 3). The addresses come from TEST_SELLER_EMAIL so a checked-in file can never
    # name a mailbox (I11), and are merged into the policy here.
    from_env = tuple(settings.test_seller_email.split(",")) if settings.test_seller_email else ()
    policy = load_policy(config_dir, allowed_recipients=from_env)
    cross_case_on = registry.adapter_name("cross_case") == "sql_context"
    policy = with_pattern_budget(
        policy, cross_case_on=cross_case_on, limit=pattern_call_limit(config_dir)
    )

    intake = Intake(
        allowed_recipients=tuple(policy.messages.allowed_recipients),
        reopen_window=timedelta(days=policy.timers.reopen_window_days),
    )

    def ports(case: Any, action_type: ActionType) -> Any:
        if action_type is ActionType.SEND_MESSAGE:
            return MessageWritePort(adapters.email, case.id)
        if action_type is ActionType.UPSERT_ISSUE:
            project = getattr(adapters.ticketing, "project_key", "WD")
            return IssueWritePort(adapters.ticketing, case.id, project)
        return CreditWritePort(adapters.ledger, case.id)

    modules = {m.name: m.enabled for m in registry.all()}
    image_check = build_image_check(
        registry, settings, policy, clock, ids, database.parent / "photos", adapters.tracer
    )
    tools = build_toolbox(
        adapters,
        engine,
        evidence_on=modules.get("evidence", False),
        cross_case_on=cross_case_on,
        image_check=image_check if modules.get("image_check") else {},
        added=database.parent / ADDED_SHIPMENTS,
    )
    capture = _hhh_capture(registry, settings, database.parent / ONLINE_FILE)
    line = Line(
        pack=WeightDisputePack(),
        policy=policy,
        clock=clock,
        ids=ids,
        ports=ports,
        sources=lambda: {"evidence": adapters.evidence},
        reasoner=_online_judged(
            _runtime_reasoner(
                config_dir,
                settings,
                clock,
                ids,
                adapters,
                registry,
                tools,
                cross_case_on,
                capture=capture,
            ),
            registry,
            database.parent / ONLINE_FILE,
            capture,
        )
        if modules.get("reasoning")
        else None,
        ledger=adapters.ledger if modules.get("ledger") else None,
        modules=modules,
        kill_switch=SqliteKillSwitch(engine, forced=settings.kill_switch),
        # HOOK A: the real provider when cross_case is on; None is exactly no patterns.
        patterns=adapters.patterns if cross_case_on else None,
        interpreter=build_reply_reader(settings, policy, clock, ids, tracer=adapters.tracer),
        **image_check,
    )
    jobs: list[Any] = []
    if cross_case_on:
        from dispute_agent.infra.sqlite.patterns import apply_pattern_schema

        apply_pattern_schema(engine)
        jobs.append(
            build_cross_case_job(
                engine=engine,
                adapters=adapters,
                policy=policy,
                clock=clock,
                ids=ids,
                modules=modules,
                kill_switch=line.kill_switch,
                analyst=_pattern_analyst(
                    registry, modules, settings, policy, clock, ids, adapters.tracer
                ),
            )
        )
    runner = Runner(engine, line, observer=adapters.outcomes, jobs=jobs)
    if isinstance(line.reasoner, JudgedReasoner):
        runner.jobs.append(
            OnlineJudgeJob(
                line.reasoner.store,
                lambda: build_decision_judge(
                    settings,
                    route=registry.adapter_name("model_gateway"),
                    cap_usd=ONLINE_CAP_USD,
                    log_path=database.parent / JUDGE_LOG,
                ),
            )
        )
    if capture is not None:
        from dispute_agent.api.hhh_eval import HHHJudgeJob, records_for

        switch = line.reasoner.store if isinstance(line.reasoner, JudgedReasoner) else None

        def records(proposal_id: str) -> Any:
            with engine.connect() as conn:
                return records_for(conn, proposal_id)

        runner.jobs.append(
            HHHJudgeJob(
                capture.store,
                # The same switch as the decision judge: off by default, not offered on screen.
                is_on=switch.is_on if switch else lambda: False,
                build_judge=lambda: build_hhh_judge(
                    settings,
                    route=registry.adapter_name("model_gateway"),
                    cap_usd=ONLINE_CAP_USD,
                    log_path=database.parent / JUDGE_LOG,
                ),
                records=records,
                switch_off=(lambda: switch.set_on(False)) if switch else (lambda: None),
            )
        )
    if modules.get("ticketing") and registry.adapter_name("ticketing") != "disabled":
        # Card P3-07: the hub answers on the agent's own Jira issue; the job reads it into
        # the case, and the evidence source hands it to that case's next round.
        from dispute_agent.api.hub_findings import (
            HubFindingsJob,
            answers_for,
            case_for_issue,
            waiting_on_hub,
        )

        hub = HubFindingsJob(
            fetch=adapters.ticketing.fetch_findings,
            submit=runner.submit,
            case_for=case_for_issue(engine),
            waiting=waiting_on_hub(engine),
        )
        runner.jobs.append(hub)
        if hasattr(adapters.evidence, "received"):
            adapters.evidence.received = answers_for(hub)
    email_adapter = registry.adapter_name("email")
    if modules.get("email") and email_adapter != "disabled":
        # ADR 0053: the seller's reply, read from the mailbox into the case.
        from dispute_agent.api.seller_replies import SellerRepliesJob

        runner.jobs.append(
            SellerRepliesJob(
                fetch=adapters.email.fetch_replies,
                submit=runner.submit,
                # The catalogued source for the mailbox (events-catalog.md section 2).
                source="gmail" if email_adapter == "gmail_api" else "outlook",
            )
        )
    return Runtime(unit_of_work_factory(engine), intake, line, runner, clock, ids, tools=tools)


def build_toolbox(
    adapters: Adapters,
    engine: Any,
    *,
    evidence_on: bool,
    cross_case_on: bool,
    image_check: dict[str, Any],
    added: Path | None = None,
) -> Toolbox:
    """The investigation tools, one per capability, from the modules that are on (ADR 0071).

    Each tool lives in the module that owns its data; this is the only place they meet, so
    modules stay independent. A module that is off contributes no tool.
    """
    from dispute_agent.kernel.orchestrator.toolbox import Toolbox
    from dispute_agent.modules.reasoning.policy_tool import PolicyLookupTool

    tools: list[Any] = [PolicyLookupTool()]
    if evidence_on:
        from dispute_agent.modules.evidence.synthetic_shipments.records import (
            CatalogueRecords,
            added_records,
        )
        from dispute_agent.modules.evidence.synthetic_shipments.tools import (
            PastShipmentsTool,
            ScannerStatisticsTool,
        )

        # Console-added shipments can be "this parcel", never history (ADR 0072).
        records = CatalogueRecords(added_records(added) if added else None)
        tools += [PastShipmentsTool(records), ScannerStatisticsTool(records)]
    if cross_case_on:
        from dispute_agent.modules.cross_case.sql_context.repository import PatternRepository
        from dispute_agent.modules.cross_case.sql_context.tools import PastDisputesTool

        tools.append(PastDisputesTool(PatternRepository(engine), shipment_keys(adapters.evidence)))
    if image_check:
        from dispute_agent.modules.image_check.tool import ParcelImageTool
        from dispute_agent.packs.weight_dispute.photo import size_facts

        tools.append(
            ParcelImageTool(image_check["image_checker"], image_check["photos"], size_facts)
        )
    return Toolbox(tools)


def build_image_check(
    registry: Registry,
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    added_photos: Path | None = None,
    tracer: Tracer | None = None,
) -> dict[str, Any]:
    """The image check and the photos it reads (ADR 0049), or nothing when it is off.

    `foundry_vision` builds its own guarded `foundry_openai` gateway, so every photo it reads
    is logged and counted against the same spending caps as every other model call (I14).
    `added_photos` holds the photos uploaded with shipments added on the console (ADR 0056).
    """
    adapter = registry.adapter_name("image_check")
    if adapter == "disabled":
        return {}
    from dispute_agent.modules.evidence.synthetic_shipments.photos import PhotoFolder

    photos = PhotoFolder(added=added_photos)

    if adapter == "recorded":
        from dispute_agent.modules.image_check.recorded import RecordedImageChecker

        answers = RECORDED_IMAGE_ANSWERS
        loaded = json.loads(answers.read_text(encoding="utf-8")) if answers.is_file() else {}
        return {"image_checker": RecordedImageChecker(loaded), "photos": photos}
    if adapter == "foundry_vision":
        from dispute_agent.modules.image_check.vision import VisionImageChecker
        from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

        gateway = build_model_gateway(
            "foundry_openai", settings=settings, policy=policy, clock=clock, ids=ids, tracer=tracer
        )
        prompts = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
        return {"image_checker": VisionImageChecker(gateway, prompts), "photos": photos}
    raise _not_built("image_check", adapter)


# -- the model path (Phase 4P, ADR 0029) ------------------------------------------------------

#: Anchored to the project folder, not the working directory: run from anywhere else, a
#: relative `data/` would be a fresh, empty call log, and the spending cap would read $0.
PROMPTS_DIR = PROJECT_ROOT / "prompts"
FOUNDRY_LOCK = PROJECT_ROOT / "config" / "foundry_agents.lock.json"
PRICING = PROJECT_ROOT / "config" / "pricing.yaml"
MODEL_CALL_LOG = PROJECT_ROOT / "data" / "model_calls.sqlite3"
#: Names the signed-in account and tenant; no token (tokens are in the encrypted cache).
FOUNDRY_AUTH_RECORD = PROJECT_ROOT / "data" / "foundry_auth_record.json"


def _online_judged(
    reasoner: Reasoner, registry: Registry, store: Path, capture: Any = None
) -> Reasoner:
    """The AI investigator, recording its decisions for online evaluation (ADR 0066) while the
    Evals screen's switch is on, and every execution for HHH evaluation (ADR 0082). The rules
    reasoner has nothing to judge, so it is left alone."""
    if registry.adapter_name("reasoning") != "llm":
        return reasoner
    from dispute_agent.modules.reasoning.llm.judge import evidence_lines

    return JudgedReasoner(reasoner, OnlineEvals(store), evidence_lines, capture=capture)


def _hhh_capture(registry: Registry, settings: Settings, store: Path) -> Any:
    """HHH capture of the live investigator (ADR 0082), or None when the rules decide."""
    if registry.adapter_name("reasoning") != "llm":
        return None
    from dispute_agent.api.hhh_eval import LiveCapture, OnlineHHH

    return LiveCapture(
        OnlineHHH(store), sample_rate=settings.hhh_online_sample_rate, log=investigation_log()
    )


def _runtime_reasoner(
    config_dir: Path,
    settings: Settings,
    clock: Clock,
    ids: IdGenerator,
    adapters: Adapters,
    registry: Registry,
    tools: Toolbox | None = None,
    cross_case_on: bool = False,
    *,
    capture: Any = None,
) -> Reasoner:
    """The configured reasoner; for `llm`, the guarded model route and the AI investigator.
    `capture` (ADR 0082) watches the guarded gateway's investigator calls and the turn log."""
    if registry.adapter_name("reasoning") != "llm":
        return adapters.reasoner
    from dispute_agent.infra.policy import pattern_call_limit

    policy = gateway_policy(
        build_model_policy(config_dir, settings),
        settings.reasoning_engine,
        cross_case_on=cross_case_on,
        pattern_limit=pattern_call_limit(config_dir),
    )
    gateway = build_model_gateway(
        registry.adapter_name("model_gateway"),
        settings=settings,
        policy=policy,
        clock=clock,
        ids=ids,
        tracer=adapters.tracer,
    )
    if capture is not None:
        gateway = capture.watch(gateway)  # still the guarded gateway inside
    return build_llm_reasoner(
        gateway,
        settings=settings,
        policy=policy,
        clock=clock,
        ids=ids,
        tools=tools,
        record=capture.turn if capture is not None else None,
    )


def build_model_policy(config_dir: Path, settings: Settings) -> PolicyConfig:
    """policy.yaml with the environment's spending settings applied (config.md section 7)."""
    from dispute_agent.infra.policy import load_policy, with_llm_overrides

    return with_llm_overrides(
        load_policy(config_dir),
        credit_expires_on=settings.azure_credit_expires_on,
        allow_paid_usage=settings.llm_allow_paid_usage,
        spend_cap_usd=settings.llm_primary_spend_cap_usd,
        secondary_cap_usd=settings.llm_secondary_spend_cap_usd,
    )


def build_model_gateway(
    adapter: str,
    *,
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    fake_answer: Callable[[ModelRequest], str | dict[str, object]] | None = None,
    log_path: Path = MODEL_CALL_LOG,
    secondary: str | None = None,
    tracer: Tracer | None = None,
) -> ModelGateway:
    """The one guarded path to a model (I14, ADR 0017): the chosen route, inside the guard.

    No reasoner ever receives an unguarded gateway: this function has no other return.
    """
    from dispute_agent.infra.sqlite.model_call_log import open_model_call_log
    from dispute_agent.kernel.gateway.budgeted import BudgetedModelGateway

    money = policy.llm_primary
    if adapter == "fake":
        from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway

        primary: ModelGateway = FakeModelGateway(responder=fake_answer)
        route = "fake"
    elif adapter == "foundry_agent_service":
        primary = build_foundry_gateway(settings, policy)
        route = "foundry_agent_service"
    elif adapter == "foundry_openai":
        primary = build_foundry_openai_gateway(settings, policy)
        route = "foundry_openai"
    elif adapter == "anthropic_direct":
        from dispute_agent.kernel.policy.config import LlmPrimaryConfig
        from dispute_agent.modules.model_gateway.anthropic_direct.gateway import ROUTE

        primary = build_haiku_gateway(settings, policy)
        route = ROUTE
        # Haiku is real money from the first call: held to the Haiku route's own cap, as the
        # reply reader is, and paid usage is on by choosing it (ADR 0059).
        money = LlmPrimaryConfig(
            spend_cap_usd=policy.llm_secondary.spend_cap_usd, allow_paid_usage=True
        )
    else:
        raise _not_built("model_gateway", adapter)

    second: ModelGateway | None = None
    if secondary == "anthropic_direct":
        second = build_haiku_gateway(settings, policy)
    elif secondary is not None:
        raise ConfigError(f"the only failover route is anthropic_direct, not {secondary!r} (F01)")

    log_path.parent.mkdir(parents=True, exist_ok=True)
    return BudgetedModelGateway(
        primary=primary,
        route=route,
        ledger=open_model_call_log(log_path),
        limits=policy.llm,
        money=money,
        clock=clock,
        ids=ids,
        secondary=second,
        secondary_cap_usd=policy.llm_secondary.spend_cap_usd,
        tracer=tracer,
    )


def build_reply_reader(
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    *,
    log_path: Path = MODEL_CALL_LOG,
    tracer: Tracer | None = None,
) -> ReplyInterpreter | None:
    """The model that reads a seller's emailed reply on the running app (ADR 0054), or None.

    None unless REPLY_READER names a route, so nothing is ever spent by default. The reader
    is the project's own `seller_reply_interpreter` prompt, behind the same spending guard
    as every model call (I14, ADR 0017). Haiku is real money from the first call, so its
    budget is the Haiku route's own cap and paid usage is on by choosing it.
    """
    if settings.reply_reader is None:
        return None
    from dispute_agent.infra.sqlite.model_call_log import open_model_call_log
    from dispute_agent.kernel.gateway.budgeted import BudgetedModelGateway
    from dispute_agent.kernel.policy.config import LlmPrimaryConfig
    from dispute_agent.modules.model_gateway.anthropic_direct.gateway import ROUTE
    from dispute_agent.modules.reasoning.llm.interpreter import LlmReplyInterpreter
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    log_path.parent.mkdir(parents=True, exist_ok=True)
    gateway = BudgetedModelGateway(
        primary=build_haiku_gateway(settings, policy),
        route=ROUTE,
        ledger=open_model_call_log(log_path),
        limits=policy.llm,
        money=LlmPrimaryConfig(
            spend_cap_usd=policy.llm_secondary.spend_cap_usd, allow_paid_usage=True
        ),
        clock=clock,
        ids=ids,
        tracer=tracer,
    )
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
    return LlmReplyInterpreter(prompts=registry, gateway=gateway)


def build_haiku_gateway(settings: Settings, policy: PolicyConfig) -> ModelGateway:
    """The secondary: Haiku only, the one provider API key, read by the settings loader."""
    from dispute_agent.modules.model_gateway.anthropic_direct.gateway import (
        ROUTE,
        AnthropicDirectGateway,
    )
    from dispute_agent.modules.model_gateway.foundry_agent_service.pricing import load_price

    model = settings.anthropic_model_haiku
    return AnthropicDirectGateway.build(
        model=model,
        api_key=settings.anthropic_api_key,
        price=load_price(PRICING, ROUTE, model or ""),
        timeout_s=policy.llm.call_timeout_s,
    )


def foundry_credential(settings: Settings) -> Any:
    """The Foundry sign-in (I14: Entra ID only). An app registration when its id and secret
    are set - the live site (ADR 0049) - otherwise the owner's interactive sign-in."""
    from dispute_agent.modules.model_gateway.foundry_agent_service.signin import (
        app_credential,
        runtime_credential,
    )

    secret = settings.foundry_client_secret
    if settings.foundry_client_id and secret is not None:
        return app_credential(
            settings.azure_tenant_id, settings.foundry_client_id, secret.get_secret_value()
        )
    return runtime_credential(settings.azure_tenant_id, FOUNDRY_AUTH_RECORD)


def build_foundry_openai_gateway(settings: Settings, policy: PolicyConfig) -> ModelGateway:
    from dispute_agent.modules.model_gateway.foundry_agent_service.pricing import load_price
    from dispute_agent.modules.model_gateway.foundry_openai.gateway import (
        FoundryOpenAiGateway,
    )

    if not settings.foundry_project_endpoint or not settings.foundry_model_deployment:
        raise ConfigError("FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_DEPLOYMENT must be set")
    return FoundryOpenAiGateway.build(
        endpoint=settings.foundry_project_endpoint,
        deployment=settings.foundry_model_deployment,
        credential=foundry_credential(settings),
        # Same deployment, same price row as the agent route.
        price=load_price(PRICING, "foundry_agent_service", settings.foundry_model_deployment),
        timeout_s=policy.llm.call_timeout_s,
    )


def build_foundry_gateway(settings: Settings, policy: PolicyConfig) -> ModelGateway:
    """Fails fast, naming what is missing, rather than at the first case (CLAUDE.md 6)."""
    from dispute_agent.modules.model_gateway.foundry_agent_service.client import (
        AzureAgentServiceClient,
    )
    from dispute_agent.modules.model_gateway.foundry_agent_service.gateway import (
        ROUTE,
        FoundryAgentServiceGateway,
    )
    from dispute_agent.modules.model_gateway.foundry_agent_service.lock import read_lock
    from dispute_agent.modules.model_gateway.foundry_agent_service.pricing import load_price

    if not settings.foundry_project_endpoint or not settings.foundry_model_deployment:
        raise ConfigError(
            "FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_DEPLOYMENT must be set in .env "
            "(docs/SETUP_FOUNDRY.md)"
        )
    if policy.llm_primary.credit_expires_on is None and not policy.llm_primary.allow_paid_usage:
        raise ConfigError(
            "AZURE_CREDIT_EXPIRES_ON must be set for the Foundry route, so calls stop when "
            "the free credit ends (D18)"
        )
    from dispute_agent.modules.model_gateway.foundry_agent_service.signin import (
        check_tenant,
    )

    check_tenant(settings.azure_tenant_id)
    if not FOUNDRY_AUTH_RECORD.is_file():
        raise ConfigError("not signed in to Foundry yet; run `make foundry-login`")
    return FoundryAgentServiceGateway(
        client=AzureAgentServiceClient(
            settings.foundry_project_endpoint,
            timeout_s=policy.llm.call_timeout_s,
            credential=foundry_credential(settings),
        ),
        lock=read_lock(FOUNDRY_LOCK),
        price=load_price(PRICING, ROUTE, settings.foundry_model_deployment),
    )


def build_scenario_models(
    answer: Callable[[ModelRequest], str | dict[str, object]],
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    engine: str | None = None,
) -> ScenarioModels:
    """The scenario suite's model path: recorded answers behind the real spending guard.

    Built here because this is the only file allowed to construct a route to a model
    (tests/architecture/test_guarded_model_path.py). `answer` is the scripted model; a fault
    it names ("unavailable") on the primary makes a second, healthy fake the failover route,
    so F01 is exercised for real (S23a).
    """
    import tempfile

    from dispute_agent.infra.sqlite.model_call_log import open_model_call_log
    from dispute_agent.kernel.gateway.budgeted import BudgetedModelGateway
    from dispute_agent.modules.model_gateway.fake.gateway import FakeModelGateway
    from dispute_agent.modules.reasoning.llm.interpreter import LlmReplyInterpreter
    from dispute_agent.modules.reasoning.llm.reasoner import LlmReasoner
    from dispute_agent.modules.reasoning.llm.two_pass import TwoPassReasoner
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    down = getattr(answer, "fault", None) == "unavailable"
    primary = FakeModelGateway(responder=(lambda _req: "unavailable") if down else answer)
    secondary = FakeModelGateway(responder=answer) if down else None
    log = Path(tempfile.mkdtemp(prefix="scenario-calls-")) / "calls.sqlite3"
    gateway = BudgetedModelGateway(
        primary=primary,
        route="fake",
        ledger=open_model_call_log(log),
        limits=gateway_policy(policy, engine).llm,
        money=policy.llm_primary,
        clock=clock,
        ids=ids,
        secondary=secondary,
        secondary_cap_usd=policy.llm_secondary.spend_cap_usd,
    )
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=True)
    from dispute_agent.api.scenario_runner import ScenarioModels

    return ScenarioModels(
        gateway=gateway,
        # Always behind the anchoring control (ADR 0025): one pass when a briefing has no
        # patterns, two when it has (safety review, Phase 7, MED-1).
        reasoner=TwoPassReasoner(
            _engine(LlmReasoner(prompts=registry, gateway=gateway, ids=ids, clock=clock))
        ),
        interpreter=LlmReplyInterpreter(prompts=registry, gateway=gateway),
        secondary=secondary,
    )


def build_haiku_eval_models(
    settings: Settings,
    *,
    cap_usd: Decimal,
    log_dir: Path,
    engine: str = "agent",
    tools: Toolbox | None = None,
    record: Callable[[Any], None] | None = None,
) -> Callable[[Any, PolicyConfig, Clock, IdGenerator], ScenarioModels]:
    """Decision Quality's paid decider (ADR 0064): Claude Haiku on the active investigator
    prompt and the real reply reader, behind the spending guard.

    Each replayed point gets its own call log in `log_dir`, and its route's cap is what is left
    of the run's budget across all of them, so the guard refuses the call that would cross the
    run's cap - the cap is code's, not a promise. One log per point because every replay's
    world restarts its fake case ids: in one shared log, the per-case call limit counted every
    point as the same case and refused all calls after the sixth (paid run, 2026-11-25).
    """
    from dispute_agent.api.scenario_runner import ScenarioModels
    from dispute_agent.modules.reasoning.llm.interpreter import LlmReplyInterpreter
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    def factory(
        _answer: Any, policy: PolicyConfig, clock: Clock, ids: IdGenerator
    ) -> ScenarioModels:
        from decimal import Decimal

        from dispute_agent.infra.ids import UlidIdGenerator
        from dispute_agent.infra.sqlite.model_call_log import open_model_call_log

        earlier = sorted(log_dir.glob("calls-*.sqlite3"))
        spent = sum(
            (open_model_call_log(p).spend_usd("anthropic_direct") for p in earlier), Decimal(0)
        )
        left = max(cap_usd - spent, Decimal("0.000001"))  # nothing left: the guard refuses
        log_path = log_dir / f"calls-{len(earlier):03d}.sqlite3"
        capped = policy.model_copy(
            update={
                "llm_secondary": policy.llm_secondary.model_copy(update={"spend_cap_usd": left})
            }
        )

        capped = gateway_policy(capped, engine)
        gateway = build_model_gateway(
            "anthropic_direct",
            settings=settings,
            policy=capped,
            clock=clock,
            # Real ids: every replay's world restarts its fake ids at 0, and in one shared log
            # call ids collided on the second point (paid run, 2026-11-25: the call was made
            # and billed, then its record was refused).
            ids=UlidIdGenerator(),
            log_path=log_path,
        )
        # The arms of ADR 0072's comparison: "agent" (today's workflow), "enriched" and
        # "investigator" (prompt v4, inactive until this comparison clears it).
        trial = engine in ("investigator", "enriched", "plain", "agent_v5") or bool(
            investigator_version(engine)
        )
        reasoner = build_llm_reasoner(
            gateway,
            settings=settings.model_copy(
                update={"reasoning_engine": engine, "prompts_allow_inactive": trial}
            ),
            policy=capped,
            clock=clock,
            ids=ids,
            tools=tools,
            record=record,
        )
        registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=False)
        return ScenarioModels(
            gateway=gateway,
            reasoner=reasoner,
            interpreter=LlmReplyInterpreter(prompts=registry, gateway=gateway),
        )

    return factory


def build_decision_judge(
    settings: Settings, *, route: str, cap_usd: Decimal, log_path: Path
) -> Any:
    """The decision judge (ADR 0064) on `route`, behind the spending guard, with its own log.

    Its prompt is loaded with allow_inactive: it runs from the evaluation script, and on live
    decisions only while the Evals screen's online switch is on (ADR 0066). Its calls carry no
    case id, so the per-case call limit does not apply; the cap does.
    """
    from dispute_agent.infra.clock import SystemClock
    from dispute_agent.infra.ids import UlidIdGenerator
    from dispute_agent.modules.reasoning.llm.judge import DecisionJudge
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    policy = build_model_policy(DEFAULT_CONFIG_DIR, settings)
    capped = policy.model_copy(
        update={
            "llm_primary": policy.llm_primary.model_copy(update={"spend_cap_usd": cap_usd}),
            "llm_secondary": policy.llm_secondary.model_copy(update={"spend_cap_usd": cap_usd}),
        }
    )
    gateway = build_model_gateway(
        route,
        settings=settings,
        policy=capped,
        clock=SystemClock(),
        ids=UlidIdGenerator(),
        log_path=log_path,
    )
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=True)
    return DecisionJudge(prompts=registry, gateway=gateway)


def build_hhh_judge(
    settings: Settings,
    *,
    route: str,
    cap_usd: Decimal,
    log_path: Path,
    fake_answer: Callable[[ModelRequest], str | dict[str, object]] | None = None,
    version: str | None = None,
    hard_cap: bool = False,
) -> Any:
    """The HHH judge (ADR 0082) on `route`, behind the spending guard and `cap_usd`, with its
    own call log. Built only by the calibration script (--yes-paid and a cap) or the online job
    while the Evals switch is on; `route="fake"` with `fake_answer` is the free, scripted judge.
    `hard_cap`: `cap_usd` is also enforced per provider request, worst cases reserved
    (anthropic_direct only; ADR 0082 amendment 2)."""
    from dispute_agent.infra.clock import SystemClock
    from dispute_agent.infra.ids import UlidIdGenerator
    from dispute_agent.modules.reasoning.llm.hhh_judge import VERSION, HHHJudge
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    policy = build_model_policy(DEFAULT_CONFIG_DIR, settings)
    capped = policy.model_copy(
        update={
            "llm_primary": policy.llm_primary.model_copy(update={"spend_cap_usd": cap_usd}),
            "llm_secondary": policy.llm_secondary.model_copy(update={"spend_cap_usd": cap_usd}),
        }
    )
    gateway = build_model_gateway(
        route,
        settings=settings,
        policy=capped,
        clock=SystemClock(),
        ids=UlidIdGenerator(),
        log_path=log_path,
        fake_answer=fake_answer,
    )
    if hard_cap:
        _hard_cap(gateway, cap_usd)
    # allow_inactive: the prompt stays inactive until calibration passes (it is the test).
    return HHHJudge(
        prompts=FilePromptRegistry(PROMPTS_DIR, allow_inactive=True),
        gateway=gateway,
        version=version or VERSION,
    )


def _hard_cap(gateway: Any, cap_usd: Decimal) -> None:
    """Put the provider client of a guarded Anthropic route behind a hard cap, with the SDK's
    own retries off so every request passes the cap. Refused for any other shape: a failover
    route would be a way round it."""
    from dispute_agent.modules.model_gateway.anthropic_direct.gateway import (
        AnthropicDirectGateway,
    )
    from dispute_agent.modules.model_gateway.anthropic_direct.hard_cap import HardCapClient

    primary = getattr(gateway, "primary", None)
    if not isinstance(primary, AnthropicDirectGateway) or getattr(gateway, "secondary", None):
        raise ConfigError("a hard cap needs the anthropic_direct route with no failover route")
    primary.client = HardCapClient(
        client=primary.client.with_options(max_retries=0), price=primary.price, cap_usd=cap_usd
    )


def build_live_models(
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    *,
    route: str = "foundry_agent_service",
    log_path: Path = MODEL_CALL_LOG,
) -> ScenarioModels:
    """A real model behind the spending guard, for live evals and the red-team run: the Foundry
    agent by default, or Claude Haiku with `route="anthropic_direct"` (ADR 0059).

    Reasoner and reply interpreter share the one guarded gateway, so every call counts against
    the same per-case and lifetime caps (ADR 0017) and lands in the same call log.
    """
    from dispute_agent.api.scenario_runner import ScenarioModels
    from dispute_agent.modules.reasoning.llm.interpreter import LlmReplyInterpreter
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    policy = gateway_policy(policy, settings.reasoning_engine)
    gateway = build_model_gateway(
        route, settings=settings, policy=policy, clock=clock, ids=ids, log_path=log_path
    )
    reasoner = build_llm_reasoner(gateway, settings=settings, policy=policy, clock=clock, ids=ids)
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
    return ScenarioModels(
        gateway=gateway,
        reasoner=reasoner,
        interpreter=LlmReplyInterpreter(prompts=registry, gateway=gateway),
    )


#: The analyst summarises up to 12 cases into 2-4 hypotheses; at 4,000 the reasoning model
#: still ran out mid-answer on the larger clusters (second live run).
ANALYST_OUTPUT_TOKENS = 8000


def build_pattern_analyst(
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    *,
    route: str = "foundry_openai",
    tracer: Tracer | None = None,
) -> Any:
    """The pattern analyst behind the spending guard (P7-04, I14).

    `foundry_openai` calls the same gpt-5-mini deployment directly, so no Foundry agent has to
    exist for this prompt (creating one is the owner's step, `make agents-sync`). Inactive
    prompts load only when PROMPTS_ALLOW_INACTIVE is set - the eval run, not the app.
    """
    from dispute_agent.modules.cross_case.analyzer.hypotheses import PatternAnalyst
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    gateway = build_model_gateway(
        route, settings=settings, policy=policy, clock=clock, ids=ids, tracer=tracer
    )
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
    # The policy's output budget, not the prompt's 1,200: a reasoning model spends most of
    # the budget thinking, and 1,200 cut every answer off mid-JSON (first live run, 0 of 6).
    return PatternAnalyst(
        registry,
        gateway,
        max_output_tokens=max(policy.llm.max_output_tokens, ANALYST_OUTPUT_TOKENS),
    )


#: Lifetime spend cap for the case explainer (ADR 0039), inside the owner's USD 0.50 approval.
EXPLAINER_CAP_USD = "0.25"
EXPLAINER_PROMPT = "v2"  # brief and structured for the Review chat (ADR 0058); v1 kept for replay
EXPLAINER_USAGE_LOG = PROJECT_ROOT / "data" / "explainer_usage.jsonl"


def private_nltk_data() -> None:
    """Give LlamaIndex's NLTK word lists a folder only this process's user can write.

    NLTK (3.10+) refuses to read data from a folder another account can write to. On
    Streamlit Cloud the copy bundled inside site-packages is group-writable, so building
    the index failed and the Review screen's assistant could never answer (ADR 0058).
    The bundled lists are copied, once per process, into a fresh `mkdtemp` folder (mode
    0700): no download, and NLTK's safety check stays on.
    """
    import importlib.util
    import os
    import shutil
    import tempfile

    spec = importlib.util.find_spec("llama_index.core")
    if os.environ.get("NLTK_DATA") or spec is None or not spec.submodule_search_locations:
        return
    bundled = Path(next(iter(spec.submodule_search_locations))) / "_static" / "nltk_cache"
    if not bundled.is_dir():
        return
    target = Path(tempfile.mkdtemp(prefix="nltk-")) / "data"
    shutil.copytree(bundled, target, ignore=shutil.ignore_patterns("*.zip"))
    for folder, _dirs, files in os.walk(target):
        os.chmod(folder, 0o700)
        for name in files:
            os.chmod(os.path.join(folder, name), 0o600)
    os.environ["NLTK_DATA"] = str(target)


def build_case_explainer(
    settings: Settings, database: Path, *, only_case: str | None = None
) -> Any:
    """The read-only Case Explainer on the Claude Agent SDK (ADR 0039), Haiku only (I14).

    Built here and nowhere else, like every route to a model. Refuses to start without the
    key, with a non-Haiku model, or with an inactive prompt unless PROMPTS_ALLOW_INACTIVE.
    `only_case` pins it to one case, as the Review screen's chat does (ADR 0058).
    """
    from decimal import Decimal

    from dispute_agent.modules.reasoning.explainer.agent import (
        CaseExplainer,
        ExplainerTools,
        UsageLog,
        check_haiku,
    )
    from dispute_agent.modules.reasoning.explainer.policy_index import default_index
    from dispute_agent.modules.reasoning.explainer.reader import CaseReader
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    model = check_haiku(settings.anthropic_model_haiku)
    key = settings.anthropic_api_key
    if key is None:
        raise ConfigError("ANTHROPIC_API_KEY is not set; the case explainer cannot start")
    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
    status = str(
        registry.meta("case_explainer", EXPLAINER_PROMPT).get("status", "inactive")
    ).split()[0]
    if status != "active" and not settings.prompts_allow_inactive:
        raise ConfigError(
            f"prompt case_explainer/{EXPLAINER_PROMPT} is inactive; set PROMPTS_ALLOW_INACTIVE=true only for its check"
        )
    private_nltk_data()
    return CaseExplainer(
        tools=ExplainerTools(
            reader=CaseReader(database), policies=default_index(), only_case=only_case
        ),
        system_prompt=registry.system_text("case_explainer", EXPLAINER_PROMPT),
        model=model,
        api_key=key.get_secret_value(),
        usage=UsageLog(EXPLAINER_USAGE_LOG),
        lifetime_cap_usd=Decimal(EXPLAINER_CAP_USD),
    )


def gateway_policy(
    policy: PolicyConfig,
    engine: str | None = None,
    *,
    cross_case_on: bool = False,
    pattern_limit: int | None = None,
) -> PolicyConfig:
    """The one place a model gateway's per-case limits are decided (audit AUD-01): the pattern
    budget when cross-case analysis is on, then the engine's share. Every builder - the running
    app, the scenario suite, Decision Quality and the investigation evaluation - calls this, so a
    limit can no longer differ between where it is tested and where it runs."""
    if cross_case_on and pattern_limit is not None:
        from dispute_agent.infra.policy import with_pattern_budget

        policy = with_pattern_budget(policy, cross_case_on=True, limit=pattern_limit)
    return engine_policy(policy, engine)


def engine_policy(policy: PolicyConfig, engine: str | None = None) -> PolicyConfig:
    """The graph engine always asks twice per round, so it gets twice the configured cap
    (ADR 0041). The agentic engine keeps the configured cap: it spends turns only when it
    chooses to, and a case whose budget runs out goes to a person (ADR 0042)."""
    import os

    choice = engine or os.environ.get("REASONING_ENGINE", "single")
    # The agent keeps the configured cap (ADR 0042). The investigator may spend up to five tool
    # turns and a decision in one round, so it gets twice the cap, as the graph does (ADR 0072).
    factor = 2 if choice == "graph" or investigator_version(choice) else 1
    if factor == 1:
        return policy
    llm = policy.llm.model_copy(
        update={"max_calls_per_case": policy.llm.max_calls_per_case * factor}
    )
    return policy.model_copy(update={"llm": llm})


def _engine(
    reasoner: Any,
    engine: str | None = None,
    tools: Toolbox | None = None,
    record: Callable[[Any], None] | None = None,
) -> Any:
    """`graph`: the LangGraph two-pass investigator (ADR 0041). `agent`: the agentic investigator
    that chooses its own read-only lookups (ADR 0042). Anything else: the single call."""
    import os

    choice = engine or os.environ.get("REASONING_ENGINE", "single")
    if choice in ("enriched", "plain") or investigator_version(choice):
        from dispute_agent.kernel.orchestrator.toolbox import Toolbox
        from dispute_agent.modules.reasoning.llm.investigator import (
            VERSION as INVESTIGATOR_VERSION,
        )
        from dispute_agent.modules.reasoning.llm.investigator import InvestigatorReasoner

        return InvestigatorReasoner(
            prompts=reasoner.prompts,
            gateway=reasoner.gateway,
            ids=reasoner.ids,
            clock=reasoner.clock,
            # "plain": prompt v4 with no tools at all - the prompt's effect alone (AUD-11).
            toolbox=Toolbox(()) if choice == "plain" or tools is None else tools,
            agentic=bool(investigator_version(choice)),
            record=record or investigation_log(),
            # "investigator_v6", "investigator_v7": the same engine on an earlier prompt, as a
            # comparison baseline (ADR 0076, ADR 0077).
            version=investigator_version(choice) or INVESTIGATOR_VERSION,
        )
    if choice in ("agent", "agent_v5"):
        from dispute_agent.modules.reasoning.llm.agentic import VERSION, AgenticReasoner

        return AgenticReasoner(
            prompts=reasoner.prompts,
            gateway=reasoner.gateway,
            ids=reasoner.ids,
            clock=reasoner.clock,
            # v5: today's workflow with the post-audit guardrails, inactive until evaluated.
            version="v5" if choice == "agent_v5" else VERSION,
        )
    if choice != "graph":
        return reasoner
    from dispute_agent.modules.reasoning.llm.graph import GraphReasoner

    return GraphReasoner(reasoner)


def investigator_version(engine: str | None) -> str | None:
    """The prompt version an investigator arm runs: "investigator" is the current one,
    "investigator_v6" / "investigator_v7" pin an earlier one for comparison. None: not an
    investigator arm that chooses its own look-ups."""
    import re

    from dispute_agent.modules.reasoning.llm.investigator import VERSION as CURRENT

    if engine == "investigator":
        return CURRENT
    pinned = re.fullmatch(r"investigator_(v[0-9]{1,4}(?:\.[0-9]{1,2})?)", engine or "")
    return pinned.group(1) if pinned else None


def build_llm_reasoner(
    gateway: ModelGateway,
    *,
    settings: Settings,
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    tools: Toolbox | None = None,
    record: Callable[[Any], None] | None = None,
) -> Reasoner:
    from dispute_agent.modules.reasoning.llm import agentic, investigator
    from dispute_agent.modules.reasoning.llm.reasoner import PROMPT, VERSION, LlmReasoner
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    registry = FilePromptRegistry(PROMPTS_DIR, allow_inactive=settings.prompts_allow_inactive)
    if settings.reasoning_engine == "agent":  # the prompt the chosen engine will load
        PROMPT, VERSION = agentic.PROMPT, agentic.VERSION  # noqa: N806
    if settings.reasoning_engine == "agent_v5":
        PROMPT, VERSION = agentic.PROMPT, "v5"  # noqa: N806
    if settings.reasoning_engine in ("investigator", "enriched", "plain"):
        PROMPT, VERSION = investigator.PROMPT, investigator.VERSION  # noqa: N806
    pinned = investigator_version(settings.reasoning_engine)
    if pinned:  # an investigator arm, possibly pinned to an earlier prompt (ADR 0076, 0077)
        PROMPT, VERSION = investigator.PROMPT, pinned  # noqa: N806
    status = str(registry.meta(PROMPT, VERSION).get("status", "inactive")).split()[0]
    if status != "active" and not settings.prompts_allow_inactive:
        # Fail at start-up, not on the first case (review, M4).
        raise ConfigError(
            f"prompt {PROMPT}/{VERSION} is {status}: set PROMPTS_ALLOW_INACTIVE=true only to "
            "knowingly test an un-evaluated prompt (docs/SETUP_FOUNDRY.md)"
        )
    reasoner = LlmReasoner(
        prompts=registry,
        gateway=gateway,
        ids=ids,
        clock=clock,
        max_output_tokens=policy.llm.max_output_tokens,
    )
    from dispute_agent.modules.reasoning.llm.two_pass import TwoPassReasoner

    # P7-06, always: with no patterns in the briefing this is the single pass it wraps, so
    # no route can reach a patterned case without the anchoring control (MED-1).
    return TwoPassReasoner(_engine(reasoner, settings.reasoning_engine, tools, record))


def eval_toolbox(checker: Any = None) -> Toolbox:
    """The investigation tools for evaluation replays (ADR 0072): the catalogue, the local
    policy index, past disputes (from the catalogue's corrected and disputed shipments), and the
    photo check when a checker is given. The same tool classes the running app uses."""
    from dispute_agent.kernel.orchestrator.toolbox import Toolbox
    from dispute_agent.modules.cross_case.sql_context.repository import CaseRow
    from dispute_agent.modules.cross_case.sql_context.tools import PastDisputesTool
    from dispute_agent.modules.evidence.synthetic_shipments.library import SyntheticLibrarySource
    from dispute_agent.modules.evidence.synthetic_shipments.photos import PhotoFolder
    from dispute_agent.modules.evidence.synthetic_shipments.records import CatalogueRecords
    from dispute_agent.modules.evidence.synthetic_shipments.tools import (
        PastShipmentsTool,
        ScannerStatisticsTool,
    )
    from dispute_agent.modules.image_check.tool import ParcelImageTool
    from dispute_agent.modules.reasoning.policy_tool import PolicyLookupTool
    from dispute_agent.packs.weight_dispute.photo import size_facts

    records = CatalogueRecords()
    library = SyntheticLibrarySource()

    class CatalogueOutcomes:
        """Past disputes for replays (audit AUD-25): a replay's world holds only its own case,
        so earlier disputes come from the catalogue. Synthetic convention, documented in the
        generator: a shipment whose measurement was "corrected" was a dispute that ended
        credited; "disputed", one that ended upheld. Opened on its measurement date."""

        def recent_outcomes(self, limit: int) -> list[Any]:
            state = {"corrected": "RESOLVED_CREDITED", "disputed": "RESOLVED_UPHELD"}
            rows = [
                (CaseRow(r.ref, r.ref, r.ref, r.seller_id, r.measured_at), state[s], None)
                for r in records.all_history()
                if (s := r.measurement_status) in state
            ]
            return sorted(rows, key=lambda x: x[0].opened_at, reverse=True)[:limit]

    def keys(ref: str) -> dict[str, str]:
        found = records.record(ref)
        if found is None:
            return library.keys_for(ref)  # this parcel: a fixture shipment
        return {"scanner": found.scanner_id, "hub": found.hub_id, "sku": found.sku_id}

    tools: list[Any] = [
        PastShipmentsTool(),
        ScannerStatisticsTool(),
        PastDisputesTool(CatalogueOutcomes(), keys),
        PolicyLookupTool(),
    ]
    if checker is not None:
        tools.append(ParcelImageTool(checker, PhotoFolder(), size_facts))
    return Toolbox(tools)


def build_investigation_models(
    answer: Callable[[ModelRequest], str | dict[str, object]],
    policy: PolicyConfig,
    clock: Clock,
    ids: IdGenerator,
    *,
    engine: str,
    tools: Toolbox,
    record: Callable[[Any], None],
) -> ScenarioModels:
    """The scenario path with the investigation engine as the reasoner (ADR 0072): the same
    guarded fake route as build_scenario_models, so scripted evaluations run through the
    spending guard and the call log exactly as the running app's calls do."""
    import dataclasses

    from dispute_agent.modules.reasoning.llm.investigator import InvestigatorReasoner
    from dispute_agent.modules.reasoning.llm.two_pass import TwoPassReasoner
    from dispute_agent.modules.reasoning.prompt_registry import FilePromptRegistry

    built = build_scenario_models(answer, policy, clock, ids, engine="investigator")
    reasoner = InvestigatorReasoner(
        prompts=FilePromptRegistry(PROMPTS_DIR, allow_inactive=True),
        gateway=built.gateway,
        ids=ids,
        clock=clock,
        toolbox=tools,
        agentic=engine == "investigator",
        record=record,
    )
    return dataclasses.replace(built, reasoner=TwoPassReasoner(reasoner))


#: Every investigation turn, one JSON line (ADR 0072): tokens, cache, latency, cost and tool
#: calls per case. No outside text: tool names and arguments only.
INVESTIGATION_LOG = PROJECT_ROOT / "data" / "investigation_turns.jsonl"


def investigation_log(path: Path = INVESTIGATION_LOG) -> Callable[[Any], None]:
    import dataclasses

    def write(turn: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(dataclasses.asdict(turn), default=str) + "\n")

    return write
