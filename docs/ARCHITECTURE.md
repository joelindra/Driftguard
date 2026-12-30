# Arsitektur DRIFTGUARD

## Alur operasional Data feeds

```mermaid
flowchart TD
    Files[CSV atau JSON melalui UI] --> API[FastAPI]
    API --> Q[(SQLite WAL)]
    Inbox[Folder batch dan bukti] --> Worker
    Worker[Worker dengan checkpoint] <--> Q
    Worker --> Monitor[Profil dan rekonsiliasi awal]
    Monitor -->|Mapping aktif cocok| Stage[Verifikasi staging]
    Monitor -->|Perubahan atau konflik| I[Investigator]
    I -->|Bukti kurang| Hold[Tahan dan minta bukti]
    I -->|Bukti cukup| R[Repair Engineer]
    R --> C[Challenger]
    C --> Validate[Executor dan validator]
    Validate -->|Contoh yang membantah| R
    Validate -->|Batas tercapai atau konflik ledger| Hold
    Validate -->|Lulus| P[Recovery Planner]
    P --> Stage
    Stage -->|Perubahan atau alarm| Review[Reviewer]
    Review -->|Ditolak| Hold
    Review -->|Disetujui| Release[Controller]
    Stage -->|Aturan aktif tanpa alarm| Release
    Release --> Check[Periksa seluruh view dan settlement]
    Check -->|Gagal| Hold
    Check -->|Commit| Head[Versi aktif dan dashboard]
```

**Penyimpanan.** [operations.sql](../backend/operations.sql) memisahkan `imports`, revisi bukti `references_in`, `jobs`, `journal`, `stage_import`, `settled_import`, `releases` dan `feed_heads` dari tabel simulator. Rilis menyimpan partisi baru dan tautan ke induk. `feed_history` memilih rantai versi aktif. Rollback mengembalikan satu pointer per feed sehingga data dan aturan berubah bersama.

**Kontrol transaksi.** [operations.py](../backend/operations.py) mencadangkan panggilan model dan mengunci satu tahap melalui lease 60 detik. Inferensi berlangsung di luar transaksi tulis. Hanya worker dengan token klaim yang masih berlaku dapat menyimpan hasil. Perubahan versi induk atau revisi SQL memicu pemeriksaan ulang. Identitas persetujuan mencakup bukti, hash staging, aturan, graf, rencana, alarm dan revisi investigasi.

**Rekonsiliasi akhir.** Graf dibaca dari definisi view SQLite lokal. Pembacaan ini dirancang untuk empat view proyek. Pada transaksi publikasi, controller memeriksa kembali baris dan ledger, menolak ID transaksi yang sudah aktif lalu memperbarui pointer sementara. View transaksi, omzet, komisi dan dashboard harus cocok dengan settlement seluruh rantai aktif. Kegagalan membatalkan perubahan sebelum commit. Beban rekonsiliasi naik seiring panjang riwayat.

**Batas agen.** [Daftar agen](AGENT-REGISTRY.md) merinci tiga mode yang menggunakan kontrak sama. Output model berupa data terstruktur. Kode eksekusi dibatasi pada mapping dan kueri tetap. Empat peran berjalan dalam satu worker. Input tidak mempunyai label skenario. Kebenaran sumber dan deklarasi tetap bergantung pada pihak yang mengirimkannya.

---

# Simulator sintetis

Bagian berikut khusus menu Simulator dan endpoint `/api/incidents`. Mode OpenAI pada simulator hanya menambahkan satu usulan perbaikan. Untuk menjalankan keempat peran dengan model, gunakan Data feeds.

## Data path

```mermaid
flowchart LR
    V[Immutable vendor events] --> T[Restricted mapping interpreter]
    T --> R[Revenue view]
    T --> C[Commission view]
    R --> D[Dashboard view]
    C --> D
    L[Independent immutable settlement ledger] --> Q[Deterministic validator]
    T --> Q
    Q -->|all checks pass| S[Staging rows]
    S --> P[Revalidation + atomic version pointer]
    P --> D
```

FastAPI serves the production React build and REST endpoints on the same origin. A worker thread advances durable incident stages. SQLite WAL allows API reads alongside worker writes. All mutation transactions use `BEGIN IMMEDIATE`; money is stored as integer USD cents.

## Role boundaries

| Role | Inputs | Outputs | Restrictions |
| --- | --- | --- | --- |
| Investigator | Source documents, logs, scenario | Hypotheses, citations, evidence sufficiency, blast radius | No writes to source/ledger/contract |
| Repair Engineer | Evidence and sample records | Allowlisted mapping candidates | No arbitrary code, SQL, file, shell, or database tools |
| Challenger | Raw records | Edge-case references | Does not receive or redefine expected outcomes |
| Recovery Planner | Dependency graph | Topological recovery sequence | Cannot publish directly |
| Executor / validator | Restricted candidates, immutable source and ledger | Checks, staging, versioned publication | Publication requires all acceptance checks |

Default roles are deterministic Python implementations. In OpenAI mode, the Repair Engineer additionally requests one model proposal via a strict JSON schema. The response is validated again with a frozen Pydantic allowlist. Other roles remain deterministic. Roles are logical modules inside one application, not independent OS sandbox processes.

## Durable state machine

```mermaid
stateDiagram-v2
    [*] --> investigating
    investigating --> proposing
    proposing --> validating
    validating --> validating: next candidate
    validating --> escalated: no passing candidate
    escalated --> investigating: recorded human evidence
    validating --> staging: candidate passes
    staging --> paused: injected interruption
    paused --> staging: resume
    staging --> publishing
    publishing --> staging: concurrent version changed
    publishing --> recovered: atomic commit
    publishing --> failed: staging integrity fails
    failed --> staging: resume publication from re-staging
    recovered --> rolled_back: active version only
```

Other failures retain their current stage for explicit resume. A provider timeout retries from the same checkpoint at most three times before failing. Each stage commits its output and audit events together.

The claim operation obtains a 60-second lease and random fencing token under a write transaction. Work occurs outside the write lock. Before committing, the worker verifies the persisted token and lease expiry. A stale worker cannot publish over a new claim. An actual process death leaves its current lease to expire; a replacement worker then continues automatically. UI fault injection uses an explicit `paused` checkpoint so an operator can demonstrate resume without killing the web server.

## Acceptance is independent of candidate execution

The settlement ledger is generated with independent integer reference rounding. The transform uses `Decimal` with `ROUND_HALF_UP`. Source records, documents, and ledger live in separate tables with SQL triggers rejecting update/delete. Worker stages reload these sources; checkpoint payload copies are not the acceptance authority.

Seven gates:

1. Documented units/field mapping or explicit human attestation.
2. Exact transaction identity set, with no missing or extra IDs.
3. Exactly one output per transaction.
4. Per-transaction amount agreement with the ledger.
5. Currency and merchant attribution.
6. Per-transaction commission agreement, including rounding and negative refunds.
7. Revenue and commission aggregate reconciliation.

The validator rejects aggregate cancellation: two opposite row errors can preserve revenue totals and still fail. Numeric magnitudes alone cannot authorize a unit change. Attestation authorizes a hypothesis to be tested; it never overrides the other gates.

The SQL in evidence bundles is an explanation of the mapping. It is **not executed**. The actual executor supports only `amount`, `gross_amount`, or coalescing these fields; major/minor/versioned units; and reject/zero missing policies. Unsupported currency, unknown schema versions, fractional cents, nonfinite numbers, conflicting duplicate IDs, and amounts beyond the configured bound fail closed. Identical retries deduplicate before aggregation.

## Publication and rollback

Staging rows are persisted by `(incident_id, transaction_id)`. Publication rereads and validates them, then atomically:

1. Checks the expected active parent version.
2. Creates an immutable-by-convention version snapshot, carrying forward other batches.
3. Inserts the recovered batch with unique `(version_id, transaction_id)` keys.
4. Switches `settings.active_version`.
5. Marks the incident recovered and appends its audit event.

`transactions`, `revenue`, `commissions`, and `dashboard` are real SQLite views driven by the active pointer. Readers see the previous or new committed version. Overview reads use a consistent read transaction. A concurrent publication causes rebase and staging revalidation, preserving both batches.

Rollback only applies when that incident's version is active. It switches back to its parent, preserving both snapshots. To roll back an older version, roll back its active descendants in order. Version snapshots use full copies; this is intentional for the small demo and should be replaced with warehouse-native versioning for large workloads.

## Idempotency

- `idempotency_key` is unique per create request. Same request returns its existing incident; different payload under the same key is a conflict.
- Batch transaction identities include the incident/batch namespace.
- Identical delivery retries deduplicate; conflicting retries fail.
- Version publication is unique per incident and committed with status.
- Replay re-executes two copies of the raw batch, compares against the committed output, records a proof, and skips already-committed publication.

## Evidence and trust limits

The bundle contains source records, ledger, proposed mappings, check results/counterexamples, lineage, chronology, and before/after values. SHA-256 checksums detect content changes relative to the manifest; the ZIP is not signed and checksums do not establish authenticity.

Human attestation is an operator-supplied assertion, not automatic verification with a vendor. Synthetic evidence is labelled throughout. A privileged database administrator can alter schema/triggers or snapshots; the threat boundary here is constrained agent output, not a hostile database owner. Model calls have no tools and cannot submit arbitrary SQL. Public deployment still needs TLS, operational backup/retention, and a stronger identity/access layer for multiple users.
