import { useEffect, useState, useRef } from 'react';
import type { FormEvent } from 'react';
import Papa from 'papaparse';
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronRight,
  Download,
  FileUp,
  FlaskConical,
  GitBranch,
  LoaderCircle,
  LockKeyhole,
  Plus,
  Radar,
  ShieldCheck,
  X,
} from 'lucide-react';
import { downloadEvidence, request } from './api';
import './feeds.css';

type Rule = { field: string; unit: string; version: string };
type Mapping = { rules: Rule[] };
type Document = Mapping & {
  feed: string;
  reference: string;
  statement: string;
  effective_from: string;
  effective_until: string;
};
type Feed = {
  feed: string;
  active: string | null;
  synthetic: boolean;
  stale: boolean;
  mapping: Mapping | null;
  dashboard: {
    merchant: string;
    transactions: number;
    commission_cents: number;
    revenue_cents: number;
  }[];
};
type Entry = {
  id: string;
  feed: string;
  batch: string;
  status: string;
  stage: string;
  synthetic: boolean;
  created: string;
};
type Info = {
  llama: boolean;
  feeds: Feed[];
  runs: Entry[];
  counts: Record<string, number>;
  agents: { id: string; name: string; reads: string; writes: string; boundary: string }[];
  worker: { online: boolean; last_seen: string };
  user: string;
  role: string;
  rights: string[];
  inbox: boolean;
  issues: { source: string; issue: string; at: string }[];
  lineage: { edges: [string, string][]; revision: string; order: string[] };
};
type Summary = { transactions: number; revenue_cents: number; commission_cents: number };
type Report = {
  passed: boolean;
  execution_error?: string;
  summary: Summary;
  probes?: {
    version: string;
    input: string;
    passed: boolean;
    amount_cents?: number;
    actual_cents?: number;
  }[];
  checks: { name: string; passed: boolean }[];
  mismatch_count: number;
  mismatches: {
    transaction_id: string;
    actual: { amount_cents: number } | null;
    expected: { amount_cents: number };
  }[];
};
type Run = {
  id: string;
  batch: {
    feed: string;
    batch_id: string;
    synthetic: boolean;
    source: string;
    observed_at: string;
  };
  count: number;
  status: string;
  stage: string;
  review_id?: string;
  active: boolean;
  base?: string;
  mode: string;
  trace: {
    mode: string;
    agent: string;
    at: string;
    duration_ms: number;
    output?: { reason: string };
    failure?: string;
  }[];
  usage: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    model: string | null;
    estimated_cost_usd: number | null;
  };
  summary?: Summary;
  postcheck?: { transactions: number; merchants: number };
  previous_mapping?: Mapping;
  baseline?: Report;
  mapping?: Mapping;
  declaration?: Document;
  diagnosis?: { reason: string; citations: string[] };
  alerts?: string[];
  reused?: boolean;
  plan?: { order: string[]; reason: string };
  attempts?: { reason: string; mapping: Mapping; result?: Report }[];
  error?: string;
  duration_ms?: number;
  replay?: { unique: number; deliveries: number; new_rows: number };
  journal: { at: string; actor: string; action: string; detail: string }[];
  sources: { actor: string; kind: string; revision: number; fingerprint: string }[];
};
const cash = (v: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(v / 100);
const pretty = (v: unknown) => JSON.stringify(v, null, 2);
const time = (s: string) => new Date(s).toLocaleString();
const names: Record<string, string> = {
  waiting: 'Awaiting settlement',
  held: 'Needs evidence',
  queued: 'Queued',
  running: 'Running',
  review: 'Review required',
  published: 'Published',
  failed: 'Failed',
  rolled_back: 'Rolled back',
};
const message = (e: unknown) => (e instanceof Error ? e.message : 'Operation failed');
const post = <T,>(path: string, data: unknown) =>
  request<T>('/feeds/' + path, { method: 'POST', body: JSON.stringify(data) });
const refTemplate = {
  reference: '',
  statement: '',
  effective_from: '',
  effective_until: '',
  rules: [{ version: '', field: '', unit: 'minor' }],
};
const referenceDemo = {
  reference: 'Synthetic vendor bulletin 04',
  statement:
    'Revision A reports gross sales in dollars. Revision B reports cents under payment.total.',
  effective_from: '2020-01-01T00:00:00Z',
  effective_until: '2099-01-01T00:00:00Z',
  rules: [
    { version: 'A', field: 'gross', unit: 'major' },
    { version: 'B', field: 'payment.total', unit: 'minor' },
  ],
};
function sample(batch: string) {
  const base = (n: number) => ({
    transaction_id: batch + '-' + n,
    currency: 'USD',
    merchant: n === 2 ? 'Pine Books' : 'Orbit Goods',
  });
  const a = { ...base(1), schema_version: 'A', gross: '750.00' };
  const b = { ...base(2), schema_version: 'B', payment: { total: 540 } };
  const c = { ...base(3), schema_version: 'B', payment: { total: -20 } };
  return {
    rows: [a, b, c, b],
    ledger: [
      { ...base(1), amount_cents: 75000, commission_cents: 5625 },
      { ...base(2), amount_cents: 540, commission_cents: 41 },
      { ...base(3), amount_cents: -20, commission_cents: -2 },
    ],
  };
}
function parseRows(text: string, ledger = false) {
  if (!text.trim()) throw new Error('Provide at least one row.');
  if (text.trim().startsWith('[') || text.trim().startsWith('{')) {
    const value = JSON.parse(text);
    if (Array.isArray(value)) return value;
    if (Array.isArray(value.rows)) return value.rows;
    throw new Error('Use an array of rows or an object with a rows array.');
  }
  const result = Papa.parse<Record<string, string | number>>(text.trim(), {
    header: true,
    skipEmptyLines: 'greedy',
  });
  if (result.errors.length || Object.keys(result.meta.renamedHeaders || {}).length)
    throw new Error('Check CSV headers and column counts.');
  for (const row of result.data) {
    for (const key of Object.keys(row)) {
      if (ledger && ['amount_cents', 'commission_cents'].includes(key)) {
        if (!/^-?\d+$/.test(String(row[key]))) throw new Error('Settlement must use whole cents.');
        row[key] = Number(row[key]);
      }
    }
  }
  return result.data;
}
function Source({
  title,
  value,
  onChange,
  example,
  doc = false,
}: {
  title: string;
  value: string;
  onChange: (s: string) => void;
  example: string;
  doc?: boolean;
}) {
  const [error, setError] = useState('');
  return (
    <div className="source-field">
      <div>
        <strong>{title}</strong>
        <label className="file-btn">
          <FileUp size={14} />
          Load file
          <input
            aria-label={title + ' file'}
            type="file"
            accept={doc ? '.json' : '.csv,.json'}
            onChange={async (e) => {
              const file = e.currentTarget.files?.[0];
              if (!file) return;
              try {
                if (file.size > 4_000_000) throw new Error('File exceeds 4 MB');
                onChange(await file.text());
                setError('');
              } catch (e) {
                setError(message(e));
              }
            }}
          />
        </label>
      </div>
      <textarea
        spellCheck={false}
        rows={6}
        aria-label={title}
        placeholder={example}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

function RuleList({ value }: { value?: Mapping | null }) {
  return (
    <div className="rulelist">
      {value?.rules.map((r) => (
        <span key={r.version}>
          <b>{r.version}</b>
          <code>{r.field}</code>
          <ArrowRight size={12} />
          {r.unit === 'major' ? 'USD dollars × 100' : 'USD cents'}
        </span>
      ))}
    </div>
  );
}

function Status({ value }: { value: string }) {
  return <span className={'runstatus ' + value}>{names[value] || value}</span>;
}

function ImportForm({
  info,
  enabled,
  initial,
  onFinish,
  close,
}: {
  info: Info;
  enabled: boolean;
  initial?: Run;
  onFinish: (id: string) => void;
  close: () => void;
}) {
  const [feed, setFeed] = useState(initial?.batch.feed || '');
  const [batch, setBatch] = useState('');
  const [vendor, setVendor] = useState(initial?.batch.source || '');
  const [date, setDate] = useState(() => new Date().toISOString());
  const [origin, setOrigin] = useState('');
  const [raw, setRaw] = useState('');
  const [ledger, setLedger] = useState('');
  const [doc, setDoc] = useState('');
  const [mode, setMode] = useState('local');
  const [synthetic, setSynthetic] = useState(initial?.batch.synthetic || false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const edit = !!initial && initial.status !== 'published' && initial.status !== 'rolled_back';
  const canReview = info.rights.includes('review');
  const canSettle = info.rights.includes('settle');
  function loadSample() {
    const id = crypto.randomUUID().slice(0, 8);
    const next = !!initial?.batch.synthetic;
    const data = sample(id);
    setFeed(next ? initial.batch.feed : 'example-' + id);
    setBatch(id);
    setVendor('Synthetic vendor API');
    setDate(new Date().toISOString());
    setRaw(pretty(data.rows));
    setOrigin('Synthetic payments register');
    setLedger(pretty(data.ledger));
    setSynthetic(true);
    setDoc(next ? '' : pretty(referenceDemo));
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    let saved = '';
    try {
      const body = edit
        ? null
        : {
            feed,
            batch_id: batch,
            source: vendor,
            observed_at: date,
            rows: parseRows(raw),
            mode,
            synthetic,
          };
      const declaration = doc.trim() ? JSON.parse(doc) : null;
      const settlement = ledger.trim() ? { source: origin, rows: parseRows(ledger, true) } : null;
      if (edit && !declaration && !settlement)
        throw new Error('Supply a declaration or a settlement file to update this delivery.');
      saved = edit ? initial.id : (await post<{ id: string }>('batches', body)).id;
      if (declaration && settlement)
        await post(saved + '/references', {
          declaration: { ...declaration, feed },
          ledger: settlement,
        });
      else if (declaration) await post(saved + '/declaration', { ...declaration, feed });
      else if (settlement) await post(saved + '/ledger', settlement);
      onFinish(saved);
    } catch (e) {
      setError(
        (saved
          ? 'Batch saved under ' + saved + '. ' + 'Correct the reference below and retry. '
          : '') + message(e),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="feed-form panel" onSubmit={submit}>
      <div className="feed-heading">
        <div>
          <small>{edit ? initial.id : 'CSV / JSON'}</small>
          <h2>{edit ? 'Attach evidence' : 'Import a delivery'}</h2>
        </div>
        <div>
          {!edit && canReview && canSettle && (
            <button type="button" className="button secondary" onClick={loadSample}>
              <FlaskConical size={15} />
              {initial?.batch.synthetic ? 'Load follow-up sample' : 'Load sample'}
            </button>
          )}
          <button type="button" aria-label="Close import" className="icon-button" onClick={close}>
            <X size={18} />
          </button>
        </div>
      </div>
      {!edit && (
        <>
          <div className="feed-grid">
            <label>
              Feed name
              <input
                required
                value={feed}
                onChange={(e) => setFeed(e.target.value)}
                placeholder="commerce-us"
              />
            </label>
            <label>
              Batch ID
              <input
                required
                value={batch}
                onChange={(e) => setBatch(e.target.value)}
                placeholder="orders-0001"
              />
            </label>
            <label>
              Vendor source reference
              <input
                required
                value={vendor}
                onChange={(e) => setVendor(e.target.value)}
                placeholder="Vendor export ID"
              />
            </label>
            <label>
              Observation time (ISO with timezone)
              <input required value={date} onChange={(e) => setDate(e.target.value)} />
            </label>
          </div>
          <Source
            title="Vendor transactions"
            value={raw}
            onChange={setRaw}
            example={'transaction_id,merchant,currency,schema_version,amount\nTX1,Shop,USD,v2,540'}
          />
          <p>
            Up to 5,000 deliveries. Use decimal strings for dollars, whole numbers for cents and
            JSON for nested fields.
          </p>
          <div className="feed-grid">
            <label>
              Agent mode
              <select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="local">Local rules · offline</option>
                <option value="llama" disabled={!info.llama}>
                  Qwen · local AI {info.llama ? '' : '(unconfigured)'}
                </option>
                <option value="openai" disabled={!enabled}>
                  OpenAI · four roles {enabled ? '' : '(unconfigured)'}
                </option>
              </select>
            </label>
            <label className="sample-flag">
              <input
                type="checkbox"
                checked={synthetic}
                onChange={(e) => setSynthetic(e.target.checked)}
              />
              Synthetic data
            </label>
          </div>
          {mode === 'openai' && (
            <p>
              OpenAI receives schema profiles, declaration text, mapping proposals and synthetic
              test failures. Keep personal data out of the vendor statement.
            </p>
          )}
          {mode === 'llama' && (
            <p>
              Qwen runs locally. Each role selects a constrained action. The validator checks all
              decisions against your declaration and settlement.
            </p>
          )}
        </>
      )}
      {canSettle && (
        <>
          <h3>Independent settlement</h3>
          <p>
            Provide a separate processor ledger now or attach it later. Without a ledger the batch
            stays quarantined.
          </p>
          <label>
            Settlement source reference
            <input
              value={origin}
              required={!!ledger.trim()}
              onChange={(e) => setOrigin(e.target.value)}
              placeholder="Processor settlement ID"
            />
          </label>
          <Source
            title="Settlement rows"
            value={ledger}
            onChange={setLedger}
            example={
              'transaction_id,merchant,currency,amount_cents,commission_cents\nTX1,Shop,USD,540,41'
            }
          />
        </>
      )}
      {canReview && (
        <>
          <h3>Vendor declaration</h3>
          <p>
            Confirm the source reference, valid dates and field units. Leave blank to reuse the
            active declaration for this feed. A new or undocumented version stays on hold.
          </p>
          <button
            type="button"
            className="text-button"
            onClick={() => setDoc(pretty(initial?.declaration || refTemplate))}
          >
            Insert declaration template
          </button>
          <Source
            title="Declaration JSON"
            doc
            value={doc}
            onChange={setDoc}
            example={pretty(refTemplate)}
          />
        </>
      )}
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      <div className="feed-buttons">
        <button type="button" className="button secondary" onClick={close}>
          Cancel
        </button>
        <button className="button primary" disabled={busy}>
          {busy ? <LoaderCircle size={16} className="spin" /> : <FileUp size={16} />}
          {edit ? 'Save evidence' : 'Submit batch'}
        </button>
      </div>
    </form>
  );
}
function Attempt({ report }: { report: Report }) {
  const fails = report.probes?.filter((p) => !p.passed) || [];
  return (
    <div className="attempt-body">
      <p>
        {report.execution_error || 'Execution succeeded'} · {report.mismatch_count} transaction
        mismatches · {report.probes?.length || 0} generated probes · {fails.length} failed probes
      </p>
      <div className="test-tags">
        {report.checks.map((c) => (
          <span key={c.name} className={c.passed ? 'pass' : 'fail'}>
            {c.passed ? '✓' : '×'} {c.name}
          </span>
        ))}
      </div>
      {report.mismatches.slice(0, 4).map((x) => (
        <p className="mismatch" key={x.transaction_id}>
          <code>{x.transaction_id}</code> · expected {cash(x.expected.amount_cents)} · got{' '}
          {x.actual ? cash(x.actual.amount_cents) : 'no row'}
        </p>
      ))}
      {fails.slice(0, 2).map((p, i) => (
        <p key={i} className="mismatch">
          Synthetic probe · {p.version} · input {p.input} ·{' '}
          {p.amount_cents != null ? 'expected ' + cash(p.amount_cents) : 'expected rejection'} ·{' '}
          {p.actual_cents != null ? cash(p.actual_cents) : 'failed'}
        </p>
      ))}
    </div>
  );
}

function RunPanel({
  run,
  info,
  refresh,
  edit,
}: {
  run: Run;
  info: Info;
  refresh: () => void;
  edit: () => void;
}) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [decision, setDecision] = useState('');
  useEffect(() => {
    setDecision('');
    setReason('');
  }, [run.review_id, run.status]);
  const [notice, setNotice] = useState('');
  const can = (s: string) => info.rights.includes(s);
  const editable = ['held', 'waiting', 'failed', 'review'].includes(run.status);
  async function act(name: string) {
    setBusy(name);
    setError('');
    setNotice('');
    try {
      if (name === 'export') await downloadEvidence(run.id, 'feeds');
      else {
        const result = await post<Run>(run.id + '/actions/' + name, {
          note: reason,
          review_id: run.review_id,
        });
        setDecision('');
        setReason('');
        refresh();
        setNotice(
          name === 'replay'
            ? 'Replay matched the saved release. ' +
                result.replay?.unique +
                ' unique rows, zero new rows.'
            : 'Decision recorded.',
        );
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy('');
    }
  }
  return (
    <section className="run-panel panel">
      <div className="feed-heading">
        <div>
          <small>
            {run.id} · {run.batch.synthetic ? 'SYNTHETIC' : 'IMPORTED'}
          </small>
          <h2>
            {run.batch.feed} / {run.batch.batch_id}
          </h2>
        </div>
        <Status value={run.status} />
      </div>
      <p>
        {run.batch.source} · {time(run.batch.observed_at)} · {run.count} deliveries
      </p>
      {['queued', 'running'].includes(run.status) && (
        <div className="feed-notice">
          <LoaderCircle className="spin" size={16} />
          Current step · {run.stage}
        </div>
      )}
      {run.status === 'waiting' && (
        <div className="feed-notice">
          Awaiting an independent settlement ledger. Attach a declaration before settlement for a
          new feed.
        </div>
      )}
      {run.error && <div className="feed-notice warn">{run.error}</div>}
      {run.alerts?.map((a) => (
        <div key={a} className="feed-notice warn">
          {a}
        </div>
      ))}
      {run.diagnosis && (
        <>
          <h3>{run.reused ? 'Verified with active mapping' : 'Investigation'}</h3>
          <p>{run.diagnosis.reason}</p>
          <small>Sources · {run.diagnosis.citations.join(' / ')}</small>
        </>
      )}
      {run.declaration && (
        <details>
          <summary>{run.declaration.reference} · vendor declaration</summary>
          <p>{run.declaration.statement}</p>
          <p>
            Valid from {time(run.declaration.effective_from)} until{' '}
            {time(run.declaration.effective_until)}
          </p>
          <RuleList value={run.declaration} />
        </details>
      )}
      {run.summary && (
        <div className="feed-summary">
          <div>
            <small>Previous transform</small>
            <b>
              {run.baseline?.execution_error
                ? 'Failed'
                : cash(run.baseline?.summary.revenue_cents || 0)}
            </b>
          </div>
          <div>
            <small>Checked revenue</small>
            <b>{cash(run.summary.revenue_cents)}</b>
          </div>
          <div>
            <small>Commission</small>
            <b>{cash(run.summary.commission_cents)}</b>
          </div>
          <div>
            <small>Unique rows</small>
            <b>{run.summary.transactions}</b>
          </div>
        </div>
      )}
      {!!run.attempts?.length && (
        <>
          <h3>{run.reused ? 'Active transform' : 'Candidate history'}</h3>
          {run.attempts.map((a, i) => (
            <details key={i} className="run-attempt" open={a.result?.passed === false}>
              <summary>
                <span className={'test-result ' + (a.result?.passed ? 'pass' : 'fail')}>
                  {a.result ? (a.result.passed ? 'Passed' : 'Rejected') : 'Pending'}
                </span>
                {run.reused ? 'Reuse' : 'Attempt ' + (i + 1)} · {a.reason}
              </summary>
              <RuleList value={a.mapping} />
              {a.result && <Attempt report={a.result} />}
            </details>
          ))}
        </>
      )}
      {run.mapping && (
        <>
          <h3>Release mapping</h3>
          <RuleList value={run.mapping} />
        </>
      )}
      {run.plan && (
        <details>
          <summary>Recovery order</summary>
          <p>{run.plan.reason}</p>
          <p>{run.plan.order.join(' → ')}</p>
        </details>
      )}
      {run.status === 'review' && (
        <div className="feed-notice">
          Staging passed. Review the declaration, totals and field mapping before publication.
        </div>
      )}
      {run.postcheck && (
        <p className="postcheck">
          <CheckCircle2 size={16} />
          Release reconciled across {run.postcheck.merchants} merchants and{' '}
          {run.postcheck.transactions} transactions.
        </p>
      )}
      {run.replay && (
        <p>
          Replay · {run.replay.deliveries} deliveries → {run.replay.unique} unique rows → 0 added
        </p>
      )}
      <div className="feed-buttons">
        {run.status === 'review' && can('review') && (
          <>
            <button className="button primary" onClick={() => setDecision('approve')}>
              Approve release
            </button>
            <button className="button secondary" onClick={() => setDecision('reject')}>
              Reject
            </button>
          </>
        )}
        {editable && (can('review') || can('settle')) && (
          <button className="button secondary" onClick={edit}>
            Attach evidence
          </button>
        )}
        {['failed', 'held'].includes(run.status) && can('execute') && (
          <button disabled={!!busy} className="button secondary" onClick={() => act('resume')}>
            Retry checks
          </button>
        )}
        {['failed', 'held'].includes(run.status) && can('execute') && run.mode !== 'local' && (
          <button disabled={!!busy} className="button secondary" onClick={() => act('retry-local')}>
            Retry with local rules
          </button>
        )}
        {run.status === 'published' && can('execute') && (
          <button disabled={!!busy} className="button secondary" onClick={() => act('replay')}>
            Verify batch replay
          </button>
        )}
        {run.active && can('review') && (
          <button className="button secondary" onClick={() => setDecision('rollback')}>
            Roll back release
          </button>
        )}
        {run.status === 'published' && can('import') && (
          <button className="button primary" onClick={edit}>
            Next batch
          </button>
        )}
        {can('export') && (
          <button className="button secondary" disabled={!!busy} onClick={() => act('export')}>
            <Download size={14} />
            Export evidence
          </button>
        )}
      </div>
      {decision && (
        <div className="decision">
          <label>
            {decision === 'rollback'
              ? 'Restore ' + (run.base || 'an empty feed') + ' and its mapping'
              : 'Review decision · ' + decision}
            <textarea
              rows={3}
              aria-label="Decision reason"
              placeholder="Record the reason for your decision"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <div className="feed-buttons">
            <button className="button secondary" onClick={() => setDecision('')}>
              Cancel
            </button>
            <button
              className="button primary"
              disabled={!!busy || reason.trim().length < 8}
              onClick={() => act(decision)}
            >
              Confirm {decision}
            </button>
          </div>
        </div>
      )}
      {error && (
        <div role="alert" className="alert">
          {error}
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
      <h3>Agent activity</h3>
      <p>
        {run.mode === 'local' ? 'Local rules' : run.usage.model} · {run.usage.calls} model calls ·{' '}
        {run.usage.input_tokens + run.usage.output_tokens} tokens ·{' '}
        {run.usage.estimated_cost_usd === null
          ? 'Rate unavailable'
          : 'Estimated $' + run.usage.estimated_cost_usd.toFixed(5)}{' '}
        · {((run.duration_ms || 0) / 1000).toFixed(2)}s to last checkpoint
      </p>
      {run.trace.map((t, i) => (
        <details key={i}>
          <summary>
            {info.agents.find((a) => a.id === t.agent)?.name} · {t.duration_ms} ms ·{' '}
            {t.failure || t.mode}
          </summary>
          <p>{t.output?.reason || t.failure}</p>
        </details>
      ))}
      <details>
        <summary>Audit trail · {run.journal.length} events</summary>
        {run.journal.map((j, i) => (
          <div key={i} className="journal-row">
            <small>
              {time(j.at)} · {j.actor}
            </small>
            <strong>{j.action}</strong>
            <p>{j.detail}</p>
          </div>
        ))}
        {run.sources.map((s) => (
          <p key={s.kind + s.revision}>
            {s.kind} v{s.revision} · {s.actor} · SHA-256 <code>{s.fingerprint}</code>
          </p>
        ))}
      </details>
    </section>
  );
}

export default function Feeds({ registry, enabled }: { registry: boolean; enabled: boolean }) {
  const [info, setInfo] = useState<Info>();
  const [key, setKey] = useState('');
  const [run, setRun] = useState<Run>();
  const [form, setForm] = useState<'new' | 'edit' | ''>('');
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [search, setSearch] = useState('');
  const anchor = useRef<HTMLDivElement>(null);
  const refresh = () => setReload((n) => n + 1);
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await request<Info>('/feeds');
        if (stopped) return;
        setInfo(data);
        const newest = data.runs[0];
        const restored =
          newest?.status === 'rolled_back' &&
          data.feeds.find((f) => f.feed === newest.feed)?.active;
        const selected = key || restored || newest?.id;
        if (selected && !registry) {
          const value = await request<Run>('/feeds/' + selected);
          if (!stopped) setRun(value);
        }
        if (!stopped) setError('');
      } catch (e) {
        if (!stopped) setError(message(e));
      }
      if (!stopped) timer = setTimeout(load, 1200);
    }
    void load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [key, reload, registry]);
  function open(id: string) {
    setForm('');
    setKey(id);
    setRun(undefined);
    refresh();
    anchor.current?.scrollIntoView({ block: 'start' });
  }
  if (
    !info &&
    error === 'Not Found' &&
    ['127.0.0.1:8000', 'localhost:8000'].includes(location.host)
  )
    return (
      <section className="panel padded">
        <h2>This server only runs the simulator</h2>
        <p>
          Data feeds and the agent registry require the v2 service. The Docker workspace uses a
          separate database.
        </p>
        <a
          className="button primary"
          href={'http://127.0.0.1:8010/' + (registry ? '#agents' : '#feeds')}
        >
          Open Docker workspace <ArrowRight size={16} />
        </a>
      </section>
    );
  if (!info) return <section className="panel padded">{error || 'Reading workspace…'}</section>;
  const pending = info.runs.filter((r) =>
    ['held', 'waiting', 'failed', 'review'].includes(r.status),
  ).length;
  const agentIcons = [Radar, Bot, FlaskConical, GitBranch];
  if (registry)
    return (
      <div className="feed-workspace">
        <div className="feed-bar">
          <strong>
            <Bot size={18} />4 roles
          </strong>
          <span>{enabled ? 'OpenAI configured' : 'OpenAI unconfigured'}</span>
          <span>{info.llama ? 'Qwen configured' : 'Local AI unconfigured'}</span>
          <span>Local rules available</span>
          <span>3 proposals per investigation</span>
        </div>
        <div className="agent-grid">
          {info.agents.map((agent, i) => {
            const Icon = agentIcons[i];
            return (
              <article className="agent-card panel" key={agent.id}>
                <div className="feed-heading">
                  <span className="agent-icon">
                    <Icon size={24} />
                  </span>
                  <small>ROLE 0{i + 1}</small>
                </div>
                <h2>{agent.name}</h2>
                <dl>
                  <dt>Reads</dt>
                  <dd>{agent.reads}</dd>
                  <dt>Produces</dt>
                  <dd>{agent.writes}</dd>
                </dl>
                <p>
                  <LockKeyhole size={14} />
                  {agent.boundary}
                </p>
              </article>
            );
          })}
        </div>
        <div className="panel padded">
          <h2>Independent controls</h2>
          <p>
            Monitor → durable queue → restricted mapping executor → settlement validator → release
            controller
          </p>
          <p>
            Only the controller can switch active data and mappings. A new mapping or monitoring
            alert requires reviewer approval. Model calls are capped at ten per delivery.
          </p>
        </div>
      </div>
    );
  return (
    <div className="feed-workspace">
      <div className="feed-bar">
        <strong>
          <span className={info.worker.online ? 'green-dot' : 'amber-dot'} />
          {info.worker.online ? 'Worker online' : 'Waiting for worker'}
        </strong>
        <span>
          {info.user} · {info.role}
        </span>
        <span>{info.inbox ? 'File inbox enabled' : 'API + file upload'}</span>
        <span>{pending} need attention</span>
        {info.rights.includes('import') && (
          <button
            className="button primary"
            onClick={() => {
              setForm('new');
              window.scrollTo(0, 0);
            }}
          >
            <Plus size={15} />
            Import batch
          </button>
        )}
      </div>
      {error && <div className="alert">{error}</div>}
      {info.issues.map((i, n) => (
        <div key={n} className="feed-notice warn">
          {i.source} · {i.issue}
        </div>
      ))}
      {form ? (
        <ImportForm
          key={form === 'edit' ? run?.id : form}
          info={info}
          enabled={enabled}
          initial={form === 'edit' ? run : undefined}
          onFinish={open}
          close={() => setForm('')}
        />
      ) : (
        <>
          {!info.runs.length && (
            <section className="panel feed-empty">
              <ShieldCheck size={36} />
              <h2>Start with a delivery and its settlement</h2>
              <p>
                Load a CSV or JSON batch. A vendor declaration describes what each field means.
                DRIFTGUARD compares every transaction with independent settlement before release.
              </p>
              {info.rights.includes('import') && (
                <button className="button primary" onClick={() => setForm('new')}>
                  Import your first batch <ArrowRight size={14} />
                </button>
              )}
              <p>Choose Load sample in the form for a complete synthetic walkthrough.</p>
            </section>
          )}
          {info.feeds.length > 0 && (
            <section className="panel feed-overview">
              <div className="feed-heading">
                <h2>Published balances</h2>
                <small>USD · {info.feeds.length} FEEDS</small>
              </div>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Feed</th>
                      <th>Active release</th>
                      <th>Transactions</th>
                      <th>Revenue</th>
                      <th>Commission</th>
                    </tr>
                  </thead>
                  <tbody>
                    {info.feeds.map((f) => (
                      <tr key={f.feed}>
                        <td>
                          {f.feed} {f.synthetic ? <small>· SYNTHETIC</small> : null}{' '}
                          {f.stale ? '· Stale' : ''}
                        </td>
                        <td>
                          {f.active ? (
                            <button className="feed-link" onClick={() => open(f.active!)}>
                              {f.active}
                            </button>
                          ) : (
                            'No release'
                          )}
                        </td>
                        <td>{f.dashboard.reduce((n, r) => n + r.transactions, 0)}</td>
                        <td>{cash(f.dashboard.reduce((n, r) => n + r.revenue_cents, 0))}</td>
                        <td>{cash(f.dashboard.reduce((n, r) => n + r.commission_cents, 0))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          <div className="feed-layout" ref={anchor}>
            {info.runs.length > 0 && (
              <section className="panel feed-list">
                <input
                  aria-label="Search deliveries"
                  placeholder="Search feed or batch…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {info.runs
                  .filter((r) =>
                    (r.feed + ' ' + r.batch + ' ' + r.id)
                      .toLowerCase()
                      .includes(search.toLowerCase()),
                  )
                  .map((r) => (
                    <button
                      className={r.id === run?.id ? 'chosen' : ''}
                      key={r.id}
                      onClick={() => open(r.id)}
                    >
                      <strong>
                        {r.feed}
                        <ChevronRight size={14} />
                      </strong>
                      <span>{r.batch}</span>
                      <Status value={r.status} />
                    </button>
                  ))}
              </section>
            )}
            {run && (
              <RunPanel
                key={run.id}
                run={run}
                info={info}
                refresh={refresh}
                edit={() => {
                  setKey(run.id);
                  setForm('edit');
                  window.scrollTo(0, 0);
                }}
              />
            )}
          </div>
        </>
      )}
      <details className="pipeline-meta panel">
        <summary>Deployed lineage · SQL revision {info.lineage.revision.slice(0, 12)}</summary>
        <div className="rulelist">
          {info.lineage.edges.map(([a, b]) => (
            <span key={a + b}>
              <code>{a}</code>
              <ArrowRight size={13} />
              <code>{b}</code>
            </span>
          ))}
        </div>
      </details>
    </div>
  );
}
