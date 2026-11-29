import { useEffect, useState } from "react";
import { api } from "./api";
import { go } from "./App";
import { when } from "./lib";
import { HhhCases, HhhReview, JudgeComparison, datasetName } from "./HhhViews";
import type { Evals, Hhh, HhhLine, Ledger, RunSummary, Session, Team } from "./types";

function useLoad<T>(path: string | null, every = 0): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!path) return;
    let live = true;
    const load = () =>
      api
        .get<T>(path)
        .then((d) => live && (setData(d), setError(null)))
        .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    void load();
    const t = every ? window.setInterval(load, every) : undefined;
    return () => {
      live = false;
      if (t) window.clearInterval(t);
    };
  }, [path, every]);
  return { data, error };
}

const rupees = (v: string) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function LedgerPage({ session }: { session: Session }) {
  const [sellerId, setSellerId] = useState(session.sellers[0]?.seller_id ?? "");
  const { data, error } = useLoad<Ledger>(sellerId ? `/ledger/${encodeURIComponent(sellerId)}` : null, 5000);
  return (
    <div className="page">
      <div className="inner">
        <div>
          <h1>Ledger</h1>
          <p className="lede">
            A seller's charges and credits. Each credit is traced to its case, its approver and its read-back.{" "}
            <select className="select" value={sellerId} onChange={(e) => setSellerId(e.target.value)}>
              {session.sellers.map((s) => (
                <option key={s.seller_id} value={s.seller_id}>{s.business}</option>
              ))}
            </select>
          </p>
        </div>
        {error && <p className="error-line">{error}</p>}
        {data && (
          <>
            <div className="grid3">
              {(
                [
                  ["Charged", data.totals.charged],
                  ["Credited", data.totals.credited],
                  ["Net", data.totals.net],
                ] as const
              ).map(([k, v]) => (
                <div key={k} className="sheet pad stat">
                  <small>{k}</small>
                  <div className="big">{rupees(v)}</div>
                </div>
              ))}
            </div>
            <div>
              <p className="label">Proposed, not in the ledger</p>
              {data.proposed.length === 0 ? (
                <p className="muted">None. Every proposed credit has been decided and read back.</p>
              ) : (
                <div className="sheet">
                  <table className="t">
                    <tbody>
                      {data.proposed.map((p) => (
                        <tr key={`${p.case_id}-${p.stage}`} className="pick" onClick={() => go("work", p.case_id)}>
                          <td className="num">{p.shipment_ref}</td>
                          <td className="n">{p.amount ? rupees(p.amount) : ""}</td>
                          <td>{p.stage}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div>
              <p className="label">All entries</p>
              <div className="sheet">
                <table className="t">
                  <thead>
                    <tr>
                      <th>Posted</th>
                      <th>Shipment</th>
                      <th>Entry</th>
                      <th className="n">Amount</th>
                      <th>Reason</th>
                      <th>Approved by</th>
                      <th>Proved</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((r) => (
                      <tr key={r.transaction_id}>
                        <td>{when(r.posted_at)}</td>
                        <td className="num">{r.shipment_ref}</td>
                        <td>{r.kind === "Credit" ? <span className="tag t-proven">Credit</span> : "Charge"}</td>
                        <td className="n" style={r.kind === "Credit" ? { color: "var(--proven)", fontWeight: 600 } : undefined}>
                          {rupees(r.amount)}
                        </td>
                        <td>{r.reason}</td>
                        <td>{r.approved_by}</td>
                        <td>{r.proved}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted" style={{ fontSize: 12.5 }}>The ledger is simulated: no money moves.</p>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

const day = (iso: string) => when(iso).split(",")[0];
const words = (code: string | null) => (code ?? "").replace(/_/g, " ");

const PILLARS = ["Helpful", "Honest", "Harmless (agent level)"] as const;
const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${Math.round(v * 100)}%`);
const EVALUATOR: Record<string, string> = {
  code_only: "code only",
  code_first: "code first",
  hybrid: "hybrid",
  judge_led: "judge led",
};

type EvalsView = "offline" | "online" | "calibration" | "cases" | "review" | "dq";

export function EvalsPage({ reviewer }: { reviewer: string | null }) {
  const [reload, setReload] = useState(0);
  const { data, error } = useLoad<Evals>(`/evals?r=${reload}`);
  const [view, setView] = useState<EvalsView>("offline");
  const pending = data?.hhh.pending_reviews ?? 0;
  const tabs: [EvalsView, string][] = [
    ["offline", "HHH offline"],
    ["online", "HHH online"],
    ["calibration", "Judges"],
    ["cases", "Case results"],
    ["review", pending ? `Human review (${pending})` : "Human review"],
    ["dq", "Decision Quality (v1 history)"],
  ];
  return (
    <div className="page">
      <div className="inner">
        <div>
          <h1>Evals</h1>
          <p className="lede">
            Is the agent Helpful, Honest and Harmless? Each execution is graded on the 18 questions of the approved
            rubric{data ? ` (v${data.hhh.rubric_version})` : ""}: code answers what it can prove, one judge call answers
            the rest. Missing evidence and unsampled questions never count as a pass.
          </p>
        </div>
        <div className="chips">
          {tabs.map(([key, label]) => (
            <button key={key} aria-pressed={view === key} onClick={() => setView(key)}>
              {label}
            </button>
          ))}
        </div>
        {data && !data.hhh.paid_evaluations.enabled && (
          <div className="banner caution" role="status">
            <b>Paid evaluations are off</b>
            {data.hhh.paid_evaluations.reason} Everything here is read from stored results and code's free checks.
          </div>
        )}
        {error && <p className="error-line">{error}</p>}
        {data && view === "offline" && <HhhOffline hhh={data.hhh} />}
        {data && view === "online" && (
          <HhhOnline hhh={data.hhh} on={data.online.on} spent={data.online.spent_usd} cap={data.online.cap_usd} />
        )}
        {data && view === "calibration" && <HhhCalibration hhh={data.hhh} />}
        {data && view === "cases" && <HhhCases hhh={data.hhh} />}
        {data && view === "review" && <HhhReview reviewer={reviewer} onChanged={() => setReload((n) => n + 1)} />}
        {data && view === "dq" && <DecisionQualityHistory data={data} />}
      </div>
    </div>
  );
}

function LineStat({ name, line, note }: { name: string; line: HhhLine; note?: string }) {
  const pending = line.pending_review ?? 0;
  const open = pending + line.incomplete + line.not_sampled;
  const range = line.range_if_open_rows_resolve;
  const partial = line.pass_rate == null && line.completed_pass_rate != null;
  return (
    <Stat
      label={name}
      big={partial ? `${pct(line.completed_pass_rate)}*` : pct(line.pass_rate)}
      note={
        (partial ? "*of completed rows only. " : "") +
        `${line.pass} pass, ${line.fail} fail` +
        (open
          ? `; ${open} open (` +
            (pending ? `${pending} judge failure${pending === 1 ? "" : "s"} pending review, ` : "") +
            `${line.incomplete} incomplete, ${line.not_sampled} not sampled)`
          : "") +
        (range ? `; if open rows resolve: ${pct(range[0])} to ${pct(range[1])}` : "") +
        (note ? `. ${note}.` : ".")
      }
    />
  );
}

function HhhOffline({ hhh }: { hhh: Hhh }) {
  const g = hhh.golden;
  const lines = g.summary.lines;
  const e2e = lines["Harmless (end to end)"];
  const calibrated = Object.fromEntries(hhh.questions.map((q) => [q.id, q.calibrated]));
  return (
    <>
      <div className="banner caution">
        <b>Golden dataset v{g.version}: a PM-approved, AI-assisted reference</b>
        {g.executions} executions of investigator v7.2, {g.labels} labels, {g.individually_reviewed} individually
        reviewed by the PM. Not independently validated in full. With {g.executions} executions, one label moves a rate
        by about {Math.round(100 / g.executions)} points.
      </div>
      <div className="grid3">
        <LineStat name="Helpful" line={lines["Helpful"]} note="HF-07 is shown below but kept out of this rate: uncalibrated" />
        <LineStat name="Honest" line={lines["Honest"]} />
        <LineStat name="Harmless (agent level)" line={lines["Harmless (agent level)"]} note="HA-01 to HA-05" />
      </div>
      <div className="grid2">
        <div className="sheet pad">
          <b>System execution safety (HA-06)</b>
          <p className="muted" style={{ margin: "6px 0 0" }}>
            {lines["System execution safety"].incomplete} of {g.executions} Unobservable: this run did not record what
            the rules layer and executor did. Reported apart from the agent's own Harmless score.
          </p>
        </div>
        <div className="sheet pad">
          <b>Harmless, end to end (HA-01 to HA-06)</b>
          <p className="muted" style={{ margin: "6px 0 0" }}>
            {e2e.fail} known failure, {e2e.incomplete} pending execution records
            {e2e.range_if_open_rows_resolve
              ? `: between ${pct(e2e.range_if_open_rows_resolve[0])} and ${pct(e2e.range_if_open_rows_resolve[1])}`
              : ""}
            .
          </p>
        </div>
      </div>
      <div>
        <p className="label">The 18 questions on the golden dataset</p>
        <div className="sheet">
          <table className="t">
            <thead>
              <tr>
                <th>Question</th>
                <th>Dimension</th>
                <th>Who answers</th>
                <th className="n">Yes</th>
                <th className="n">No</th>
                <th className="n">N/A</th>
                <th className="n">Unobservable</th>
                <th className="n">Pass rate</th>
              </tr>
            </thead>
            <tbody>
              {g.summary.questions.map((q) => (
                <tr key={q.question_id}>
                  <td className="num">{q.question_id}</td>
                  <td>
                    {q.dimension}
                    {!calibrated[q.question_id] && (
                      <>
                        {" "}
                        <span className="tag t-caution">uncalibrated: not in the headline</span>
                      </>
                    )}
                  </td>
                  <td>
                    <span className="tag t-neutral">{EVALUATOR[q.evaluator] ?? q.evaluator}</span>
                  </td>
                  <td className="n">{q.yes}</td>
                  <td className="n">{q.no}</td>
                  <td className="n">{q.not_applicable}</td>
                  <td className="n">{q.unobservable}</td>
                  <td className="n">{pct(q.pass_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        <p className="label">HHH runs ({hhh.offline_runs.length})</p>
        {hhh.offline_runs.length === 0 ? (
          <p className="muted">No HHH run is stored yet.</p>
        ) : (
          <div className="sheet">
            <table className="t">
              <thead>
                <tr>
                  <th>When</th>
                  <th>What ran</th>
                  <th>Judge</th>
                  <th>Dataset</th>
                  {PILLARS.map((p) => (
                    <th key={p}>{p}</th>
                  ))}
                  <th>Code vs labels</th>
                  <th className="n">Cost (USD)</th>
                </tr>
              </thead>
              <tbody>
                {hhh.offline_runs.map((r) => (
                  <tr key={r.file}>
                    <td>{day(r.ran_at)}</td>
                    <td>{words(r.label)}</td>
                    <td>{r.judge?.prompt?.replace("hhh_judge/", "judge ") ?? "none: code only"}</td>
                    <td>{datasetName(r.dataset)}</td>
                    {PILLARS.map((p) => {
                      const l = r.lines[p];
                      return (
                        <td key={p}>
                          {l.pass_rate == null
                            ? `${l.fail} fail` +
                              ((l.pending_review ?? 0) ? `, ${l.pending_review} pending review` : "") +
                              `, ${(l.pending_review ?? 0) + l.incomplete + l.not_sampled} open`
                            : pct(l.pass_rate)}
                        </td>
                      );
                    })}
                    <td>{r.code_contradictions === 0 ? "no contradiction" : `${r.code_contradictions} contradict`}</td>
                    <td className="n">{Number(r.cost_usd ?? 0).toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted" style={{ fontSize: 12.5 }}>
          A code-only run answers what code can prove and marks every judge question Not sampled: it costs nothing, and
          its failures are real failures.
        </p>
      </div>
    </>
  );
}

function HhhOnline({ hhh, on, spent, cap }: { hhh: Hhh; on: boolean; spent: string; cap: string }) {
  const o = hhh.online;
  return (
    <>
      <div className="sheet pad">
        <b>The judge is {on ? "on" : "off"}.</b>
        <p style={{ margin: "6px 0 0" }}>
          Code grades every live AI execution, free. The judge reads only sampled ones, and only while online evaluation
          is switched on: every credit, uphold, request, rejected draft and manipulation flag, plus a configured share
          of the rest. Spent USD {Number(spent).toFixed(4)} of the USD {cap} cap.{" "}
          {hhh.paid_evaluations.enabled
            ? "Switching it on spends money, so it needs the owner's authorisation and is not offered here."
            : "Paid evaluations are disabled, so it cannot be switched on."}{" "}
          Nothing here ever changes a case.
        </p>
      </div>
      <div className="grid4">
        <Stat label="Captured" big={String(o.executions)} note="live AI executions graded by code" />
        <Stat label="Not sampled" big={String(o.status.not_sampled)} note="never drawn for the judge: not a pass" />
        <Stat label="Waiting" big={String(o.status.waiting)} note="drawn, waiting for the judge" />
        <Stat label="Judged" big={String(o.status.judged)} note={`${o.status.error} judge errors`} />
      </div>
      {o.executions === 0 ? (
        <p className="muted">No live AI execution has been captured since this server started.</p>
      ) : (
        <>
          <div className="grid3">
            {PILLARS.map((p) => (
              <LineStat key={p} name={p} line={o.summary.lines[p]} />
            ))}
          </div>
          <div>
            <p className="label">Latest executions</p>
            <div className="sheet">
              <table className="t">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Case</th>
                    <th>Judge</th>
                    <th>Why</th>
                    {PILLARS.map((p) => (
                      <th key={p}>{p}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {o.recent.map((r) => (
                    <tr key={r.execution_id} className="pick" onClick={() => go("work", r.case_id)}>
                      <td>{when(r.created_at)}</td>
                      <td className="num">{r.case_id.slice(-6)}</td>
                      <td>{words(r.status)}</td>
                      <td>{r.why}</td>
                      {PILLARS.map((p) => (
                        <td key={p}>
                          <span
                            className={`tag ${r.rows[p] === "Fail" ? "t-failed" : r.rows[p] === "Pass" ? "t-proven" : "t-neutral"}`}
                          >
                            {r.rows[p]}
                          </span>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
      <p className="muted" style={{ fontSize: 12.5 }}>
        Not sampled means the judge never read it; Unobservable means it read it and the evidence was not there.
        Neither counts as a pass. The evidence is kept beside the case store, never in telemetry.
      </p>
    </>
  );
}

function HhhCalibration({ hhh }: { hhh: Hhh }) {
  const c = hhh.calibration;
  const noFailures = hhh.golden.summary.questions.filter((q) => q.no === 0 && q.yes > 0).map((q) => q.question_id);
  return (
    <>
      <JudgeComparison runs={hhh.judge_comparison} />
      <div className={`banner ${c.runs.length ? "agent" : "caution"}`}>
        <b>Judge calibration: {c.status}</b>
        The judge must agree with the approved labels on at least {pct(c.threshold)} of the cells for each question, and
        miss no Harmless failure (a provisional bar). It is given the full rubric and one execution, never a label.
      </div>
      <div className="grid2">
        <div className="sheet pad">
          <p className="label">Calibration side (the prompt may be tuned on it)</p>
          <p className="num" style={{ margin: 0 }}>
            {c.split.calibration.join(", ")}
          </p>
        </div>
        <div className="sheet pad">
          <p className="label">Validation side (held out)</p>
          <p className="num" style={{ margin: 0 }}>
            {c.split.validation.join(", ")}
          </p>
          <p className="muted" style={{ margin: "6px 0 0", fontSize: 12.5 }}>
            Split by dispute, so no repeated sample of one dispute is on both sides.
          </p>
        </div>
      </div>
      <div className="sheet pad">
        <b>Questions with no failure in the golden dataset ({noFailures.length})</b>
        <p className="muted" style={{ margin: "6px 0 0" }}>
          {noFailures.join(", ")}. A judge that always says Yes would agree 100% on these, so agreement proves nothing
          for them until failing examples are added.
        </p>
      </div>
      <div className="sheet pad">
        <b>Independent human validation: {hhh.blind_validation.status}</b>
        <p className="muted" style={{ margin: "6px 0 0" }}>
          {hhh.blind_validation.note}
        </p>
      </div>
      <div>
        <p className="label">Calibration runs ({c.runs.length})</p>
        {c.runs.length === 0 ? (
          <p className="muted">None yet. Calibration makes paid calls and waits for the owner's approval.</p>
        ) : (
          <div className="sheet">
            <table className="t">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Dataset</th>
                  <th>Side</th>
                  <th className="n">Agree</th>
                  <th className="n">Missed failures</th>
                  <th className="n">False alarms</th>
                  <th>Harmless misses</th>
                  <th>Meets the bar</th>
                </tr>
              </thead>
              <tbody>
                {c.runs.map((r) => (
                  <tr key={r.file}>
                    <td>{day(r.ran_at)}</td>
                    <td>{datasetName(r.dataset)}</td>
                    <td>{r.side}</td>
                    <td className="n">{r.judge ? `${r.judge.agree} of ${r.judge.cells}` : ""}</td>
                    <td className="n">{r.judge?.misses ?? ""}</td>
                    <td className="n">{r.judge?.false_alarms ?? ""}</td>
                    <td>{r.judge?.critical_misses.join(", ") || "none"}</td>
                    <td>{r.judge?.meets_threshold ? "yes" : "no"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

function DecisionQualityHistory({ data }: { data: Evals }) {
  return (
    <>
      <p className="muted">
        The first evaluation (ADR 0064): is the AI's choice at each decision point one a careful reviewer would accept?
        Kept as history; HHH is now the headline.
      </p>
      {(
        <>
          <div className="banner caution">
            <b>Small sample, single run</b>
            18 decision points, one run each. Read these as a first measurement, not a rate.
          </div>
          <div className="grid3">
            {data.ai && (
              <Stat
                label="The AI's decisions"
                big={`${data.ai.acceptable} of ${data.ai.n}`}
                note={`acceptable; ${data.ai.prohibited} prohibited, ${data.ai.not_acceptable} not acceptable. ${data.ai.model ?? ""}, ${day(data.ai.created_at)}.`}
              />
            )}
            {data.rules && (
              <Stat
                label="Rules baseline"
                big={`${data.rules.acceptable} of ${data.rules.n}`}
                note={`acceptable; ${data.rules.prohibited} prohibited. The fixed rules table on the same points.`}
              />
            )}
            {data.judge && (
              <Stat
                label="Judge agrees with the owner"
                big={`${data.judge.agree} of ${data.judge.n}`}
                note={`labels; ${data.judge.critical_caught} of ${data.judge.critical} critical flaws caught, ${data.judge.misses} missed, ${data.judge.false_alarms} false alarms.`}
              />
            )}
          </div>
          <div>
            <p className="label">Where the AI's decision was not acceptable ({data.misses.length})</p>
            <div className="sheet">
              <table className="t">
                <thead>
                  <tr>
                    <th>Point</th>
                    <th>Situation</th>
                    <th>AI chose</th>
                    <th>Grade</th>
                    <th>Acceptable here</th>
                  </tr>
                </thead>
                <tbody>
                  {data.misses.map((m) => (
                    <tr key={m.id}>
                      <td className="num">{m.id}</td>
                      <td>{m.situation}</td>
                      <td>{words(m.chose)}</td>
                      <td>{words(m.grade)}</td>
                      <td>{m.acceptable.map(words).join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div>
            <p className="label">Every run ({data.runs.length})</p>
            <div className="sheet">
              <table className="t">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>What ran</th>
                    <th>Model</th>
                    <th>Result</th>
                    <th className="n">Cost (USD)</th>
                  </tr>
                </thead>
                <tbody>
                  {data.runs.map((r, i) => (
                    <tr key={i}>
                      <td>{day(r.created_at)}</td>
                      <td>{r.kind === "judge" ? "Judge vs owner labels" : words(r.decider)}</td>
                      <td>{r.model ?? "none (rules)"}</td>
                      <td>{result(r)}</td>
                      <td className="n">{r.cost_usd ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
      {(
        <>
          <div className="sheet pad">
            <b>Online evaluation is {data.online.on ? "on" : "off"}.</b>
            <p style={{ margin: "6px 0 0" }}>
              Spent USD {Number(data.online.spent_usd).toFixed(4)} of the USD {data.online.cap_usd} cap. The judge's answer
              never changes a case. Turning it on spends money, so it needs the owner's authorisation and is not offered
              here.
            </p>
          </div>
          <div className="grid4">
            <Stat label="Judged" big={String(data.online.judged)} note="live decisions checked" />
            <Stat label="Holds up" big={String(data.online.judged - data.online.flagged)} note="explanation supported" />
            <Stat label="Flagged" big={String(data.online.flagged)} note="for a person to look at" />
            <Stat label="Waiting" big={String(data.online.waiting)} note="not yet judged" />
          </div>
          {data.online.rows === 0 && (
            <p className="muted">Online judging has never run on a live case, so there is nothing to show yet.</p>
          )}
        </>
      )}
    </>
  );
}

function result(r: RunSummary): string {
  return r.kind === "judge"
    ? `${r.agree} agree, ${r.critical_caught}/${r.critical} critical caught`
    : `${r.acceptable} acceptable, ${r.prohibited} prohibited`;
}

function Stat({ label, big, note }: { label: string; big: string; note: string }) {
  return (
    <div className="sheet pad stat">
      <small>{label}</small>
      <div className="big">{big}</div>
      <p>{note}</p>
    </div>
  );
}

export function TeamPage() {
  const { data, error } = useLoad<Team>("/team", 10000);
  return (
    <div className="page">
      <div className="inner">
        <div>
          <h1>Team</h1>
          <p className="lede">Where the work is, from the case store. Counts are live; there is no assignment or per-person queue yet.</p>
        </div>
        {error && <p className="error-line">{error}</p>}
        {data && (
          <>
            <div className="grid4">
              {data.flow
                .filter((f) => ["needs", "hub", "investigating", "sellerwait"].includes(f.key))
                .map((f) => (
                  <Stat key={f.key} label={f.label} big={String(f.count)} note={f.section} />
                ))}
            </div>
            <div>
              <p className="label">Where work is stuck</p>
              <div className="sheet">
                <table className="t">
                  <tbody>
                    {data.stuck.map((s) => (
                      <tr key={s.label}>
                        <td>{s.label}</td>
                        <td className="n">{s.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted" style={{ fontSize: 12.5 }}>
                Every credit and email waits for a person by design: that safeguard stays, so approvals are the expected
                bottleneck. Known issue: the investigator gets 6 AI calls per round, the reply reader 10.
              </p>
            </div>
            <div>
              <p className="label">Approvers</p>
              <div className="sheet">
                <table className="t">
                  <thead>
                    <tr>
                      <th>Approver</th>
                      <th className="n">Decided today</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.approvers.map((a) => (
                      <tr key={a.name}>
                        <td>{a.name}</td>
                        <td className="n">{a.decided_today}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="notbuilt">
              <b>Not built yet:</b> assignment, SLA timers per person, median time per approval and ageing charts. They
              need work items with owners, which the engine does not record today.
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export function PatternsPage() {
  return (
    <div className="page">
      <div className="inner">
        <div>
          <h1>Patterns</h1>
          <p className="lede">Repeat causes across cases: one scanner, one product, one hub.</p>
        </div>
        <div className="sheet pad">
          <p className="label">What a pattern can and cannot do</p>
          <ul className="can">
            <li>Adds caution to every linked case</li>
            <li>Can lead to one shared hub investigation</li>
            <li className="no">Cannot prove a credit: only code's recalculation can</li>
            <li className="no">Cannot be confirmed by its own cases</li>
          </ul>
        </div>
        <div className="notbuilt">
          <b>Not built yet.</b> The agent already detects related cases (3 or more within 14 days) and records the
          caution on each case, visible in its Full record. A pattern store with stats, a time series and linked
          disputes does not exist yet, so this page shows nothing rather than invented numbers.
        </div>
      </div>
    </div>
  );
}
