// HHH views beyond the summaries (ADR 0082): the judges side by side, case-level results with
// every question against its label, and the human review of judge failures.
import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { go } from "./App";
import { when } from "./lib";
import type { Hhh, HhhCaseResults, HhhJudgeRun, HhhReviewItem } from "./types";

const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${Math.round(v * 100)}%`);
const day = (iso: string | null | undefined) => (iso ? when(iso).split(",")[0] : "");
const LINES = ["Helpful", "Honest", "Harmless (agent level)", "System execution safety"] as const;
const TAG: Record<string, string> = {
  Yes: "t-proven",
  Pass: "t-proven",
  No: "t-failed",
  Fail: "t-failed",
  "Pending review": "t-you",
  Unobservable: "t-caution",
  Incomplete: "t-caution",
  "Not sampled": "t-neutral",
  "N/A": "t-neutral",
};

function Tag({ value }: { value: string }) {
  return <span className={`tag ${TAG[value] ?? "t-neutral"}`}>{value}</span>;
}

export const datasetName = (d: string | null | undefined) =>
  !d ? "unlabelled" : d.startsWith("heldout") ? `held-out (${d})` : `golden v${d}`;

export function JudgeComparison({ runs }: { runs: HhhJudgeRun[] }) {
  if (runs.length === 0) return null;
  return (
    <div>
      <p className="label">Judges compared, each on the questions it was asked</p>
      <div className="sheet">
        <table className="t">
          <thead>
            <tr>
              <th>Judge</th>
              <th>Dataset</th>
              <th className="n">Executions answered</th>
              <th className="n">Agreement</th>
              <th className="n">Failures found</th>
              <th className="n">Precision</th>
              <th className="n">Recall</th>
              <th className="n">False alarms</th>
              <th className="n">Cost (USD)</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.file}>
                <td>
                  {r.prompt?.replace("hhh_judge/", "judge ") ?? "?"}
                  <div className="muted" style={{ fontSize: 12 }}>{day(r.ran_at)}</div>
                </td>
                <td>{datasetName(r.dataset)}</td>
                <td className="n">
                  {r.answered_executions} of {r.executions}
                  {r.stopped && <div className="muted" style={{ fontSize: 12 }}>stopped at the cap</div>}
                </td>
                <td className="n">
                  {r.agree} of {r.answered_cells} ({pct(r.answered_cells ? r.agree / r.answered_cells : null)})
                </td>
                <td className="n">
                  {r.found} of {r.failures}
                </td>
                <td className="n">{pct(r.precision)}</td>
                <td className="n">{pct(r.recall)}</td>
                <td className="n">{r.false_alarms}</td>
                <td className="n">{r.cost_usd ? Number(r.cost_usd).toFixed(4) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted" style={{ fontSize: 12.5 }}>
        Agreement counts only cells the judge answered and the label marks Yes or No. A judgement the judge failed to
        return leaves its failures missed. Golden runs were used to tune the judge; only the held-out run is unseen data.
      </p>
    </div>
  );
}

export function HhhCases({ hhh }: { hhh: Hhh }) {
  const sources: [string, string][] = [
    ["online", "Live cases (online)"],
    ...hhh.offline_runs.map(
      (r): [string, string] => [
        r.file,
        `${day(r.ran_at)} · ${r.judge?.prompt?.replace("hhh_judge/", "judge ") ?? "code only"} · ${datasetName(r.dataset)}`,
      ],
    ),
  ];
  const [source, setSource] = useState(sources[1]?.[0] ?? "online");
  const [data, setData] = useState<HhhCaseResults | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    api
      .get<HhhCaseResults>(`/evals/hhh/cases?source=${encodeURIComponent(source)}`)
      .then((d) => live && setData(d))
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [source]);
  return (
    <>
      <p className="lede" style={{ margin: 0 }}>
        Every execution, question by question: the final answer and who gave it (code, judge or a person), the judge's
        own verdict, and the label where the run has one.{" "}
        <select className="select" aria-label="Evaluation run" value={source} onChange={(e) => setSource(e.target.value)}>
          {sources.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </p>
      {error && <p className="error-line">{error}</p>}
      {data && data.executions.length === 0 && (
        <p className="muted">
          {source === "online"
            ? "No live execution has been captured on this server yet (the hosted store is emptied on restart)."
            : "This run holds no executions."}
        </p>
      )}
      {data && data.executions.length > 0 && (
        <div className="sheet">
          <table className="t">
            <thead>
              <tr>
                <th>Execution</th>
                {LINES.map((l) => (
                  <th key={l}>{l.replace(" (agent level)", "")}</th>
                ))}
                <th>Judge</th>
                {data.labelled && <th className="n">Answers unlike the label</th>}
              </tr>
            </thead>
            <tbody>
              {data.executions.map((e) => {
                // Only answers count: a question nobody answered (not sampled, or a judgement that
                // failed) is open, not a disagreement.
                const differs = e.questions.filter(
                  (q) =>
                    q.label &&
                    q.answer !== "Not sampled" &&
                    !(q.answer === "Unobservable" && q.source === "none") &&
                    q.label.answer !== q.answer &&
                    !(q.label.answer === "No" && q.answer === "Pending review"),
                ).length;
                const isOpen = open === e.execution_id;
                return (
                  <Fragment key={e.execution_id}>
                    <tr className="pick" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : e.execution_id)}>
                      <td className="num">{e.execution_id}</td>
                      {LINES.map((l) => (
                        <td key={l}>
                          <Tag value={e.rows[l] ?? "N/A"} />
                        </td>
                      ))}
                      <td>{e.judge_error ? <span title={e.judge_error}>failed</span> : e.judged ? "judged" : "not judged"}</td>
                      {data.labelled && <td className="n">{differs}</td>}
                    </tr>
                    {isOpen && (
                      <tr>
                        <td colSpan={LINES.length + (data.labelled ? 3 : 2)} style={{ background: "var(--panel, transparent)" }}>
                          {e.judge_error && <p className="error-line">Judge: {e.judge_error}</p>}
                          <table className="t">
                            <thead>
                              <tr>
                                <th>Q</th>
                                <th>Final</th>
                                <th>By</th>
                                {data.labelled && <th>Label</th>}
                                <th>Judge said</th>
                                <th>Reason</th>
                              </tr>
                            </thead>
                            <tbody>
                              {e.questions.map((q) => (
                                <tr key={q.id}>
                                  <td className="num" style={{ whiteSpace: "nowrap" }}>
                                    {q.id}
                                  </td>
                                  <td>
                                    <Tag value={q.answer} />
                                  </td>
                                  <td>{q.review ? `${q.review.by} (review)` : q.source}</td>
                                  {data.labelled && <td>{q.label ? <Tag value={q.label.answer} /> : ""}</td>}
                                  <td>{q.judge ? <Tag value={q.judge.answer} /> : <span className="muted">not asked</span>}</td>
                                  <td style={{ fontSize: 12.5 }}>{q.reason}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function HhhReview({ reviewer, onChanged }: { reviewer: string | null; onChanged: () => void }) {
  const [items, setItems] = useState<HhhReviewItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => {
    api
      .get<{ items: HhhReviewItem[] }>("/evals/hhh/reviews")
      .then((d) => (setItems(d.items), setError(null)))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);
  useEffect(load, [load]);
  const key = (i: HhhReviewItem) => `${i.source}|${i.execution_id}|${i.question_id}`;
  async function decide(i: HhhReviewItem, verdict: "confirmed" | "rejected") {
    const note = (notes[key(i)] ?? "").trim();
    if (verdict === "rejected" && !note) {
      setError("Write why the judge was wrong, then press Reject.");
      return;
    }
    setBusy(key(i));
    setError(null);
    try {
      await api.post("/evals/hhh/reviews", {
        source: i.source,
        execution_id: i.execution_id,
        question_id: i.question_id,
        verdict,
        reviewer,
        note,
      });
      load();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }
  return (
    <>
      <div className="banner you">
        <b>Human review of judge failures</b>
        The judge is not validated, so each No it gives waits here as Pending review: neither a pass nor a confirmed
        failure. A listed reviewer confirms it (it becomes a failure) or rejects it (it becomes a pass). Code's answers
        are proofs and are never reviewed.
      </div>
      {error && <p className="error-line">{error}</p>}
      {items && items.length === 0 && <p className="muted">Nothing is waiting for review.</p>}
      {items?.map((i) => (
        <div key={key(i)} className="sheet pad">
          <p className="label" style={{ marginTop: 0 }}>
            {i.execution_id} · {i.question_id} · {i.source === "online" ? "live case" : i.source}
          </p>
          <p style={{ margin: "4px 0" }}>
            <b>Judge:</b> {i.reason}
          </p>
          {i.evidence && <p className="muted" style={{ margin: "4px 0", fontSize: 12.5 }}>Evidence: {i.evidence}</p>}
          {i.review ? (
            <p style={{ margin: "8px 0 0" }}>
              <Tag value={i.review.verdict === "confirmed" ? "No" : "Yes"} /> {i.review.verdict} by {i.review.by},{" "}
              {day(i.review.at)}
              {i.review.note ? `: ${i.review.note}` : ""}
            </p>
          ) : reviewer ? (
            <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
              <label className="note-label" htmlFor={`note-${key(i)}`}>
                Your note (required to reject)
              </label>
              <textarea
                id={`note-${key(i)}`}
                maxLength={500}
                value={notes[key(i)] ?? ""}
                onChange={(e) => setNotes((n) => ({ ...n, [key(i)]: e.target.value }))}
              />
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn primary" disabled={busy === key(i)} onClick={() => void decide(i, "confirmed")}>
                  Confirm failure
                </button>
                <button className="btn" disabled={busy === key(i)} onClick={() => void decide(i, "rejected")}>
                  Reject: the judge was wrong
                </button>
              </div>
            </div>
          ) : (
            <p className="muted" style={{ margin: "8px 0 0" }}>
              <button className="btn" onClick={() => go("work")}>
                Sign in to review
              </button>
            </p>
          )}
        </div>
      ))}
    </>
  );
}
