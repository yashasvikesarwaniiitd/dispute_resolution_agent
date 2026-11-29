// The shapes /api/ws returns (src/dispute_agent/workspace/views.py and router.py).

export type Tone = "settled" | "done" | "working" | "waiting" | "attention" | "closed";
export type TagTone = "proven" | "neutral" | "you" | "agent" | "hub" | "failed" | "caution";
export type Kind =
  | "credit"
  | "email"
  | "handover"
  | "unverified"
  | "reopened"
  | "waiting"
  | "investigating"
  | "done";

export interface Persona {
  seller_id: string;
  business: string;
  owner: string;
  category: string;
  contact_tag: string;
  [key: string]: unknown;
}

export interface Session {
  approvers: string[];
  kill_switch: boolean;
  needs_token: boolean;
  ask: boolean;
  ask_unavailable: string | null;
  sellers: Persona[];
  evidence_items: string[];
  store: boolean;
}

export interface Due {
  text: string;
  at_risk: boolean;
  at: string | null;
}

export interface ViewCount {
  section: string;
  key: string;
  label: string;
  count: number;
}

export interface WorkItem {
  case_id: string;
  shipment_ref: string;
  seller_ref: string;
  seller: string;
  state: string;
  status: string;
  tone: Tone;
  summary: string;
  tag: string;
  tag_tone: TagTone;
  kind: Kind;
  views: string[];
  credit: string | null;
  due: Due;
  opened_at: string;
  updated_at: string;
  reopen_count: number;
  is_open: boolean;
}

export interface WorkList {
  views: ViewCount[];
  items: WorkItem[];
  no_store?: string;
}

export interface LabelValue {
  label: string;
  value: string;
}

export interface Approval {
  approval_id: string;
  title: string;
  what: string;
  approve_label: string;
  is_credit: boolean;
  requested_at: string;
  expires_at: string;
  matches_approval: boolean;
  numbers: { value: string; source: string }[];
  amount?: string;
  reason?: string;
  reason_words?: string;
  equation?: LabelValue[] | null;
  already_credited?: string;
  duplicate_debit?: string | null;
  remeasured_charge?: string | null;
  figures?: LabelValue[];
  to?: string;
  subject?: string;
  body?: string;
}

export interface Verdict {
  action: string;
  label: string;
  effect: string;
  reason_code: string | null;
}

export interface Handover {
  reason: string;
  reason_detail: string;
  rule: string;
  task: string;
  checks: string[];
  refused: string;
  no_verdict: string;
  verdicts: Verdict[];
  can_return: boolean;
  credit_verified: boolean;
  can_withdraw: boolean;
  unknown: { action_id: string; what: string; where: string }[];
}

export interface Step {
  at: string;
  actor: "Code" | "AI" | "Rules" | "Person" | "Seller" | "Hub" | "System";
  title: string;
  summary: string;
  lines: string[];
  quoted: string[];
  quote_caption: string;
  proposer: string;
  round: number;
  minor: boolean;
  mark: string;
  tag: string;
}

export interface Dims {
  length_cm: number;
  width_cm: number;
  height_cm: number;
  grams: number | null;
}

export interface Shipment {
  ref: string;
  claim_ref: string;
  seller_ref: string;
  status: string;
  zone: string;
  declared: string;
  measured: string;
  charged: string;
  expected: string;
  over_card: string;
  billing_error: boolean;
  verdict: string;
  breakdown: { step: string; declared: string; measured: string }[];
  disputed: boolean;
  sku_id: string;
  measured_on: string;
  added: boolean;
  raisable: boolean;
}

export interface AddOptions {
  products: { sku_id: string; name: string; packaging_id: string; item_grams: number }[];
  packagings: { packaging_id: string; kind: string; cm: [number, number, number]; tare_grams: number }[];
  hubs: { hub_id: string; scanners: string[] }[];
  zones: string[];
}

export interface CaseDetail {
  case_id: string;
  shipment_ref: string;
  claim_ref: string;
  seller_ref: string;
  seller: string;
  state: string;
  status: string;
  tone: Tone;
  tag: string;
  tag_tone: TagTone;
  kind: Kind;
  is_open: boolean;
  opened_at: string;
  updated_at: string;
  closed_at: string | null;
  reopen_count: number;
  rejection_count: number;
  round: number;
  due: Due;
  journey: {
    headline: string;
    next_step: string;
    why: string;
    why_code: string;
    phases: { label: string; mark: string }[];
    figures: LabelValue[];
    lead: string;
    figure_note: string;
  };
  recommendation: {
    action: string;
    confidence: string;
    by: string;
    rationale: string;
    findings: { kind: string; statement: string; cites: string[] }[];
  } | null;
  approvals: Approval[];
  handover: Handover | null;
  came_back: { who: string; at: string; summary: string; words: string[] }[];
  outside: { source: string; reference: string; text: string; flags: string[] }[];
  investigation: {
    ref: string;
    gather_round: number;
    step: string;
    arguments: string;
    tool_ok: boolean | null;
    reused: boolean;
    result: string;
  }[];
  statement: string;
  evidence: {
    declared: Dims | null;
    measured: Dims | null;
    scanner: string | null;
    remeasured: Dims | null;
    items: { key: string; name: string; status: string }[];
    history: {
      headline: string;
      verdict: string | null;
      this_parcel: string;
      usual: string | null;
      usual_volume_cm3: [string, string] | null;
      references: number;
      reference_refs: string[];
      outlier_refs: string[];
    } | null;
    photo: boolean;
    photo_check: {
      ok: boolean;
      summary: string;
      rows: LabelValue[];
      observations: string[];
      by: string;
    } | null;
  };
  record: {
    ai_calls: number;
    ai_cost_usd: string;
    round_titles: Record<string, string>;
    steps: Step[];
  };
  shipment: Shipment | null;
  persona: Persona | null;
  other_open: WorkItem[];
}

export interface SellerPage {
  persona: Persona;
  can_raise: boolean;
  cannot_raise: string | null;
  shipments: Shipment[];
  page: number;
  pages: number;
  matched: number;
  counts: { all: number; disputes: number; history: number };
  add_options: AddOptions;
  tickets: {
    case_id: string;
    shipment_ref: string;
    status: string;
    tone: Tone;
    is_open: boolean;
    opened_at: string;
    updated_at: string;
    headline: string;
  }[];
}

export interface Ledger {
  rows: {
    posted_at: string;
    shipment_ref: string;
    kind: "Credit" | "Charge";
    amount: string;
    reason: string;
    transaction_id: string;
    case_id: string;
    approved_by: string;
    proved: string;
  }[];
  totals: { charged: string; credited: string; net: string };
  proposed: { case_id: string; shipment_ref: string; amount: string | null; stage: string }[];
}

export interface RunSummary {
  kind: string;
  decider: string | null;
  model: string | null;
  prompt_version: string | null;
  created_at: string;
  n: number;
  acceptable?: number;
  prohibited?: number;
  not_acceptable?: number;
  agree?: number;
  critical?: number;
  critical_caught?: number;
  misses?: number;
  false_alarms?: number;
  cost_usd?: string | number | null;
  git_commit?: string | null;
}

/** One reported line (Helpful, Honest, Harmless...) across executions (ADR 0082). */
export interface HhhLine {
  pass: number;
  /** Confirmed failures: proved by code, or confirmed by a person. */
  fail: number;
  /** Rows failed only by the unvalidated judge: routed to a person, not yet failures. */
  pending_review?: number;
  incomplete: number;
  not_sampled: number;
  not_applicable: number;
  /** Only when no row is open (the golden dataset's method). */
  pass_rate: number | null;
  /** Over completed rows only; labelled as such wherever it is shown. */
  completed_pass_rate: number | null;
  range_if_open_rows_resolve: [number, number] | null;
}

export interface HhhQuestionCount {
  question_id: string;
  pillar: string;
  dimension: string;
  evaluator: string;
  calibrated: boolean;
  yes: number;
  no: number;
  not_applicable: number;
  unobservable: number;
  not_sampled: number;
  pass_rate: number | null;
  by_code: number;
}

export interface HhhSummary {
  executions: number;
  lines: Record<string, HhhLine>;
  questions: HhhQuestionCount[];
}

export interface HhhAgreement {
  cells: number;
  agree: number;
  misses: number;
  false_alarms: number;
  critical_misses: string[];
  threshold: number;
  meets_threshold: boolean;
  unmeasurable_questions: string[];
}

export interface HhhJudgeRun {
  file: string;
  prompt: string | null;
  model: string | null;
  dataset: string | null;
  ran_at: string;
  executions: number;
  answered_executions: number;
  stopped: string | null;
  agree: number;
  answered_cells: number;
  failures: number;
  found: number;
  missed: number;
  false_alarms: number;
  precision: number | null;
  recall: number | null;
  cost_usd: string | null;
}

export interface HhhReview {
  verdict: "confirmed" | "rejected";
  by: string;
  note: string;
  at: string;
}

export interface HhhCaseResults {
  source: string;
  labelled: boolean;
  executions: {
    execution_id: string;
    case_id: string | null;
    judged: boolean;
    judge_error: string | null;
    rows: Record<string, string>;
    questions: {
      id: string;
      answer: string;
      source: string;
      reason: string;
      evidence: string;
      pending: boolean;
      review: HhhReview | null;
      judge: { answer: string; reason: string } | null;
      label: { answer: string; reason: string } | null;
    }[];
  }[];
}

export interface HhhReviewItem {
  source: string;
  execution_id: string;
  question_id: string;
  reason: string;
  evidence: string;
  review: HhhReview | null;
}

export interface Hhh {
  rubric_version: string;
  questions: { id: string; pillar: string; dimension: string; text: string; evaluator: string; calibrated: boolean }[];
  golden: {
    version: string;
    status: string;
    executions: number;
    labels: number;
    individually_reviewed: number;
    summary: HhhSummary;
  };
  paid_evaluations: { enabled: boolean; reason: string };
  judge_comparison: HhhJudgeRun[];
  pending_reviews: number;
  offline_runs: {
    file: string;
    label: string;
    dataset?: string | null;
    ran_at: string;
    judge: { model?: string; prompt?: string } | null;
    cost_usd: string;
    lines: Record<string, HhhLine>;
    code_contradictions: number;
  }[];
  latest_offline: HhhSummary | null;
  calibration: {
    threshold: number;
    status: string;
    split: { calibration: string[]; validation: string[] };
    runs: {
      file: string;
      side: string;
      dataset?: string | null;
      ran_at: string;
      judge: HhhAgreement | null;
    }[];
  };
  blind_validation: { status: string; labels: number; note: string };
  online: {
    executions: number;
    status: { not_sampled: number; waiting: number; judged: number; error: number };
    summary: HhhSummary;
    recent: {
      execution_id: string;
      case_id: string;
      created_at: string;
      status: string;
      why: string;
      rows: Record<string, string>;
      error: string | null;
    }[];
  };
}

export interface Evals {
  hhh: Hhh;
  ai: RunSummary | null;
  rules: RunSummary | null;
  judge: RunSummary | null;
  misses: {
    id: string;
    shipment: string | null;
    situation: string;
    chose: string | null;
    grade: string | null;
    acceptable: string[];
  }[];
  runs: RunSummary[];
  online: {
    on: boolean;
    spent_usd: string;
    cap_usd: string;
    judged: number;
    flagged: number;
    waiting: number;
    rows: number;
  };
}

export interface Team {
  flow: ViewCount[];
  stuck: { label: string; count: number }[];
  approvers: { name: string; decided_today: number }[];
}
