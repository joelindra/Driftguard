# Mengoperasikan DRIFTGUARD

[Menyalakan aplikasi](../README.md) · [Panduan agen](AGENT-REGISTRY.md) · [OpenAPI lokal](http://127.0.0.1:8010/docs)

## Coba unggah CSV

Buka **Data feeds → Import batch**. Gunakan nama feed dan ID batch baru, misalnya `csv-practice` dan `delivery-001`. Isi referensi vendor `vendor-file-001`, waktu observasi dengan zona waktu, lalu aktifkan **Synthetic data** untuk berkas contoh di bawah.

| Kolom pada formulir | Berkas |
| --- | --- |
| Vendor transactions | [orders.csv](../examples/orders.csv) |
| Settlement rows | [settlement.csv](../examples/settlement.csv) |
| Declaration JSON | [declaration.json](../examples/declaration.json) |

Isi **Settlement source reference** dengan `processor-file-001`. Pada contoh CSV, kolom `gross` tidak berubah nama. Satuannya berubah dari dolar ke sen saat versi A berganti ke B. **Local rules** akan menguji satu mapping untuk seluruh batch sebelum mencoba aturan yang berbeda per versi. Tekan **Submit batch**. Periksa tiga transaksi unik dengan omzet US$755,20 dan komisi US$56,64 sebelum menyetujui.

## Kontrak masukan

- Setiap baris vendor memiliki `transaction_id`, `merchant`, `currency`, `schema_version` serta kolom nilai sesuai aturan vendor. Gunakan satu kode `USD`. Nama field terdiri dari huruf, angka dan garis bawah, diawali huruf atau garis bawah. Gunakan JSON untuk data bertingkat hingga empat tingkat seperti `payment.total`.
- Gunakan string desimal dengan paling banyak dua angka pecahan untuk dolar, misalnya `"750.00"`. Gunakan bilangan bulat atau string bilangan bulat untuk sen. Batas nominal per transaksi adalah ±100.000.000.000 sen. Angka negatif merepresentasikan pengembalian dana.
- Ledger berisi satu baris per `transaction_id` unik dengan `merchant`, `currency`, `amount_cents`, `commission_cents`. Kedua nominal wajib bilangan bulat. Komisi ditentukan per transaksi sebesar 750 basis poin dengan pembulatan setengah menjauhi nol.
- Deklarasi menyertakan referensi, pernyataan dan interval berlaku `effective_from` inklusif hingga `effective_until` eksklusif, serta satu aturan per versi. API membutuhkan `feed` di dalam deklarasi. Formulir menambahkannya otomatis. Nama kolom yang dipakai untuk identitas tidak bisa dijadikan nominal.
- Maksimum 5.000 baris vendor, 5.000 baris ledger dan 24 versi skema per batch. UI membatasi setiap berkas 4 MB. Payload batch yang sudah dinormalisasi juga dibatasi 4 MB. API menolak Content-Length di atas 5 MB. Untuk dokumen dan ledger besar, gunakan endpoint terpisah.
- Identitas feed dan batch yang sama dengan isi identik mengembalikan run semula. Jika isi berbeda, buat batch baru setelah menyelesaikan konflik. Data sintetis dan data nyata tidak boleh memakai nama feed yang sama. Transaksi yang sudah ada dalam riwayat aktif tidak dapat diterbitkan ulang pada batch lain.

## API dan folder otomatis

Base URL Docker adalah `http://127.0.0.1:8010`. Bila autentikasi diaktifkan, kirim header `Authorization: Bearer <token>`. Semua operasi berikut menggunakan JSON, kecuali ekspor ZIP.

| Metode dan endpoint | Fungsi |
| --- | --- |
| `GET /api/health` | Versi, status proses dan heartbeat worker |
| `GET /api/feeds` | Feed, hasil per merchant, antrean, izin, alarm dan daftar agen |
| `POST /api/feeds/batches` | Kirim `feed, batch_id, source, observed_at, rows, mode, synthetic`. Simpan `id` dari respons |
| `POST /api/feeds/{id}/ledger` | Kirim objek `source, rows` dari penyedia settlement |
| `POST /api/feeds/{id}/declaration` | Kirim deklarasi vendor yang berlaku untuk feed |
| `POST /api/feeds/{id}/references` | Perbarui `ledger` dan `declaration` sebagai satu transaksi |
| `GET /api/feeds/{id}` | Periksa status, diagnosis, percobaan, pemeriksaan, biaya, audit dan `review_id` |
| `POST /api/feeds/{id}/actions/{action}` | Gunakan `approve`, `reject`, `resume`, `retry-local`, `replay` atau `rollback` |
| `GET /api/feeds/{id}/evidence` | Unduh bukti lengkap, input dan checksum |
| `GET /api/overview`, `POST /api/incidents`, `POST /api/benchmark` | Operasi khusus simulator sintetis |

Untuk persetujuan, kirim `{"note":"Penjelasan pemeriksaan","review_id":"nilai dari detail terbaru"}`. Penolakan dan rollback juga membutuhkan alasan minimal delapan karakter. Untuk replay atau resume cukup `{}`. Perubahan bukti atau versi induk menyebabkan pemeriksaan ulang. Respons 409 menandakan konflik versi atau operasi yang tidak tersedia pada tahap itu.

**Folder otomatis.** Docker membaca `data/inbox` pada host. Untuk server native atur `DRIFTGUARD_INBOX`. Worker memeriksa folder sekitar setiap lima detik ketika tidak sedang menjalankan tugas lain. Simpan berkas JSON lengkap dengan nama unik. Tulis dahulu ke berkas sementara lalu ganti namanya menjadi `.json` agar worker membaca berkas utuh.

- `batch/*.json` berisi objek yang sama dengan POST batches. Mode otomatis memakai `local`.
- `declaration/*.json` berisi `{"feed":"nama","batch_id":"id","data":{...}}`. Objek `data` adalah deklarasi lengkap termasuk `feed`.
- `ledger/*.json` memakai pembungkus yang sama dengan `data` berisi `source` dan `rows`.

Worker mengingat nama berkas dan checksum tanpa menghapus sumber. Folder adalah jalur masukan tepercaya di luar autentikasi HTTP. Beri izin tulis hanya kepada pengirim yang tepat. Nama referensi settlement harus berbeda dari sumber vendor. Pemeriksaan tersebut tidak membuktikan keaslian dokumen.

## Menangani status

| Status | Tindakan |
| --- | --- |
| Awaiting settlement | Kirim ledger. Untuk feed baru lampirkan juga deklarasi |
| Needs evidence | Baca alasan dan perbedaan per baris, perbaiki bukti lalu gunakan **Attach evidence** |
| Review required | Periksa dokumen, penerapan aturan, hasil uji dan total. Pilih setuju atau tolak dengan alasan |
| Failed | Periksa layanan model dan audit. Pilih **Retry checks** atau **Retry with local rules**. Batas panggilan tetap mengikuti batch |
| Published | Unduh bukti atau verifikasi replay. Hanya rilis yang masih aktif dapat di-rollback |
| Rolled back | Versi induk dan mapping sebelumnya kembali aktif. Riwayat pemeriksaan tetap dapat dibaca |

Alarm mencakup data lewat waktu, urutan waktu terbalik, perubahan volume lebih dari tiga kali, perubahan field atau versi, dan perubahan definisi view SQL. Ambang kesegaran bawaan adalah 24 jam, diatur melalui `DRIFTGUARD_FRESH_HOURS`. Monitor menampilkan alarm dalam aplikasi. Pengiriman email atau notifikasi eksternal belum dikonfigurasi.

## Akun dan konfigurasi

Salin pengaturan yang diperlukan dari [contoh environment](../.env.example). Compose dan script start membaca `.env`. Pemanggilan langsung `python -m backend` hanya membaca environment proses. Simpan kunci dan token di sisi server. `DRIFTGUARD_ENV=production` memerlukan kredensial yang dikonfigurasi.

| Role | Hak di Data feeds |
| --- | --- |
| `admin` | Semua tindakan |
| `operator` | Membaca, mengimpor batch, mengulang pemeriksaan, replay dan menjalankan simulator |
| `settlement` | Hanya API unggah ledger, tanpa dashboard |
| `reviewer` | Membaca, menyertakan deklarasi dan ledger, menyetujui, menolak, rollback, ekspor |
| `viewer` | Membaca status dan detail, tanpa ekspor ZIP |

`DRIFTGUARD_API_TOKEN` menyediakan satu akses admin. `DRIFTGUARD_ACCOUNTS` menerima JSON berbentuk `{"nama":{"role":"operator","token":"..."}}`. Gunakan token ASCII acak dan berbeda, minimal 24 karakter per akun. Token UI disimpan di session browser. Semua akun dengan akses baca berbagi workspace dan dapat melihat contoh transaksi yang gagal. Hak reviewer mencakup ledger, sehingga pemisahan dua pemeriksa independen harus diatur dalam proses organisasi. Untuk layanan bersama siapkan autentikasi, TLS, pembatasan trafik, penyimpanan cadangan, dan kebijakan retensi sebelum memberi akses jaringan.

Model OpenAI hanya tersedia jika `OPENAI_API_KEY` dan `OPENAI_MODEL` dikonfigurasi pada API serta worker. Estimasi biaya memakai `OPENAI_INPUT_USD_PER_MILLION` dan `OPENAI_OUTPUT_USD_PER_MILLION`. Gunakan `DRIFTGUARD_LLAMA_URL=http://inference:8080` untuk container atau `http://127.0.0.1:8096` untuk API native dengan model lokal.

## Operasi dan cadangan

```powershell
docker compose --profile ai ps
docker compose logs --tail 60 worker
docker compose logs --tail 60 driftguard
```

Setelah proses berhenti di tengah pekerjaan, tunggu hingga klaim 60 detik kedaluwarsa. Worker yang aktif akan mengambil kembali pekerjaan. Untuk native dengan worker terpisah, gunakan `DRIFTGUARD_WORKER=external` pada API dan jalankan `python -m backend.worker` dengan lokasi database yang sama. Compose mengatur ini otomatis.

Cadangan database native dengan nama berkas baru dapat dibuat melalui `.\.venv\Scripts\python.exe -m scripts.backup --output artifacts/native-copy.sqlite3`. Untuk Docker, gunakan API backup SQLite di dalam container, periksa integritas, lalu salin berkas ke host.

```powershell
$stamp=Get-Date -Format 'yyyyMMdd-HHmmss'
docker compose exec -T driftguard python -c "import sqlite3,sys; src=sqlite3.connect('/data/driftguard.sqlite3'); dst=sqlite3.connect(sys.argv[1]); src.backup(dst); assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'; dst.close()" "/tmp/snapshot-$stamp.db"
docker compose cp "driftguard:/tmp/snapshot-$stamp.db" "artifacts/snapshot-$stamp.db"
```

Lindungi cadangan dan ZIP karena keduanya dapat memuat transaksi. Hentikan API dan worker sebelum melakukan pemulihan database. Pengujian restore sebaiknya menggunakan volume baru yang terisolasi agar versi aktif tetap tersedia.
