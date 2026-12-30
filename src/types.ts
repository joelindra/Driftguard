export type Status =
  'queued' | 'running' | 'recovered' | 'escalated' | 'paused' | 'failed' | 'rolled_back';
export type Scenario = 'unit_drift' | 'schema_drift' | 'ambiguous';
export interface Summary {
  transactions: number;
  revenue_cents: number;
  commission_cents: number;
  merchants: Record<string, number>;
}
export interface DataRow {
  transaction_id: string;
  amount_cents: number;
  commission_cents: number;
  currency: string;
  merchant: string;
}
export interface Check {
  id: string;
  name: string;
  passed: boolean;
  detail: string;
}
export interface Validation {
  passed: boolean;
  execution_succeeded?: boolean;
  execution_error?: string | null;
  checks: Check[];
  mismatch_count: number;
  checked_transactions: number;
  mismatches: { transaction_id: string; expected: DataRow; actual: DataRow | null }[];
}
export interface Candidate {
  id: string;
  name: string;
  rationale: string;
  sql: string;
  origin: string;
  status: 'pending' | 'accepted' | 'rejected';
  patch: { field: string; unit: string; missing: string; dedupe: string };
  validation?: Validation;
  summary?: Summary;
}
export interface IncidentListItem {
  id: string;
  scenario: Scenario;
  title: string;
  severity: string;
  status: Status;
  stage: string;
  created_at: string;
  updated_at: string;
  duration_ms?: number;
  mode: string;
  replays: number;
  candidate_count: number;
}
export interface Evidence {
  id: string;
  kind: string;
  source: string;
  trusted: boolean;
  content: string;
}
export interface Incident extends IncidentListItem {
  synthetic: boolean;
  candidates: Candidate[];
  evidence: Evidence[];
  raw: Record<string, string>[];
  ledger: DataRow[];
  before_summary: Summary;
  expected_summary: Summary;
  after_summary?: Summary;
  baseline: Validation;
  selected_candidate?: string;
  published_version?: string;
  previous_version?: string;
  attempts: number;
  retry_count: number;
  investigation?: {
    summary: string;
    evidence_sufficient: boolean;
    hypotheses: { cause: string; confidence: number; evidence_ids: string[]; finding: string }[];
  };
  challenges?: { transaction_id: string; reason: string; raw_value: string; kind: string }[];
  plan?: { dataset: string; operation: string; idempotency: string }[];
  events: {
    seq: number;
    at: string;
    role: string;
    level: string;
    message: string;
    data: Record<string, unknown>;
  }[];
  usage: {
    provider: string;
    model: string | null;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number | null;
  };
  escalation_reason?: string;
  error?: string;
  replay_proof?: {
    input_deliveries: number;
    output_transactions: number;
    additional_published_rows: number;
    passed: boolean;
  };
}
export interface Overview {
  active_version: string;
  business: Summary;
  active_rows: DataRow[];
  incidents: IncidentListItem[];
  synthetic: boolean;
  openai_available: boolean;
  versions: {
    id: string;
    parent_id: string | null;
    incident_id: string | null;
    created_at: string;
    summary: Summary;
    active: boolean;
  }[];
  scenarios: { id: Scenario; name: string; label: string; severity: string; description: string }[];
  lineage: {
    nodes: { id: string; name: string; kind: string; table: string }[];
    edges: { source: string; target: string }[];
    affected: string[];
    recovery_order: string[];
  };
  contract: Record<string, unknown>;
}
export interface Benchmark {
  at: string;
  cases: {
    scenario: Scenario;
    baseline: { correct: boolean; outcome: string };
    naive: { correct: boolean; outcome: string };
    driftguard: {
      correct: boolean;
      outcome: string;
      attempts: number;
      rejected: number;
      duration_ms: number;
    };
  }[];
  resilience: { name: string; passed: boolean; method: string }[];
  summary: {
    cases: number;
    correct_decisions: number;
    wrong_candidates_accepted: number;
    rejected_candidates: number;
    duration_ms: number;
    model_cost_usd: number;
  };
  limitations: string;
}
