# DRIFTGUARD · AI Data Incident Engineer

A vendor sends `540` cents. The pipeline reads `540` dollars. Every job succeeds, yet a sale worth **USD 5.40** appears as **USD 540.00** on the dashboard.

DRIFTGUARD catches this kind of error before publication. Four agents investigate changes in field names and units, propose repairs, and challenge those repairs. An independent validator checks each transaction against a separate settlement ledger. A reviewer approves new mappings before they go live.

[Quick start](#quick-start) · [Run the demo](#run-the-demo) · [Cara cepat](#cara-cepat) · [Architecture](docs/ARCHITECTURE.md) · [Test results](#verification)

<p align="center">
  <img src="Devpost/DRIFTGUARD-Thumbnail-16x9.png" alt="DRIFTGUARD, AI Data Incident Engineer" width="680">
</p>

## Quick start

From the project root, choose **one** of the following paths. The first build needs internet access to fetch dependencies. Neither local mode requires an API key.

### Docker with local rules

Run Docker Desktop or Docker Engine with Compose v2. Docker builds the frontend and starts the API and worker. You do not need Python or Node.js on the host for this path.

```sh
docker compose up -d --build --wait
```

Open **[Data feeds](http://127.0.0.1:8010/#feeds)** and select **Local rules** when importing. This mode runs deterministic checks without model calls.

### Docker with local AI

On Windows, start Docker Desktop and make sure `python` points to Python 3.12. Run the PowerShell launcher.

```powershell
.\scripts\start-stack.ps1
```

The launcher downloads the pinned Qwen2.5-0.5B-Instruct model on first use (about 491 MB), verifies its SHA-256 digest, and starts llama.cpp, the API and the worker. Choose **Qwen · local AI** in the import form. The default selection is **Local rules**.

One local model serves all four agent roles. Each role chooses from a set of allowed actions. Open **Agent activity** on a batch to inspect the decisions and model call counts.

<details>
<summary>Linux and macOS with local AI</summary>

Use Python 3.12 and Docker Compose v2. Run these commands in the same shell.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.setup_model
mkdir -p data/inbox/batch data/inbox/declaration data/inbox/ledger
DRIFTGUARD_LLAMA_URL=http://inference:8080 docker compose --profile ai up -d --build --wait
```

Use the same environment setting when recreating the API and worker with the AI profile.

</details>

### Check the services

| Local page | What to look for |
| --- | --- |
| [Data feeds](http://127.0.0.1:8010/#feeds) | **Worker online**, imports, investigations and published balances |
| [Agent registry](http://127.0.0.1:8010/#agents) | Four roles, their inputs and permissions |
| [Health](http://127.0.0.1:8010/api/health) | `status` is `ok` and `worker_running` is `true` |
| [Interactive API](http://127.0.0.1:8010/docs) | Request schemas and endpoints |
| [Simulator](http://127.0.0.1:8010/) | Three scripted incidents and the Evaluation lab |

These links use the default Docker port on your own computer. To check containers, run `docker compose --profile ai ps`. To stop them while keeping the database, run `docker compose --profile ai stop`. Restart with your original launch command.

> **Local access** — Without configured credentials, everyone who can reach the API has admin access. Use synthetic data for the first run. Configure access controls before sharing the service or importing sensitive records.

## Run the demo

1. In **Data feeds**, select **Import batch → Load sample**. Keep **Synthetic data** checked. The sample includes a vendor batch, a settlement ledger and a vendor declaration.
2. Choose **Local rules** for a repeatable walkthrough or **Qwen · local AI** for local inference. Select **Submit batch**.
3. Open **Candidate history**. Compare the failed checks with the proposed mapping. Version A stores dollars in `gross`. Version B stores cents in `payment.total`.
4. At **Review required**, compare the staged results with the table below. If they match, select **Approve release**, record your reason and select **Confirm approve**.
5. Select **Verify batch replay**. Reprocessing two copies should add **zero rows**. Select **Export evidence** to inspect the inputs, candidate history, checks, agent decisions and release record.
6. Select **Next batch → Load follow-up sample** and submit it. If the new ledger matches the approved mapping, the declaration still applies and there are no alerts, the worker can publish without additional model calls. **Roll back release** on this second batch restores the first release and its mapping.

| Expected result | First release | After the follow-up | After rollback |
| --- | ---: | ---: | ---: |
| Unique transactions | 3 | 6 | 3 |
| Revenue | $755.20 | $1,510.40 | $755.20 |
| Commission | $56.64 | $113.28 | $56.64 |

The first batch has four deliveries. One is an identical retry. The three unique amounts are `$750.00`, `$5.40` and `−$0.20`. Commission is calculated at **7.5% per transaction** with `ROUND_HALF_UP` rounding.

**Try a failure case.** Load a fresh sample, clear **Declaration JSON** and submit it with its ledger. A new feed should stop at **Needs evidence**. Use **Attach evidence** to supply the matching declaration. For a guided fault simulation, open **Simulator → Simulate incident**. Simulator data and imported feed releases are separate.

## How a repair reaches the dashboard

```mermaid
flowchart LR
    A[Vendor batch] --> B[Check active mapping]
    L[Settlement ledger] --> B
    D[Vendor declaration] --> B
    B -->|Drift| C[Investigate and propose]
    C --> V[Validate each transaction]
    B -->|Approved mapping still applies| V
    V -->|Failed probe| C
    V -->|Unresolved conflict| H[Hold for evidence]
    V -->|Passed| S[Stage results]
    S -->|New rules or alert| R[Reviewer]
    S -->|Approved reuse| P[Reconcile SQL views]
    R -->|Approved| P
    P -->|Commit| F[Active release]
```

| Agent | Responsibility | Authority limit |
| --- | --- | --- |
| **Investigator** | Compares schema, existing rules, vendor evidence and failed checks | Cannot authorize a missing unit declaration |
| **Repair Engineer** | Proposes a field path and unit for each version | Cannot execute arbitrary SQL or edit the ledger |
| **Challenger** | Adds cases for refunds, rounding and amount limits | Cannot change expected values or remove mandatory tests |
| **Recovery Planner** | Orders transaction, revenue, commission and dashboard checks | Cannot approve or publish a release |

The worker persists checkpoints and limits each investigation to three repair attempts. The controller rechecks the staging data, evidence and active parent before committing a release. If reconciliation fails, the previous release stays active. See the [agent registry](docs/AGENT-REGISTRY.md) and [architecture](docs/ARCHITECTURE.md) for the implementation.

## Bring your own data

Use **Data feeds** for CSV, JSON or API imports. To practice with files, open **Import batch**, use a new feed and batch ID, enter distinct vendor and settlement references, and mark the example as synthetic.

| Form field | Example | Required information |
| --- | --- | --- |
| Vendor transactions | [orders.csv](examples/orders.csv) | Transaction ID, merchant, currency, schema version and amount field |
| Settlement rows | [settlement.csv](examples/settlement.csv) | One row per transaction ID, amount and commission in integer cents |
| Declaration JSON | [declaration.json](examples/declaration.json) | Source reference, statement, validity interval and rules per version |

The CSV example keeps the field name `gross` for both versions. The built-in sample uses a nested path for version B. Use the declaration that belongs to your input.

- **Scope** — One USD commerce pipeline, up to 5,000 rows and 24 schema versions per batch. Use decimal strings for dollars, integers for cents and JSON for nested fields.
- **Evidence** — The sender supplies the declaration and settlement records. DRIFTGUARD does not fetch or authenticate bank statements. A missing ledger leaves the batch waiting.
- **Automation** — The worker reads JSON from `data/inbox/batch/`, `data/inbox/declaration/` and `data/inbox/ledger/` in Docker. The inbox accepts local rules only. Restrict write access to trusted producers.
- **Exports** — Evidence ZIPs include the raw transactions and ledger. Keep them private. Checksums let reviewers compare contents with the manifest.

See [Operations](docs/OPERATIONS.md) for JSON envelopes, API actions, reviewer permissions, retry behavior and backup procedures.

## Configuration

Defaults work for a local demo. For overrides, copy [.env.example](.env.example) to `.env` if you do not already have one. Keep real credentials out of the template. Compose and the start scripts read `.env`. Direct `python -m backend` reads the process environment.

| Setting | Purpose |
| --- | --- |
| `DRIFTGUARD_HTTP_PORT` | Docker host port, default `8010`. The Windows stack launcher takes `-Port` instead |
| `DRIFTGUARD_LLAMA_URL` | Model server, `http://inference:8080` inside Compose or `http://127.0.0.1:8096` from a native API |
| `OPENAI_API_KEY` and `OPENAI_MODEL` | Optional OpenAI mode. Set both on the API and worker. This mode sends schema profiles and vendor declaration text to OpenAI |
| `DRIFTGUARD_FRESH_HOURS` | Delay before a feed is flagged as stale, default `24` hours |
| `DRIFTGUARD_ACCOUNTS` | Named accounts with `admin`, `operator`, `settlement`, `reviewer` or `viewer` roles |
| `DRIFTGUARD_API_TOKEN` | Optional single admin token. Use unique ASCII credentials of at least 24 characters |
| `DRIFTGUARD_ENV` | Setting `production` requires credentials at startup |

Docker stores SQLite in the `driftguard-data` volume. Native runs default to `data/driftguard.sqlite3`. The two installations have separate histories. Back up the correct database before moving or replacing it.

## Development

The UI uses React, TypeScript and Vite. FastAPI serves the built UI and API. The worker runs in a separate container under Compose and inside the native application by default.

| To inspect | Start here |
| --- | --- |
| Import and review screens | [Feeds.tsx](src/Feeds.tsx) and [API client](src/api.ts) |
| Permissions and HTTP endpoints | [Feed router](backend/feeds.py) |
| Agent prompts and allowed decisions | [Agent team](backend/team.py) and [Qwen adapter](backend/local_ai.py) |
| Input checks and reconciliation | [Contracts](backend/contracts.py) and [business rules](backend/domain.py) |
| Recovery, rollback and active versions | [Worker](backend/worker.py), [operations](backend/operations.py) and [SQL views](backend/operations.sql) |

### Native startup

Use Python 3.12, Node.js 24 and npm. The launchers install dependencies, build the frontend and start the server on [port 8000](http://127.0.0.1:8000/#feeds) by default.

| Environment | Command |
| --- | --- |
| Windows PowerShell | `.\scripts\start.ps1` |
| Windows with a different port | `.\scripts\start.ps1 -Port 8080` |
| Windows with Docker-hosted Qwen | `.\scripts\start.ps1 -LocalAI` |
| Linux or macOS | `sh scripts/start.sh` |

For UI development, keep the native backend on port `8000` and run `npm run dev` in another terminal. [Vite](vite.config.ts) proxies `/api` to that port.

### Verification

Create and activate a virtual environment before running the tests. On Windows use `python -m venv .venv` followed by `.\.venv\Scripts\Activate.ps1`. On Linux or macOS use `python3 -m venv .venv` followed by `source .venv/bin/activate`.

```sh
python -m pip install -r requirements-dev.txt
npm ci
npm run build
python -m pytest -q
npx playwright install chromium
npm run test:e2e
python -m scripts.benchmark --output artifacts/benchmark.json
python -m scripts.evaluate_feeds
```

Playwright starts a separate server on port `8011` with `artifacts/e2e.sqlite3`. The [CI workflow](.github/workflows/ci.yml) runs deterministic tests without external model credentials.

| Recorded check | Observed result |
| --- | --- |
| [Backend and browser tests](docs/VERIFICATION.md) | 63 backend tests and 8 Chromium tests passed |
| [Generated feed evaluation](docs/feed-evaluation.json) | Local rules published 8 valid batches and held 24 problematic batches. No incorrect releases in these 32 cases |
| [Live Qwen run](docs/local-ai-results.json) | Four roles, eight calls, two rejected mappings and one accepted mapping |
| [Simulator benchmark](docs/benchmark-results.json) | Two documented changes recovered and one ambiguous case escalated |

These are recorded synthetic tests. Qwen can choose a different sequence on another run. The OpenAI adapter was tested with mocked responses. Production load and external bank or warehouse connections have not been verified.

To repeat the live Qwen test on a **disposable, unauthenticated local instance**, run `node scripts/smoke-live.mjs 8010` after installing Chromium. It creates a synthetic feed, approves the verified example and rolls back the second release. The first release stays in that instance.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Only the simulator appears | Open [Data feeds](http://127.0.0.1:8010/#feeds) on the v2 Docker service |
| Worker offline | Check `docker compose logs --tail 60 worker` and the health endpoint |
| Qwen unavailable | Start the AI profile using the instructions above. Check `docker compose --profile ai logs --tail 60 inference` |
| Awaiting settlement or Needs evidence | Attach the correct ledger and a declaration covering every version at the observation time |
| Approval fails with HTTP 409 | Refresh the run and review the current staging data before approving again |

## Cara cepat

Dari folder proyek, jalankan `docker compose up -d --build --wait` untuk mencoba aturan lokal. Untuk menggunakan Qwen di Windows, jalankan `.\scripts\start-stack.ps1` dengan Docker Desktop aktif dan Python 3.12 tersedia.

Buka [Data feeds](http://127.0.0.1:8010/#feeds), pilih **Import batch → Load sample**, tentukan mode agen, lalu klik **Submit batch**. Sebelum menyetujui rilis, cocokkan **3 transaksi**, **omzet US$755,20**, dan **komisi US$56,64** dengan ledger.

[Panduan demo](docs/DEMO.md) · [Panduan operasi](docs/OPERATIONS.md) · [Peran agen](docs/AGENT-REGISTRY.md) · [Laporan pengujian](docs/VERIFICATION.md)
