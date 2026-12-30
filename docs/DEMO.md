# Demo dengan empat agen

1. Buka [Data feeds](http://127.0.0.1:8010/#feeds), pilih **Import batch → Load sample**, lalu pilih **Qwen · local AI** dan kirim batch.
2. Tunjukkan dua skema yang berbeda dalam satu kiriman. Di bagian **Agent activity**, tunjukkan hasil tiap peran dan jumlah panggilan. Model dapat langsung memilih aturan yang benar. Untuk contoh penolakan yang selalu terulang, buat sampel baru dengan **Local rules**.
3. Periksa mapping yang lolos, hasil tiap transaksi dan contoh sintetis. Cocokkan omzet US$755,20 serta komisi US$56,64 dengan ledger. Berikan alasan peninjauan untuk menyetujui rilis sintetis.
4. Pilih **Verify batch replay**. Delapan baris masukan dari dua salinan menjadi tiga transaksi unik. Tidak ada baris baru yang dipublikasikan.
5. Unduh **Export evidence**. Buka `before-after.json`, `attempts.json`, `agents.json` dan `timeline.json`.
6. Pilih **Next batch → Load follow-up sample**, pilih Qwen lagi, lalu kirim. Enam transaksi aktif di dua merchant telah direkonsiliasi tanpa panggilan model tambahan. **Roll back release** mengembalikan tiga transaksi awal.

## Skenario terpisah pada simulator

## Opening — 15 seconds

“A pipeline can run successfully and still publish the wrong business result. DRIFTGUARD repairs data incidents, then checks what the repair means for every transaction.”

Show the **Overview** and the real branching lineage. Explain that all displayed vendor data/documents are synthetic, while the database writes, validation, recovery, and version changes are real.

## Silent unit drift — 60 seconds

Choose **Simulate incident → The 100× revenue spike → Start simulation**.

The monitor runs the old transform against the batch and detects contract failures. The current published data stays on its last verified version while the batch is quarantined. The Investigator links the code's dollar assumption to the vendor's v2 cents declaration and notices v1 legacy deliveries.

Open **Patch candidates**:

- **PATCH-01: Normalize the entire batch** runs successfully. It treats every input as cents. Five legacy v1 transactions become too small.
- Expand **counterexamples found**. TX-005 should be `$750.00`; the naive patch outputs `$7.50`. Its commission should be `$56.25`, not `$0.56`.
- **PATCH-02: Respect the source version** reads the documented unit by version, passes seven checks, reaches staging, and publishes atomically.

“The first patch removes the symptom, but changes the business meaning. The acceptance engine rejects it independently.”

## Recovery evidence — 30 seconds

Open **Data verification**. There are 37 deliveries but 36 unique transactions: an identical retry is not a second sale. Show refunds, zero, one cent, and commission rounding.

Click **Verify replay**: 74 input deliveries, 36 output transactions, 0 additional published rows. Download **Evidence bundle**. Show before/after values, failed checks, explanatory SQL, and the source document. Open **Audit timeline** for committed events and measured duration.

## Honest uncertainty — 30 seconds

Run **The missing contract**. The cents hypothesis matches the fixture ledger, but the evidence gate still stops publication. Show **Needs review** and the untrusted source document.

“A plausible number is not a unit declaration.”

Optionally click **Provide evidence**, choose **Minor units — USD cents**, and enter an explicit synthetic vendor confirmation. Validation restarts. To demonstrate that human review is not a bypass, attest dollars first; the amounts and commissions fail and the incident remains escalated.

## Resilience and comparison — 30 seconds

Run a unit drift incident with **Worker interruption**. The worker pauses at staging; **Resume recovery** continues without repeating accepted work. This is a labelled checkpoint fault simulation. The backend integration suite separately kills an actual subprocess and tests recovery after lease expiry.

Open **Evaluation lab** and **Run evaluation**. It runs fresh isolated cases for no repair, naive repair, and DRIFTGUARD. Two documented scenarios recover; the ambiguous one escalates. Explain that these are three fixed test cases, not a broad production accuracy claim.

## Closing

“Every repair has to earn publication: evidence for the diagnosis, counterexamples for bad candidates, and an inspectable record of the result.”

Use **Rollback** if you want to demonstrate restoration. Only the active version can be rolled back; versions and evidence are retained.
