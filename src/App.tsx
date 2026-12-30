import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import {
  Activity,
  ArrowDown,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  BookOpen,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Clock3,
  Code2,
  Database,
  FileCheck2,
  FileText,
  FlaskConical,
  GitBranch,
  Layers3,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  Menu,
  MoreHorizontal,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Settings2,
  ShieldCheck,
  ShieldHalf,
  Terminal,
  TriangleAlert,
  Workflow,
  Bot,
  Import,
  X,
  XCircle,
} from 'lucide-react';
import { downloadEvidence, request } from './api';
import Feeds from './Feeds';
import type { Benchmark, Candidate, Incident, Overview, Scenario, Status } from './types';

type Page =
  | 'overview'
  | 'incidents'
  | 'lineage'
  | 'evidence'
  | 'evaluation'
  | 'settings'
  | 'feeds'
  | 'agents';
type DetailTab = 'investigation' | 'patches' | 'data' | 'timeline';
const money = (cents: number) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 2,
  }).format(cents / 100);
const compactMoney = (cents: number) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(cents / 100);
const duration = (ms?: number) =>
  ms == null ? 'In progress' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)}s`;
const time = (value: string) =>
  new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const labels: Record<Status, string> = {
  queued: 'Queued',
  running: 'Investigating',
  recovered: 'Recovered',
  escalated: 'Needs review',
  paused: 'Paused',
  failed: 'Failed',
  rolled_back: 'Rolled back',
};
const scenarioLabels: Record<Scenario, string> = {
  unit_drift: 'Unit drift',
  schema_drift: 'Schema drift',
  ambiguous: 'Ambiguous change',
};

function Badge({ status }: { status: Status }) {
  return (
    <span className={`badge ${status}`}>
      <span className="status-dot" />
      {labels[status]}
    </span>
  );
}
function Empty({
  title,
  text,
  icon = <ShieldCheck size={28} />,
  action,
}: {
  title: string;
  text: string;
  icon?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      {icon}
      <h3>{title}</h3>
      <p>{text}</p>
      {action}
    </div>
  );
}
function SectionHeading({
  eyebrow,
  title,
  children,
}: {
  eyebrow?: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="section-heading">
      <div>
        {eyebrow && <span className="eyebrow">{eyebrow}</span>}
        <h2>{title}</h2>
      </div>
      {children}
    </div>
  );
}

export default function App() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [selected, setSelected] = useState('');
  const selectedRef = useRef('');
  const [incident, setIncident] = useState<Incident | null>(null);
  const [page, setPage] = useState<Page>(
    location.hash === '#feeds' ? 'feeds' : location.hash === '#agents' ? 'agents' : 'overview',
  );
  const operational = page === 'feeds' || page === 'agents';
  const [tab, setTab] = useState<DetailTab>('investigation');
  const [showNew, setShowNew] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [scenario, setScenario] = useState<Scenario>('unit_drift');
  const [fault, setFault] = useState('none');
  const [mode, setMode] = useState('deterministic');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [connected, setConnected] = useState(false);
  const [auth, setAuth] = useState(false);
  const [token, setToken] = useState('');
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [mobile, setMobile] = useState(false);
  const [benchmark, setBenchmark] = useState<Benchmark | null>(null);
  const [attest, setAttest] = useState(false);
  const [unit, setUnit] = useState('minor');
  const [note, setNote] = useState('');
  const [rollback, setRollback] = useState(false);
  const mounted = useRef(true);

  useEffect(() => {
    const sync = () => {
      setPage(
        location.hash === '#feeds' ? 'feeds' : location.hash === '#agents' ? 'agents' : 'overview',
      );
      setMobile(false);
      window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const data = await request<Overview>('/overview');
      if (!mounted.current) return;
      setOverview(data);
      setConnected(true);
      setAuth(false);
      const id = selectedRef.current || data.incidents[0]?.id;
      if (id) {
        if (!selectedRef.current) {
          selectedRef.current = id;
          setSelected(id);
        }
        const detail = await request<Incident>(`/incidents/${id}`);
        if (mounted.current && selectedRef.current === id) setIncident(detail);
      }
    } catch (e) {
      if (!mounted.current) return;
      setConnected(false);
      if ((e as Error).message === 'AUTH_REQUIRED') setAuth(true);
    }
  }, []);
  useEffect(() => {
    mounted.current = true;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      await refresh();
      if (!stopped) timer = setTimeout(poll, 1100);
    };
    void poll();
    return () => {
      mounted.current = false;
      stopped = true;
      clearTimeout(timer);
    };
  }, [refresh]);
  useEffect(() => {
    if (toast) {
      const timer = setTimeout(() => setToast(''), 5000);
      return () => clearTimeout(timer);
    }
  }, [toast]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowNew(false);
        setShowHelp(false);
        setAttest(false);
        setRollback(false);
        setMobile(false);
      }
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, []);

  function select(id: string, navigate = true) {
    selectedRef.current = id;
    setSelected(id);
    setIncident(null);
    setTab('investigation');
    if (navigate) setPage('incidents');
    void refresh();
  }
  function navigate(next: Page) {
    setPage(next);
    history.replaceState(
      null,
      '',
      next === 'feeds' || next === 'agents' ? '#' + next : location.pathname,
    );
    window.scrollTo(0, 0);
    setMobile(false);
  }
  async function action(name: string, callback: () => Promise<void>) {
    if (busy) return;
    setBusy(name);
    setError('');
    try {
      await callback();
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }
  async function create(e: FormEvent) {
    e.preventDefault();
    await action('create', async () => {
      const result = await request<Incident>('/incidents', {
        method: 'POST',
        body: JSON.stringify({ scenario, fault, mode, idempotency_key: crypto.randomUUID() }),
      });
      selectedRef.current = result.id;
      setSelected(result.id);
      setIncident(result);
      setPage('incidents');
      setTab('investigation');
      setShowNew(false);
      setToast('Incident injected. The affected batch is quarantined.');
    });
  }
  async function operate(operation: 'resume' | 'replay' | 'rollback') {
    if (!incident) return;
    await action(operation, async () => {
      await request(`/incidents/${incident.id}/${operation}`, { method: 'POST' });
      setRollback(false);
      setToast(
        operation === 'replay'
          ? 'Replay verified. Zero additional transactions published.'
          : operation === 'rollback'
            ? 'Previous verified version restored.'
            : 'Recovery resumed from its checkpoint.',
      );
    });
  }
  async function submitAttestation(e: FormEvent) {
    e.preventDefault();
    if (!incident) return;
    await action('attest', async () => {
      await request(`/incidents/${incident.id}/attest`, {
        method: 'POST',
        body: JSON.stringify({ unit, note }),
      });
      setAttest(false);
      setNote('');
      setToast('Evidence recorded. Independent validation will run again.');
    });
  }
  const download = () =>
    incident &&
    action('download', async () => {
      await downloadEvidence(incident.id);
      setToast('Evidence bundle downloaded.');
    });

  const incidents = overview?.incidents || [];
  const open = incidents.filter((i) => !['recovered', 'rolled_back'].includes(i.status)).length;
  const recovered = incidents.filter((i) => i.status === 'recovered').length;
  const active = incident && ['queued', 'running'].includes(incident.status);
  const visible = incidents.filter(
    (i) =>
      `${i.id} ${i.title} ${i.scenario}`.toLowerCase().includes(query.toLowerCase()) &&
      (filter === 'all' || i.status === filter),
  );
  const title: Record<Page, string> = {
    overview: 'Pipeline overview',
    incidents: 'Incident workspace',
    lineage: 'Data lineage',
    evidence: 'Evidence library',
    evaluation: 'Evaluation lab',
    settings: 'Workspace settings',
    feeds: 'Data feeds',
    agents: 'Agent registry',
  };

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobile ? 'mobile-open' : ''}`}>
        <a
          href="#"
          className="brand"
          onClick={(e) => {
            e.preventDefault();
            navigate('overview');
          }}
        >
          <span className="brand-mark">
            <ShieldHalf size={25} />
          </span>
          DRIFTGUARD<span className="brand-dot">®</span>
        </a>
        <button className="workspace-switch" onClick={() => navigate('settings')}>
          <span className="workspace-avatar">DG</span>
          <span>
            DRIFTGUARD<small>{operational ? 'Feed workspace' : 'Commerce simulator'}</small>
          </span>
          <ChevronDown size={15} />
        </button>
        <div className="nav-label">OPERATIONS</div>
        <button
          className={`nav-item ${page === 'feeds' ? 'active' : ''}`}
          onClick={() => navigate('feeds')}
        >
          <Import size={18} />
          <span>Data feeds</span>
        </button>
        <button
          className={`nav-item ${page === 'agents' ? 'active' : ''}`}
          onClick={() => navigate('agents')}
        >
          <Bot size={18} />
          <span>Agent registry</span>
        </button>
        <div className="nav-label second-label">SIMULATOR</div>
        <nav aria-label="Main navigation">
          {(
            [
              { id: 'overview', icon: LayoutDashboard, name: 'Overview' },
              { id: 'incidents', icon: Activity, name: 'Incidents' },
              { id: 'lineage', icon: GitBranch, name: 'Data lineage' },
              { id: 'evidence', icon: FileCheck2, name: 'Evidence library' },
            ] as const
          ).map((item) => (
            <button
              className={`nav-item ${page === item.id ? 'active' : ''}`}
              key={item.id}
              onClick={() => navigate(item.id)}
            >
              <item.icon size={18} />
              <span>{item.name}</span>
              {item.id === 'incidents' && open > 0 && <span className="nav-count">{open}</span>}
            </button>
          ))}
        </nav>
        <div className="nav-label second-label">DEVELOPER</div>
        <button
          className={`nav-item ${page === 'evaluation' ? 'active' : ''}`}
          onClick={() => navigate('evaluation')}
        >
          <FlaskConical size={18} />
          <span>Evaluation lab</span>
          <span className="new-label">LAB</span>
        </button>
        <button
          className={`nav-item ${page === 'settings' ? 'active' : ''}`}
          onClick={() => navigate('settings')}
        >
          <Settings2 size={18} />
          <span>Settings</span>
        </button>
        <div className="sidebar-bottom">
          <div className="guard-card">
            <div>
              <span className="signal-dot" />
              Guard is on duty
            </div>
            <p>
              Every repair earns its way
              <br />
              into your pipeline.
            </p>
            <span>
              VERIFY. THEN RECOVER. <ArrowUpRight size={14} />
            </span>
          </div>
          <button className="help-button" onClick={() => setShowHelp(true)}>
            <CircleHelp size={17} />
            Quick start guide
            <ArrowUpRight size={14} />
          </button>
          <div className="profile">
            <span className="profile-avatar">AC</span>
            <div>
              Workspace access
              <small>{operational ? 'Isolated feed data' : 'Synthetic demo environment'}</small>
            </div>
            <MoreHorizontal size={18} />
          </div>
        </div>
      </aside>
      {mobile && (
        <button
          aria-label="Close navigation"
          className="sidebar-backdrop"
          onClick={() => setMobile(false)}
        />
      )}
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumbs">
            <button
              className="mobile-menu icon-button"
              aria-label="Open navigation"
              onClick={() => setMobile(true)}
            >
              <Menu size={20} />
            </button>
            <Workflow size={17} />
            <span>Workspace</span>
            <ChevronRight size={13} />
            <strong>{title[page]}</strong>
          </div>
          <div className="topbar-right">
            <span className="environment">
              <span />
              {operational ? 'FEED WORKSPACE' : 'DEMO ENVIRONMENT'}
            </span>
            <span className="topbar-divider" />
            <button
              className="icon-button"
              aria-label="Open guide"
              onClick={() => setShowHelp(true)}
            >
              <CircleHelp size={18} />
            </button>
            <span className="avatar-small">AC</span>
          </div>
        </header>
        <main>
          {error && (
            <div className="alert error" role="alert">
              <XCircle size={18} />
              <span>
                {error === 'AUTH_REQUIRED' ? 'Your workspace token is missing or invalid.' : error}
              </span>
              <button aria-label="Dismiss error" onClick={() => setError('')}>
                <X size={16} />
              </button>
            </div>
          )}
          {!connected && !auth && (
            <div className="connection-banner">
              <LoaderCircle size={15} className="spin" />
              Connecting to the pipeline service…
              {overview && ' Displaying the last received snapshot.'}
            </div>
          )}
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                <span className="tiny-line" />
                DATA RELIABILITY, WITH RECEIPTS
              </div>
              <h1>{page === 'overview' ? 'Good data. Guarded.' : title[page]}</h1>
              <p>
                {
                  {
                    overview: 'Your pipelines, protected from silent failures.',
                    incidents: 'Trace the cause. Challenge the fix. Recover with confidence.',
                    lineage: 'Follow the impact from source to business outcome.',
                    evidence: 'Every diagnosis and decision, ready for inspection.',
                    evaluation: 'Put recovery decisions to a reproducible test.',
                    settings: 'A clear view of your environment and its boundaries.',
                    feeds:
                      'Import deliveries, reconcile settlement and review releases for each feed.',
                    agents: 'Four specialized roles share one independent acceptance process.',
                  }[page]
                }
              </p>
            </div>
            <div className="heading-actions">
              {operational ? (
                <button
                  className="button secondary"
                  onClick={() => navigate(page === 'feeds' ? 'agents' : 'feeds')}
                >
                  {page === 'feeds' ? <Bot size={16} /> : <Import size={16} />}
                  {page === 'feeds' ? 'View agents' : 'Open feeds'}
                </button>
              ) : page === 'evaluation' ? (
                <button
                  className="button primary"
                  disabled={!!busy || !connected}
                  onClick={() =>
                    action('benchmark', async () => {
                      setBenchmark(await request<Benchmark>('/benchmark', { method: 'POST' }));
                      setToast(
                        'Evaluation complete. Results measured on isolated synthetic fixtures.',
                      );
                    })
                  }
                >
                  {busy === 'benchmark' ? (
                    <LoaderCircle size={16} className="spin" />
                  ) : (
                    <Play size={16} />
                  )}
                  Run evaluation
                </button>
              ) : (
                <>
                  <button
                    className="button secondary desktop-only"
                    onClick={() => navigate('feeds')}
                  >
                    <BookOpen size={16} />
                    Import data
                  </button>
                  <button
                    className="button primary"
                    onClick={() => setShowNew(true)}
                    disabled={!connected}
                  >
                    <Plus size={17} />
                    Simulate incident
                  </button>
                </>
              )}
            </div>
          </div>

          {operational && (
            <Feeds registry={page === 'agents'} enabled={!!overview?.openai_available} />
          )}
          {page === 'overview' && (
            <>
              <div className="hero-strip">
                <div className="hero-shield">
                  <ShieldCheck size={30} />
                </div>
                <div>
                  <span className="hero-kicker">BUILT TO CATCH WHAT SCHEMAS CAN’T</span>
                  <h2>A passing pipeline isn’t always a correct pipeline.</h2>
                  <p>DRIFTGUARD checks the business meaning before a repair goes live.</p>
                </div>
                <div className="hero-graphic" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                  <ShieldCheck size={38} />
                </div>
                <button
                  className="text-button"
                  onClick={() => {
                    setScenario('unit_drift');
                    setShowNew(true);
                  }}
                >
                  See it in action
                  <ArrowUpRight size={17} />
                </button>
              </div>
              <div className="metrics-grid">
                <Metric
                  label="Pipeline health"
                  value={open ? 'Protected' : 'Healthy'}
                  icon={<Activity size={17} />}
                  foot={
                    <>
                      <span className="green-dot" />
                      {open
                        ? `${open} quarantined incident${open > 1 ? 's' : ''}`
                        : 'All published checks passing'}
                    </>
                  }
                  chart="green"
                />
                <Metric
                  label="Open incidents"
                  value={String(open).padStart(2, '0')}
                  icon={<TriangleAlert size={17} />}
                  foot={
                    <>
                      <span className={open ? 'amber-dot' : 'green-dot'} />
                      {open ? 'Isolated from published data' : 'No action needed'}
                    </>
                  }
                  chart="amber"
                />
                <Metric
                  label="Verified recoveries"
                  value={String(recovered).padStart(2, '0')}
                  icon={<ShieldCheck size={17} />}
                  foot={
                    <>
                      <Check size={13} />
                      {recovered ? 'Independently validated' : 'Ready for the first incident'}
                    </>
                  }
                  chart="blue"
                />
                <Metric
                  label="Published revenue"
                  value={compactMoney(overview?.business.revenue_cents || 0)}
                  icon={<BarChart3 size={17} />}
                  foot={
                    <>
                      <Database size={12} />
                      {overview?.business.transactions || 0} verified transactions
                    </>
                  }
                  chart="purple"
                />
              </div>
              <Lineage
                overview={overview}
                incident={incident}
                compact
                onExplore={() => navigate('lineage')}
              />
              <div className="overview-columns">
                <section className="panel incident-list-panel">
                  <SectionHeading title="Recent incidents">
                    <button className="text-button muted" onClick={() => navigate('incidents')}>
                      View all
                      <ArrowRight size={14} />
                    </button>
                  </SectionHeading>
                  {incidents.length === 0 ? (
                    <Empty
                      title="Quiet is a good thing."
                      text="Inject a synthetic incident to watch investigation, verification, and recovery unfold."
                      action={
                        <button className="button secondary small" onClick={() => setShowNew(true)}>
                          Run your first simulation
                          <ArrowRight size={14} />
                        </button>
                      }
                    />
                  ) : (
                    <div className="recent-list">
                      {incidents.slice(0, 4).map((i) => (
                        <button className="recent-row" key={i.id} onClick={() => select(i.id)}>
                          <span className={`incident-symbol ${i.status}`}>
                            <Activity size={18} />
                          </span>
                          <div>
                            <strong>{i.title}</strong>
                            <span>
                              {i.id}
                              <i /> {scenarioLabels[i.scenario]}
                            </span>
                          </div>
                          <Badge status={i.status} />
                          <ChevronRight size={16} />
                        </button>
                      ))}
                    </div>
                  )}
                </section>
                <section className="panel principles">
                  <div className="mini-icon">
                    <FileCheck2 size={19} />
                  </div>
                  <span className="eyebrow">THE DRIFTGUARD STANDARD</span>
                  <h2>
                    Don’t just fix the error.
                    <br />
                    Prove the outcome.
                  </h2>
                  <p>Every candidate is checked against an independent settlement ledger.</p>
                  <div className="principle">
                    <CheckCheck size={17} />
                    <span>Per-transaction verification</span>
                  </div>
                  <div className="principle">
                    <CheckCheck size={17} />
                    <span>Controlled version publication</span>
                  </div>
                  <div className="principle">
                    <CheckCheck size={17} />
                    <span>Inspectable evidence, always</span>
                  </div>
                  <button className="text-button" onClick={() => navigate('evaluation')}>
                    Explore the evaluation lab
                    <ArrowUpRight size={16} />
                  </button>
                </section>
              </div>
            </>
          )}

          {page === 'incidents' && (
            <>
              <section className="panel incident-browser">
                <div className="table-toolbar">
                  <div className="search">
                    <Search size={16} />
                    <input
                      aria-label="Search incidents"
                      placeholder="Search incidents…"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </div>
                  <select
                    aria-label="Filter incident status"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    <option value="all">All statuses</option>
                    {Object.entries(labels).map(([key, value]) => (
                      <option key={key} value={key}>
                        {value}
                      </option>
                    ))}
                  </select>
                  <span className="result-count">
                    {visible.length} incident{visible.length !== 1 && 's'}
                  </span>
                </div>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Incident</th>
                        <th>Category</th>
                        <th>Status</th>
                        <th>Duration</th>
                        <th>Detected</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visible.map((i) => (
                        <tr key={i.id} className={selected === i.id ? 'selected-row' : ''}>
                          <td>
                            <button className="incident-link" onClick={() => select(i.id)}>
                              <span>{i.id}</span>
                              <strong>{i.title}</strong>
                            </button>
                          </td>
                          <td>
                            <span className="category">{scenarioLabels[i.scenario]}</span>
                          </td>
                          <td>
                            <Badge status={i.status} />
                          </td>
                          <td className="mono">{duration(i.duration_ms)}</td>
                          <td className="muted-text">{time(i.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {visible.length === 0 && (
                  <Empty
                    title={
                      incidents.length
                        ? 'No matching incidents'
                        : 'Your incident workspace is ready'
                    }
                    text={
                      incidents.length
                        ? 'Try a different search or status filter.'
                        : 'Simulate a vendor change to start a real recovery run.'
                    }
                  />
                )}
              </section>
              {incident && (
                <section className="panel incident-detail">
                  <div className="detail-heading">
                    <div>
                      <span className="eyebrow mono">
                        {incident.id} <span className="subtle">/ COMMERCE PIPELINE</span>
                      </span>
                      <h2>
                        {incident.title}
                        <Badge status={incident.status} />
                      </h2>
                      <p>
                        {incident.mode === 'openai'
                          ? 'OpenAI proposals + deterministic acceptance checks'
                          : 'Deterministic demo agents · synthetic source data'}
                      </p>
                    </div>
                    <button
                      className="button secondary small"
                      disabled={!!busy}
                      onClick={() => void download()}
                    >
                      <ArrowDownToLine size={15} />
                      Evidence bundle
                    </button>
                  </div>
                  <div className="stage-track">
                    {['investigating', 'proposing', 'validating', 'staging', 'publishing'].map(
                      (s, i) => {
                        const index = [
                          'investigating',
                          'proposing',
                          'validating',
                          'staging',
                          'publishing',
                          'complete',
                        ].indexOf(incident.stage);
                        const done = i < index;
                        const current = i === index;
                        return (
                          <div
                            className={`${done ? 'done' : ''} ${current ? 'current' : ''}`}
                            key={s}
                          >
                            <span>
                              {done ? (
                                <Check size={12} />
                              ) : current && active ? (
                                <LoaderCircle size={12} className="spin" />
                              ) : (
                                i + 1
                              )}
                            </span>
                            {['Investigate', 'Propose', 'Validate', 'Stage', 'Publish'][i]}
                            {i < 4 && <ChevronRight size={13} />}
                          </div>
                        );
                      },
                    )}
                  </div>
                  {incident.status === 'escalated' && (
                    <div className="notice warning">
                      <TriangleAlert size={20} />
                      <div>
                        <strong>Uncertainty is a reason to stop.</strong>
                        <p>{incident.escalation_reason}</p>
                      </div>
                      {incident.scenario === 'ambiguous' && (
                        <button className="button secondary small" onClick={() => setAttest(true)}>
                          Provide evidence
                          <ArrowRight size={14} />
                        </button>
                      )}
                    </div>
                  )}
                  {['paused', 'failed'].includes(incident.status) && (
                    <div className="notice warning">
                      <Clock3 size={20} />
                      <div>
                        <strong>
                          {incident.status === 'paused'
                            ? 'Worker interrupted. Progress is preserved.'
                            : 'The run needs attention.'}
                        </strong>
                        <p>
                          {incident.error ||
                            'The fault injection stopped at a durable checkpoint. Resume to complete recovery.'}
                        </p>
                      </div>
                      <button
                        className="button secondary small"
                        disabled={!!busy}
                        onClick={() => operate('resume')}
                      >
                        <Play size={14} />
                        Resume recovery
                      </button>
                    </div>
                  )}
                  {incident.status === 'recovered' && (
                    <div className="notice success">
                      <ShieldCheck size={20} />
                      <div>
                        <strong>Verified, staged, and recovered.</strong>
                        <p>
                          {incident.after_summary?.transactions} unique transactions published.
                          Previous version retained.
                        </p>
                      </div>
                      <span className="mono version-tag">{incident.published_version}</span>
                    </div>
                  )}
                  {incident.status === 'rolled_back' && (
                    <div className="notice neutral">
                      <RotateCcw size={20} />
                      <div>
                        <strong>Previous verified version restored.</strong>
                        <p>
                          The repaired version and its complete evidence remain available for
                          inspection.
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="detail-tabs" role="tablist" aria-label="Incident details">
                    {(
                      [
                        { id: 'investigation', icon: Search, label: 'Investigation' },
                        { id: 'patches', icon: Code2, label: 'Patch candidates' },
                        { id: 'data', icon: Database, label: 'Data verification' },
                        { id: 'timeline', icon: Clock3, label: 'Audit timeline' },
                      ] as const
                    ).map((t) => (
                      <button
                        role="tab"
                        aria-selected={tab === t.id}
                        className={tab === t.id ? 'active' : ''}
                        key={t.id}
                        onClick={() => setTab(t.id)}
                      >
                        <t.icon size={15} />
                        {t.label}
                        {t.id === 'patches' && <span>{incident.candidates.length}</span>}
                      </button>
                    ))}
                  </div>
                  <div className="detail-content" role="tabpanel">
                    {tab === 'investigation' && <Investigation incident={incident} />}{' '}
                    {tab === 'patches' && (
                      <Patches
                        candidates={incident.candidates}
                        selected={incident.selected_candidate}
                      />
                    )}{' '}
                    {tab === 'data' && <DataVerification incident={incident} />}{' '}
                    {tab === 'timeline' && <Timeline incident={incident} />}
                  </div>
                  <div className="detail-footer">
                    <span>
                      <LockKeyhole size={13} />
                      Independent acceptance rules · commerce-v1
                    </span>
                    <div>
                      {incident.status === 'recovered' && (
                        <>
                          <button
                            className="text-button muted"
                            disabled={!!busy}
                            onClick={() => operate('replay')}
                          >
                            <RefreshCw size={14} />
                            Verify replay {incident.replays > 0 && `(${incident.replays})`}
                          </button>
                          {overview?.active_version === incident.published_version && (
                            <button className="text-button muted" onClick={() => setRollback(true)}>
                              <RotateCcw size={14} />
                              Rollback
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                </section>
              )}
              {!incident && selected && (
                <div className="loading-detail">
                  <LoaderCircle className="spin" size={22} />
                  Loading incident evidence…
                </div>
              )}
            </>
          )}

          {page === 'lineage' && (
            <>
              <Lineage overview={overview} incident={incident} />
              <div className="two-column">
                <section className="panel padded">
                  <SectionHeading title="Recovery order">
                    <span className="label-pill">Dependency-aware</span>
                  </SectionHeading>
                  <div className="recovery-order">
                    {overview?.lineage.recovery_order.map((id, i) => (
                      <div key={id}>
                        <span>{i + 1}</span>
                        <div>
                          <strong>{overview.lineage.nodes.find((n) => n.id === id)?.name}</strong>
                          <p>
                            {id === 'vendor'
                              ? 'Read the immutable quarantined batch'
                              : id === 'dashboard'
                                ? 'Switch the active version in one transaction'
                                : 'Rebuild and verify against the business contract'}
                          </p>
                        </div>
                        {i < 4 && <ArrowDown size={15} />}
                      </div>
                    ))}
                  </div>
                </section>
                <section className="panel padded">
                  <SectionHeading title="Published versions">
                    <Layers3 size={18} />
                  </SectionHeading>
                  <div className="version-list">
                    {overview?.versions.map((v) => (
                      <div key={v.id}>
                        <div>
                          <span className={`version-dot ${v.active ? 'is-active' : ''}`} />
                          <strong className="mono">{v.id}</strong>
                          {v.active && <span className="label-pill green">ACTIVE</span>}
                        </div>
                        <p>
                          {v.summary.transactions} transactions · {money(v.summary.revenue_cents)}
                        </p>
                        <small>
                          {new Date(v.created_at).toLocaleString()}
                          {v.parent_id && ` · parent ${v.parent_id}`}
                        </small>
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            </>
          )}

          {page === 'evidence' && (
            <>
              {incidents.length ? (
                <>
                  <div className="evidence-selector">
                    <label htmlFor="evidence-incident">Evidence for</label>
                    <select
                      id="evidence-incident"
                      value={selected}
                      onChange={(e) => select(e.target.value, false)}
                    >
                      {incidents.map((i) => (
                        <option key={i.id} value={i.id}>
                          {i.id} — {i.title}
                        </option>
                      ))}
                    </select>
                    <button
                      className="button primary small"
                      disabled={!!busy || !incident}
                      onClick={() => void download()}
                    >
                      <ArrowDownToLine size={15} />
                      Download ZIP
                    </button>
                  </div>
                  {incident && (
                    <>
                      <div className="evidence-grid">
                        {incident.evidence.map((e) => (
                          <article className="panel evidence-card" key={e.id}>
                            <div>
                              <span className="file-icon">
                                <FileText size={21} />
                              </span>
                              <span className={`label-pill ${e.trusted ? 'green' : 'amber'}`}>
                                {e.trusted ? 'SOURCE AVAILABLE' : 'INSUFFICIENT'}
                              </span>
                            </div>
                            <span className="eyebrow">
                              {e.id} · {e.kind.replaceAll('_', ' ')}
                            </span>
                            <h3>{e.source}</h3>
                            <p>{e.content}</p>
                            <footer>
                              <Database size={12} />
                              Synthetic source · inspectable content
                            </footer>
                          </article>
                        ))}
                      </div>
                      <section className="panel padded bundle-note">
                        <FileCheck2 size={27} />
                        <div>
                          <h3>The complete chain of evidence.</h3>
                          <p>
                            Your ZIP includes source records, the settlement ledger, the immutable
                            contract, proposed mappings, validation results, lineage, before/after
                            totals, and the audit trail. A SHA-256 manifest lets you check file
                            integrity.
                          </p>
                        </div>
                      </section>
                    </>
                  )}
                </>
              ) : (
                <section className="panel">
                  <Empty
                    title="Evidence starts with an investigation"
                    text="Run a simulation to collect sources, patch decisions, and validation results."
                    action={
                      <button className="button primary small" onClick={() => setShowNew(true)}>
                        Simulate an incident
                      </button>
                    }
                  />
                </section>
              )}
            </>
          )}

          {page === 'evaluation' && (
            <>
              <div className="evaluation-intro">
                <div className="mini-icon">
                  <FlaskConical size={22} />
                </div>
                <div>
                  <h2>Trust is a testable property.</h2>
                  <p>
                    Compare no repair, a naive patch, and DRIFTGUARD across three fixed scenarios.
                    Evaluations run in an isolated database.
                  </p>
                </div>
                <span className="label-pill">SYNTHETIC BENCHMARK</span>
              </div>
              {benchmark ? (
                <>
                  <div className="metrics-grid evaluation-metrics">
                    <Metric
                      label="Correct decisions"
                      value={`${benchmark.summary.correct_decisions}/${benchmark.summary.cases}`}
                      icon={<CheckCheck size={18} />}
                      foot="Recovery or justified escalation"
                    />
                    <Metric
                      label="Wrong candidates accepted"
                      value={String(benchmark.summary.wrong_candidates_accepted)}
                      icon={<ShieldCheck size={18} />}
                      foot="Within this fixture suite"
                    />
                    <Metric
                      label="Candidates rejected"
                      value={String(benchmark.summary.rejected_candidates)}
                      icon={<XCircle size={18} />}
                      foot="Rejected by independent checks"
                    />
                    <Metric
                      label="Evaluation time"
                      value={duration(benchmark.summary.duration_ms)}
                      icon={<Clock3 size={18} />}
                      foot="Deterministic mode · $0 model cost"
                    />
                  </div>
                  <section className="panel">
                    <div className="panel-title">
                      <h2>Decision quality</h2>
                      <span className="muted-text">Measured {time(benchmark.at)}</span>
                    </div>
                    <div className="table-scroll">
                      <table className="benchmark-table">
                        <thead>
                          <tr>
                            <th>Scenario</th>
                            <th>No repair</th>
                            <th>Naive repair</th>
                            <th>DRIFTGUARD</th>
                            <th>Duration</th>
                          </tr>
                        </thead>
                        <tbody>
                          {benchmark.cases.map((c) => (
                            <tr key={c.scenario}>
                              <td>
                                <strong>{scenarioLabels[c.scenario]}</strong>
                              </td>
                              <td>
                                <Outcome good={c.baseline.correct} text={c.baseline.outcome} />
                              </td>
                              <td>
                                <Outcome good={c.naive.correct} text={c.naive.outcome} />
                              </td>
                              <td>
                                <Outcome good={c.driftguard.correct} text={c.driftguard.outcome} />
                              </td>
                              <td className="mono">{duration(c.driftguard.duration_ms)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                  <div className="resilience-grid">
                    {benchmark.resilience.map((r) => (
                      <section className="panel padded" key={r.name}>
                        <Outcome good={r.passed} text={r.name.replaceAll('_', ' ')} />
                        <p>{r.method}</p>
                      </section>
                    ))}
                  </div>
                  <p className="scope-note">
                    <CircleHelp size={16} />
                    {benchmark.limitations}
                  </p>
                </>
              ) : (
                <section className="panel">
                  <Empty
                    title="Compare three recovery strategies"
                    text="Run three synthetic cases to measure repair correctness, escalation and recovery after interruptions."
                    icon={<FlaskConical size={30} />}
                    action={
                      <button
                        className="button primary"
                        disabled={!!busy || !connected}
                        onClick={() =>
                          action('benchmark', async () =>
                            setBenchmark(
                              await request<Benchmark>('/benchmark', { method: 'POST' }),
                            ),
                          )
                        }
                      >
                        {busy === 'benchmark' ? (
                          <LoaderCircle size={15} className="spin" />
                        ) : (
                          <Play size={15} />
                        )}
                        Run evaluation
                      </button>
                    }
                  />
                </section>
              )}
            </>
          )}

          {page === 'settings' && (
            <div className="two-column">
              <section className="panel padded">
                <SectionHeading title="Execution environment" />
                <dl className="settings-list">
                  <div>
                    <dt>Workspace</dt>
                    <dd>Acme Commerce</dd>
                  </div>
                  <div>
                    <dt>Simulator source</dt>
                    <dd>
                      <span className="label-pill amber">SYNTHETIC FIXTURES</span>
                    </dd>
                  </div>
                  <div>
                    <dt>Persistence</dt>
                    <dd>SQLite · WAL · durable checkpoints</dd>
                  </div>
                  <div>
                    <dt>Default agent mode</dt>
                    <dd>Deterministic, no model calls</dd>
                  </div>
                  <div>
                    <dt>OpenAI integration</dt>
                    <dd>
                      {overview?.openai_available
                        ? 'Configured · selectable per run'
                        : 'Not configured'}
                    </dd>
                  </div>
                  <div>
                    <dt>API connection</dt>
                    <dd>
                      <span className={`label-pill ${connected ? 'green' : 'amber'}`}>
                        {connected ? 'CONNECTED' : 'RECONNECTING'}
                      </span>
                    </dd>
                  </div>
                  <div>
                    <dt>Active version</dt>
                    <dd className="mono">{overview?.active_version}</dd>
                  </div>
                </dl>
                <p className="muted-text settings-note">
                  To enable model proposals, configure OPENAI_API_KEY and OPENAI_MODEL on the
                  server. Data feeds support all four model roles. The simulator only requests a
                  Repair Engineer proposal. Acceptance is always deterministic.
                </p>
                <a className="text-button" href="/docs" target="_blank" rel="noreferrer">
                  Explore API documentation
                  <ArrowUpRight size={15} />
                </a>
              </section>
              <section className="panel padded">
                <SectionHeading title="Independent business contract">
                  <LockKeyhole size={17} />
                </SectionHeading>
                <dl className="settings-list">
                  {Object.entries(overview?.contract || {})
                    .filter(([k]) => k !== 'scope')
                    .map(([key, value]) => (
                      <div key={key}>
                        <dt>{key.replaceAll('_', ' ')}</dt>
                        <dd>{String(value)}</dd>
                      </div>
                    ))}
                </dl>
                <div className="notice neutral">
                  <ShieldCheck size={18} />
                  <p>Agents cannot modify this contract, expected results, or acceptance checks.</p>
                </div>
              </section>
            </div>
          )}

          <footer className="page-footer">
            <span>
              <ShieldHalf size={14} />
              DRIFTGUARD<span className="footer-separator">/</span>Built for the meaning behind the
              data.
            </span>
            <span>
              <span className={connected ? 'green-dot' : 'amber-dot'} />
              {connected ? 'Service connected' : 'Reconnecting'}
              <i />
              v2.0
            </span>
          </footer>
        </main>
      </div>
      {toast && (
        <div className="toast" role="status">
          <Check size={17} />
          {toast}
          <button aria-label="Dismiss notification" onClick={() => setToast('')}>
            <X size={14} />
          </button>
        </div>
      )}
      {showNew && (
        <Modal
          title="Give your pipeline a challenge."
          eyebrow="INCIDENT SIMULATOR"
          onClose={() => setShowNew(false)}
        >
          <form onSubmit={create}>
            <p className="modal-description">
              Inject a synthetic vendor change. Watch DRIFTGUARD investigate, challenge its repairs,
              and recover the data.
            </p>
            <div className="scenario-options">
              {overview?.scenarios.map((s) => (
                <label
                  className={`scenario-option ${scenario === s.id ? 'selected' : ''}`}
                  key={s.id}
                >
                  <input
                    type="radio"
                    name="scenario"
                    value={s.id}
                    checked={scenario === s.id}
                    onChange={() => setScenario(s.id)}
                  />
                  <span className="scenario-option-icon">
                    {s.id === 'unit_drift' ? (
                      <BarChart3 size={21} />
                    ) : s.id === 'schema_drift' ? (
                      <Code2 size={21} />
                    ) : (
                      <CircleHelp size={21} />
                    )}
                  </span>
                  <span>
                    <strong>
                      {s.name}
                      <small>{s.label}</small>
                    </strong>
                    <p>{s.description}</p>
                  </span>
                  <span className="radio-check">{scenario === s.id && <Check size={12} />}</span>
                </label>
              ))}
            </div>
            <div className="form-row">
              <label>
                Agent mode
                <select value={mode} onChange={(e) => setMode(e.target.value)}>
                  <option value="deterministic">Deterministic demo</option>
                  <option value="openai" disabled={!overview?.openai_available}>
                    OpenAI proposals{!overview?.openai_available && ' (not configured)'}
                  </option>
                </select>
              </label>
              <label>
                Resilience test
                <select value={fault} onChange={(e) => setFault(e.target.value)}>
                  <option value="none">No fault injection</option>
                  <option value="worker_crash">Worker interruption</option>
                  <option value="tool_timeout">Tool timeout</option>
                </select>
              </label>
            </div>
            <div className="form-note">
              <LockKeyhole size={15} />
              <span>Unverified data is quarantined. Your published version stays protected.</span>
            </div>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            <div className="modal-actions">
              <button type="button" className="button secondary" onClick={() => setShowNew(false)}>
                Cancel
              </button>
              <button type="submit" className="button primary" disabled={!!busy}>
                {busy === 'create' ? (
                  <LoaderCircle size={16} className="spin" />
                ) : (
                  <Play size={16} />
                )}
                Start simulation
              </button>
            </div>
          </form>
        </Modal>
      )}
      {showHelp && operational && (
        <Modal
          title="Review your first delivery"
          eyebrow="DATA FEEDS"
          onClose={() => setShowHelp(false)}
        >
          <div className="guide-steps">
            {[
              [
                'Import a batch',
                'Choose Load sample for synthetic data or provide your own CSV or JSON transactions. Select Qwen for local inference or local rules for offline checks.',
              ],
              [
                'Supply independent evidence',
                'Add the settlement ledger and the vendor declaration for each version. Missing evidence keeps a new feed on hold.',
              ],
              [
                'Check the repair',
                'Inspect each mapping, failed examples, and totals. Confirm the release only after checking the source documents.',
              ],
              [
                'Verify the release',
                'Export the evidence ZIP, verify replay, or restore the prior release. Future batches with the same mapping still require a fresh ledger.',
              ],
            ].map(([heading, detail], i) => (
              <div key={heading}>
                <span>{i + 1}</span>
                <div>
                  <h3>{heading}</h3>
                  <p>{detail}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="modal-actions">
            <button
              className="button primary"
              onClick={() => {
                setShowHelp(false);
                navigate('feeds');
              }}
            >
              Go to data feeds <ArrowRight size={16} />
            </button>
          </div>
        </Modal>
      )}
      {showHelp && !operational && (
        <Modal
          title="A repair has to earn your trust."
          eyebrow="THE 2-MINUTE DEMO"
          onClose={() => setShowHelp(false)}
        >
          <div className="guide-steps">
            {[
              {
                title: 'Inject the 100× revenue spike',
                text: 'The vendor switches from dollars to cents. Legacy deliveries still use dollars.',
              },
              {
                title: 'Watch a plausible fix fail',
                text: 'A batch-wide conversion runs successfully, but per-transaction checks expose incorrect amounts.',
              },
              {
                title: 'Inspect the version-aware repair',
                text: 'The documented mapping passes all seven checks and is published through staging.',
              },
              {
                title: 'Test the boundaries',
                text: 'Replay the batch, restore the previous version, or try an ambiguous change that must escalate.',
              },
            ].map((s, i) => (
              <div key={s.title}>
                <span>{i + 1}</span>
                <div>
                  <h3>{s.title}</h3>
                  <p>{s.text}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="notice neutral">
            <CircleHelp size={18} />
            <p>
              All simulator feeds and documents are synthetic. Default agents are scripted role
              implementations. OpenAI proposals are available when server credentials are
              configured.
            </p>
          </div>
          <div className="modal-actions">
            <button
              className="button primary"
              onClick={() => {
                setShowHelp(false);
                setShowNew(true);
              }}
            >
              Let’s run it
              <ArrowRight size={16} />
            </button>
          </div>
        </Modal>
      )}
      {attest && (
        <Modal
          title="Add the missing evidence."
          eyebrow="HUMAN REVIEW"
          onClose={() => setAttest(false)}
        >
          <form onSubmit={submitAttestation}>
            <p className="modal-description">
              Record a source-backed unit declaration. This restarts independent validation; it
              cannot override a failed business check.
            </p>
            <label className="form-label">
              Attested source unit
              <select value={unit} onChange={(e) => setUnit(e.target.value)}>
                <option value="minor">Minor units — USD cents</option>
                <option value="major">Major units — USD dollars</option>
              </select>
            </label>
            <label className="form-label">
              Source reference and justification
              <textarea
                required
                minLength={20}
                maxLength={2000}
                rows={5}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Reference the vendor confirmation and explain which unit applies to this batch."
              />
            </label>
            <p className="form-note">
              For this synthetic fixture, the settlement records use cents. An incorrect dollar
              attestation will still fail validation.
            </p>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            <div className="modal-actions">
              <button type="button" className="button secondary" onClick={() => setAttest(false)}>
                Cancel
              </button>
              <button
                type="submit"
                className="button primary"
                disabled={!!busy || note.trim().length < 20}
              >
                Record & revalidate
                <ArrowRight size={15} />
              </button>
            </div>
          </form>
        </Modal>
      )}
      {rollback && (
        <Modal
          title="Restore the previous version?"
          eyebrow="CONTROLLED ROLLBACK"
          onClose={() => setRollback(false)}
        >
          <p className="modal-description">
            The active view will return to{' '}
            <strong className="mono">{incident?.previous_version}</strong>. This removes the
            selected batch from published totals. Both versions and the complete evidence remain
            stored.
          </p>
          <div className="modal-actions">
            <button className="button secondary" onClick={() => setRollback(false)}>
              Keep current version
            </button>
            <button className="button danger" disabled={!!busy} onClick={() => operate('rollback')}>
              <RotateCcw size={15} />
              Restore previous version
            </button>
          </div>
        </Modal>
      )}
      {auth && (
        <Modal title="Connect to your workspace." eyebrow="ACCESS TOKEN" onClose={() => {}} locked>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              sessionStorage.setItem('driftguard-token', token);
              void refresh();
            }}
          >
            <p className="modal-description">
              This server requires the workspace token configured by your operator. It is stored
              only for this browser session.
            </p>
            <label className="form-label">
              Workspace token
              <input
                autoComplete="off"
                type="password"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </label>
            <div className="modal-actions">
              <button type="submit" className="button primary">
                Connect
                <ArrowRight size={15} />
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

function Metric({
  label,
  value,
  icon,
  foot,
  chart,
}: {
  label: string;
  value: string;
  icon: ReactNode;
  foot: ReactNode;
  chart?: string;
}) {
  return (
    <section className="metric-card">
      <div className="metric-label">
        {label}
        <span>{icon}</span>
      </div>
      <div className="metric-value">
        {value}
        {chart && (
          <span className={`metric-emblem ${chart}`} aria-hidden="true">
            {icon}
          </span>
        )}
      </div>
      <div className="metric-foot">{foot}</div>
    </section>
  );
}

function Lineage({
  overview,
  incident,
  compact = false,
  onExplore,
}: {
  overview: Overview | null;
  incident: Incident | null;
  compact?: boolean;
  onExplore?: () => void;
}) {
  const Icons = [Database, Code2, BarChart3, Layers3, LayoutDashboard];
  const quarantined = incident && !['recovered', 'rolled_back'].includes(incident.status);
  return (
    <section className={`panel lineage-panel ${compact ? 'compact' : ''}`}>
      <SectionHeading eyebrow="LIVE PIPELINE" title="From source to certainty">
        <div className="lineage-heading-right">
          <span className="pipeline-name">
            <span className="green-dot" />
            commerce_pipeline
          </span>
          {onExplore && (
            <button className="icon-button" aria-label="Explore data lineage" onClick={onExplore}>
              <ArrowUpRight size={17} />
            </button>
          )}
        </div>
      </SectionHeading>
      <div className="lineage-canvas">
        <div
          className="lineage-map"
          aria-label="Vendor feeds transactions, which branch to revenue and commissions, then converge at the dashboard"
        >
          <svg
            className="lineage-edges"
            viewBox="0 0 1000 300"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <defs>
              <marker
                id="edge-arrow"
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="5"
                markerHeight="5"
                orient="auto"
              >
                <path d="M 0 0 L 10 5 L 0 10" fill="none" stroke="currentColor" strokeWidth="1.5" />
              </marker>
            </defs>
            <path d="M 210 150 H 263" />
            <path d="M 473 150 H 500 V 75 H 526" />
            <path d="M 473 150 H 500 V 225 H 526" />
            <path d="M 736 75 H 762 V 150 H 789" />
            <path d="M 736 225 H 762 V 150 H 789" />
            <circle cx="500" cy="150" r="3" />
            <circle cx="762" cy="150" r="3" />
          </svg>
          {(overview?.lineage.nodes || []).map((n, i) => {
            const Icon = Icons[i];
            return (
              <div className={`map-node map-${n.id}`} key={n.id}>
                <div className={`pipeline-node ${quarantined && i === 0 ? 'node-warning' : ''}`}>
                  <div className="node-top">
                    <span>{n.kind}</span>
                    <span className={quarantined && i === 0 ? 'amber-dot' : 'green-dot'} />
                  </div>
                  <div className="node-icon">
                    <Icon size={23} />
                  </div>
                  <strong>{n.name}</strong>
                  <code>{n.table}</code>
                  <div className="node-bottom">
                    {quarantined && i === 0 ? (
                      <>
                        <LockKeyhole size={12} />
                        Batch quarantined
                      </>
                    ) : (
                      <>
                        <Check size={12} />
                        {i === 4 ? 'Verified version' : 'Contract checked'}
                      </>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
        {!compact && (
          <p className="lineage-explanation">
            <GitBranch size={15} />
            Transactions feed revenue and commissions in parallel. Both branches must pass
            verification before the dashboard can publish a new version.
          </p>
        )}
      </div>
      <div className="lineage-legend">
        <span>
          <span className="green-dot" />
          Verified publication
        </span>
        <span>
          <span className="amber-dot" />
          Quarantined source batch
        </span>
        <span className="lineage-version">
          <Layers3 size={13} />
          Active: <code>{overview?.active_version || '—'}</code>
        </span>
      </div>
      {!compact && (
        <div className="edge-list">
          {overview?.lineage.edges.map((e) => (
            <span key={e.source + e.target}>
              {e.source}
              <ArrowRight size={12} />
              {e.target}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}

function Investigation({ incident }: { incident: Incident }) {
  return (
    <div className="investigation-grid">
      <div>
        <div className="subsection-title">
          <Search size={16} />
          <h3>Evidence-backed diagnosis</h3>
          <span className="label-pill">INVESTIGATOR</span>
        </div>
        {incident.investigation ? (
          incident.investigation.hypotheses.map((h, i) => (
            <article className="hypothesis" key={h.cause}>
              <div>
                <span className="hypothesis-number">0{i + 1}</span>
                <h3>{h.cause}</h3>
                <span className={`confidence ${h.confidence > 0.8 ? 'high' : ''}`}>
                  {Math.round(h.confidence * 100)}%<small>rule score</small>
                </span>
              </div>
              <p>{h.finding}</p>
              <div className="evidence-references">
                {h.evidence_ids.map((id) => (
                  <a key={id} href={`#source-${id}`}>
                    <FileText size={11} />
                    {id}
                  </a>
                ))}
              </div>
            </article>
          ))
        ) : (
          <div className="pending-note">
            <LoaderCircle size={18} className="spin" />
            Collecting the source contract, schema, and logs…
          </div>
        )}
        <div className="subsection-title challenge-title">
          <FlaskConical size={16} />
          <h3>Adversarial cases</h3>
          <span className="label-pill">CHALLENGER</span>
        </div>
        <div className="challenge-list">
          {incident.challenges?.map((c) => (
            <div key={c.transaction_id}>
              <span>
                <code>{c.transaction_id.split('-TX-')[1]}</code>
                <strong>{c.reason}</strong>
              </span>
              <code>{c.raw_value}</code>
            </div>
          ))}
        </div>
      </div>
      <div>
        <div className="subsection-title">
          <FileText size={16} />
          <h3>Source evidence</h3>
          <span className="count-pill">{incident.evidence.length}</span>
        </div>
        <div className="source-list">
          {incident.evidence.map((e) => (
            <details key={e.id} id={`source-${e.id}`} open={e.id === 'EV-04'}>
              <summary>
                <span className={`source-type ${!e.trusted ? 'untrusted' : ''}`}>
                  <FileText size={15} />
                </span>
                <div>
                  <strong>{e.source.split('/').pop()}</strong>
                  <span>
                    {e.id} · {e.kind.replaceAll('_', ' ')}
                  </span>
                </div>
                <ChevronDown size={14} />
              </summary>
              <p>{e.content}</p>
            </details>
          ))}
        </div>
        <div className="bounded-proof">
          <ShieldCheck size={19} />
          <div>
            <strong>Bounded proof. Transparent evidence.</strong>
            <p>
              Checks establish correctness for these fixtures and contracts, not every possible
              future input.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

function Patches({ candidates, selected }: { candidates: Candidate[]; selected?: string }) {
  const [expanded, setExpanded] = useState('');
  return candidates.length ? (
    <div className="patches">
      {candidates.map((c) => (
        <article className={`patch-card ${c.status}`} key={c.id}>
          <div className="patch-header">
            <span className="patch-status-icon">
              {c.status === 'accepted' ? (
                <ShieldCheck size={20} />
              ) : c.status === 'rejected' ? (
                <XCircle size={20} />
              ) : (
                <Clock3 size={20} />
              )}
            </span>
            <div>
              <span className="eyebrow mono">
                {c.id} · {c.origin === 'openai' ? 'MODEL PROPOSAL' : 'DETERMINISTIC PROPOSAL'}
              </span>
              <h3>{c.name}</h3>
            </div>
            <span
              className={`label-pill ${c.status === 'accepted' ? 'green' : c.status === 'rejected' ? 'red' : ''}`}
            >
              {c.id === selected ? 'SELECTED' : c.status.toUpperCase()}
            </span>
          </div>
          <p className="patch-rationale">{c.rationale}</p>
          <pre className="code-block">
            <code>{c.sql}</code>
          </pre>
          {c.validation && (
            <>
              <div className="patch-verdict">
                <span>
                  <Terminal size={14} />
                  {c.validation.execution_succeeded ? 'Execution succeeded' : 'Execution failed'}
                </span>
                <span className={c.validation.passed ? 'good-text' : 'bad-text'}>
                  {c.validation.passed ? <CheckCheck size={14} /> : <XCircle size={14} />}{' '}
                  {c.validation.passed ? 'Business meaning verified' : 'Business checks rejected'}
                </span>
              </div>
              <div className="check-grid">
                {c.validation.checks.map((check) => (
                  <div
                    key={check.id}
                    title={check.detail}
                    className={check.passed ? 'check-pass' : 'check-fail'}
                  >
                    {check.passed ? <Check size={13} /> : <X size={13} />} {check.name}
                  </div>
                ))}
              </div>
              {c.validation.execution_error && (
                <div className="execution-error">{c.validation.execution_error}</div>
              )}
              {c.validation.mismatch_count > 0 && (
                <>
                  <button
                    className="counterexample-toggle"
                    onClick={() => setExpanded(expanded === c.id ? '' : c.id)}
                  >
                    <TriangleAlert size={14} />
                    {c.validation.mismatch_count} counterexamples found
                    <ChevronDown size={14} />
                  </button>
                  {expanded === c.id && (
                    <div className="table-scroll">
                      <table className="counterexample-table">
                        <thead>
                          <tr>
                            <th>Transaction</th>
                            <th>Expected amount</th>
                            <th>Actual amount</th>
                            <th>Expected commission</th>
                            <th>Actual commission</th>
                          </tr>
                        </thead>
                        <tbody>
                          {c.validation.mismatches.map((m) => (
                            <tr key={m.transaction_id}>
                              <td className="mono">TX-{m.transaction_id.split('-TX-')[1]}</td>
                              <td>{money(m.expected.amount_cents)}</td>
                              <td className="bad-text">
                                {m.actual ? money(m.actual.amount_cents) : 'Missing'}
                              </td>
                              <td>{money(m.expected.commission_cents)}</td>
                              <td>{m.actual ? money(m.actual.commission_cents) : 'Missing'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </article>
      ))}
    </div>
  ) : (
    <Empty
      title="The engineer is gathering evidence"
      text="Restricted mapping proposals will appear after investigation."
      icon={<Code2 size={28} />}
    />
  );
}

function DataVerification({ incident }: { incident: Incident }) {
  const [search, setSearch] = useState('');
  const candidate = incident.candidates.find((c) => c.id === incident.selected_candidate);
  const verified = candidate?.validation?.passed;
  return (
    <div>
      <div className="data-summary">
        <div>
          <span>Original transformation</span>
          <strong className="bad-text">
            {incident.baseline.execution_succeeded
              ? money(incident.before_summary.revenue_cents)
              : 'Execution error'}
          </strong>
          <small>{incident.before_summary.transactions} output transactions</small>
        </div>
        <ArrowRight size={24} />
        <div>
          <span>Independent settlement ledger</span>
          <strong>{money(incident.expected_summary.revenue_cents)}</strong>
          <small>{incident.expected_summary.transactions} expected transactions</small>
        </div>
        <ArrowRight size={24} />
        <div>
          <span>Verified staged result</span>
          <strong className="good-text">
            {incident.after_summary
              ? money(incident.after_summary.revenue_cents)
              : 'Awaiting recovery'}
          </strong>
          <small>
            {incident.after_summary
              ? `${incident.after_summary.transactions} unique transactions`
              : 'No unverified publication'}
          </small>
        </div>
      </div>
      <div className="table-toolbar data-toolbar">
        <div>
          <h3>Transaction-level reconciliation</h3>
          <p>Includes zero values, refunds, delivery retries, and rounding boundaries.</p>
        </div>
        <div className="search">
          <Search size={15} />
          <input
            aria-label="Search transactions"
            placeholder="Find a transaction…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Transaction</th>
              <th>Merchant</th>
              <th>Raw value</th>
              <th>Version</th>
              <th>Expected revenue</th>
              <th>Commission</th>
              <th>Verification</th>
            </tr>
          </thead>
          <tbody>
            {incident.ledger
              .filter((r) =>
                `${r.transaction_id} ${r.merchant}`.toLowerCase().includes(search.toLowerCase()),
              )
              .map((r) => {
                const raw = incident.raw.find((v) => v.transaction_id === r.transaction_id);
                return (
                  <tr key={r.transaction_id}>
                    <td className="mono">TX-{r.transaction_id.split('-TX-')[1]}</td>
                    <td>{r.merchant}</td>
                    <td className="mono">{raw?.amount || raw?.gross_amount}</td>
                    <td>
                      <span className="label-pill">{raw?.schema_version}</span>
                    </td>
                    <td className={r.amount_cents < 0 ? 'bad-text' : ''}>
                      {money(r.amount_cents)}
                    </td>
                    <td>{money(r.commission_cents)}</td>
                    <td>
                      {verified ? (
                        <span className="good-text row-verdict">
                          <Check size={13} />
                          Matched
                        </span>
                      ) : (
                        <span className="muted-text">Pending</span>
                      )}
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
      {incident.replay_proof && (
        <div className="notice success">
          <RefreshCw size={18} />
          <p>
            Replay proof: {incident.replay_proof.input_deliveries} input deliveries →{' '}
            {incident.replay_proof.output_transactions} unique transactions →{' '}
            {incident.replay_proof.additional_published_rows} additional published rows.
          </p>
        </div>
      )}
    </div>
  );
}

function Timeline({ incident }: { incident: Incident }) {
  return (
    <div className="timeline-layout">
      <div className="timeline">
        {incident.events.map((e) => (
          <div className={`timeline-item ${e.level}`} key={e.seq}>
            <span className="timeline-marker">
              {e.level === 'success' ? (
                <Check size={12} />
              ) : e.level === 'warning' ? (
                <TriangleAlert size={11} />
              ) : (
                <Activity size={11} />
              )}
            </span>
            <div>
              <div className="timeline-meta">
                <strong>{e.role}</strong>
                <time>{time(e.at)}</time>
                <span>#{e.seq}</span>
              </div>
              <p>{e.message}</p>
            </div>
          </div>
        ))}
      </div>
      <aside className="run-metrics">
        <h3>Run telemetry</h3>
        <dl>
          <div>
            <dt>Elapsed</dt>
            <dd>{duration(incident.duration_ms)}</dd>
          </div>
          <div>
            <dt>Candidate evaluations</dt>
            <dd>{incident.attempts}</dd>
          </div>
          <div>
            <dt>Retries / resumes</dt>
            <dd>{incident.retry_count}</dd>
          </div>
          <div>
            <dt>Replay checks</dt>
            <dd>{incident.replays}</dd>
          </div>
          <div>
            <dt>Proposal provider</dt>
            <dd>{incident.usage.provider}</dd>
          </div>
          <div>
            <dt>Model</dt>
            <dd>{incident.usage.model || 'None'}</dd>
          </div>
          <div>
            <dt>Tokens in / out</dt>
            <dd>
              {incident.usage.input_tokens} / {incident.usage.output_tokens}
            </dd>
          </div>
          <div>
            <dt>Estimated model cost</dt>
            <dd>
              {incident.usage.estimated_cost_usd === null
                ? 'Rates not configured'
                : '$' + incident.usage.estimated_cost_usd.toFixed(5)}
            </dd>
          </div>
        </dl>
      </aside>
    </div>
  );
}

function Outcome({ good, text }: { good: boolean; text: string }) {
  return (
    <span className={`outcome ${good ? 'good-text' : 'bad-text'}`}>
      {good ? <CheckCheck size={16} /> : <XCircle size={15} />}
      <span>{text}</span>
    </span>
  );
}

function Modal({
  title,
  eyebrow,
  children,
  onClose,
  locked = false,
}: {
  title: string;
  eyebrow: string;
  children: ReactNode;
  onClose: () => void;
  locked?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusable = () => [
      ...(ref.current?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input, select, textarea, a[href]',
      ) || []),
    ];
    focusable()[0]?.focus();
    function trap(e: KeyboardEvent) {
      if (e.key === 'Tab') {
        const items = focusable();
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    }
    document.addEventListener('keydown', trap);
    return () => {
      document.body.style.overflow = oldOverflow;
      document.removeEventListener('keydown', trap);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !locked) closeRef.current();
      }}
    >
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
        ref={ref}
      >
        <div className="modal-header">
          <span className="eyebrow">{eyebrow}</span>
          {!locked && (
            <button className="icon-button" aria-label="Close dialog" onClick={onClose}>
              <X size={19} />
            </button>
          )}
        </div>
        <h2 id="modal-title">{title}</h2>
        {children}
      </div>
    </div>
  );
}
