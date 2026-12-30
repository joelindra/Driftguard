# Verifikasi lokal DRIFTGUARD v2

Pengujian dilakukan pada 30 Desember 2026 di Windows, Python 3.12, Node.js 24 dan Chromium. Docker menjalankan API, worker terpisah dan model lokal. Data yang digunakan selama pengujian bersifat sintetis.

## Hasil

| Pemeriksaan | Hasil teramati |
| --- | --- |
| TypeScript dan Vite | Build berhasil |
| Unit, integrasi dan API | 63 lulus, 0 gagal dalam 33,77 detik |
| Playwright Chromium | 8 lulus, 0 gagal dalam 35,8 detik |
| Unggah contoh | Dua CSV dan satu deklarasi JSON berhasil diperiksa. Penolakan oleh reviewer mengembalikan status ke Needs evidence |
| Aksesibilitas | Pemeriksaan axe di halaman simulator dan review seluler yang diuji tidak melaporkan pelanggaran pada tag WCAG 2 A/AA dan 2.1 AA |
| Docker | API, worker dan inferensi berstatus healthy. Rilis aktif masih tersedia sesudah pembangunan ulang |
| Cadangan SQLite Docker | `integrity_check` menghasilkan `ok` dan `foreign_key_check` tidak menghasilkan baris. Kedua feed contoh tetap memiliki masing-masing tiga transaksi aktif |
| Ketergantungan dan lint | `pip check` berhasil. Ruff tidak melaporkan pelanggaran pada modul baru, script evaluasi dan tes feed |
| Integritas ZIP | Seluruh 12 berkas JSON yang tercantum di manifest cocok dengan checksum SHA-256 |

Satu peringatan deprecation dari Starlette TestClient terkait adapter httpx muncul saat menjalankan pytest. Pemeriksaan aksesibilitas otomatis hanya mencakup layar dan kondisi yang diuji.

## Inferensi lokal dari browser

[Laporan Qwen](local-ai-results.json) berasal dari eksekusi `node scripts/smoke-live.mjs 8010` melalui browser pada aplikasi Docker. Run `RUN-19e7aad478374868` memakai empat peran, delapan panggilan model, 3.009 token input, 65 token output dan 4.778 ms waktu panggilan terakumulasi. Pengujian ini melakukan persetujuan otomatis hanya pada feed sintetis baru setelah memeriksa keluaran contoh.

1. Model memilih asumsi semua nilai berupa dolar. Kode berhasil dieksekusi, tetapi nilai 540 sen berubah menjadi US$540,00. Ledger menunjukkan US$5,40. Validator menolak usulan.
2. Model memilih asumsi semua nilai berupa sen. Nilai dolar `750.00` tidak dapat diterima sebagai sen bulat. Validator menolak usulan.
3. Mapping per versi lolos tujuh pemeriksaan dan 32 uji tambahan. Empat baris kiriman menjadi tiga transaksi unik. Hasil akhirnya US$755,20 omzet dan US$56,64 komisi.
4. Replay dua salinan input menambah nol baris. Batch lanjutan memakai aturan aktif dengan nol panggilan model dan menghasilkan enam transaksi aktif. Rollback memulihkan tiga transaksi dan aturan rilis pertama.

Dalam uji pengembangan sebelumnya, model mengulang usulan yang sudah salah. Batch tertahan tanpa publikasi. Implementasi kini mengecualikan semua opsi seragam yang sudah dibantah selama investigasi berjalan. Tes regresi memeriksa penyusutan pilihan tersebut. Model dapat memilih urutan yang berbeda saat dijalankan kembali.

## Variasi input tanpa label skenario

[Laporan evaluasi feed](feed-evaluation.json) menggunakan `python -m scripts.evaluate_feeds` dengan seed 40291, delapan putaran dan mode **Local rules**. Data, nama field, ID versi dan nominal dibangkitkan terpisah dari engine. Label skenario hanya ada di pembangkit uji. Setiap batch yang sampai ke tahap review disetujui oleh harness, sehingga hasil akhir menguji keputusan validator.

| Kondisi | Hasil |
| --- | --- |
| Kombinasi path field dan satuan dua versi, termasuk satu retry identik | 8 dari 8 rilis sesuai referensi per baris |
| Deklarasi tidak tersedia | 8 dari 8 ditahan |
| Dua kesalahan nominal saling meniadakan di total | 8 dari 8 ditahan |
| Retry memakai ID yang sama dengan isi berbeda | 8 dari 8 ditahan |

Total 32 keputusan cocok dengan hasil yang diharapkan, 8 rilis benar, 24 penahanan tepat dan 0 rilis salah. Ini pengujian deterministik dengan data sintetis. Angkanya tidak mengukur akurasi Qwen pada 32 kasus.

## Pembanding dan ketahanan

[Benchmark simulator](benchmark-results.json) menggunakan tiga skenario tetap pada database sementara.

| Kasus | Tanpa repair | Repair sederhana | DRIFTGUARD |
| --- | --- | --- | --- |
| Satuan berubah | Tidak pulih | Nilai transaksi lama salah | Pulih setelah satu penolakan |
| Nama field berubah | Tidak pulih | Hasil salah | Pulih setelah satu penolakan |
| Satuan ambigu | Tidak pulih | Publikasi tanpa bukti | Ditahan untuk tinjauan |

Ketiga keputusan sesuai target. Tiga kandidat keliru ditolak, tidak ada kandidat keliru diterima. Benchmark menguji gangguan checkpoint, timeout dan replay ganda. Pengujian terpisah di [test_feeds.py](../tests/test_feeds.py) menghentikan proses anak setelah memperoleh klaim lalu mempercepat kedaluwarsa klaim di database uji. Worker pengganti menuntaskan pekerjaan tanpa duplikasi. Pengujian lain mencakup batas sepuluh panggilan, perubahan bukti, manipulasi staging, regresi view dan rilis bersamaan.

## Batas verifikasi dan artefak

Integrasi OpenAI hanya diuji dengan respons tiruan. Belum dilakukan panggilan ke akun OpenAI aktif, uji beban produksi, audit akses independen atau integrasi langsung dengan sistem bank dan warehouse. Keaslian sumber ledger serta pernyataan vendor harus dijamin oleh pengirim. Checksum ZIP membantu mendeteksi perubahan isi terhadap manifest, tanpa tanda tangan digital.

Lihat [perintah reproduksi](../README.md) dan [panduan operasi](OPERATIONS.md). Artefak lokal yang dihasilkan meliputi `artifacts/pytest-results.xml`, `artifacts/e2e-results.json`, `playwright-report/index.html`, `artifacts/live-8010/evidence.zip`, `artifacts/live-8010/report.json` dan `artifacts/live-8010/workspace.png`.
