# Empat agen DRIFTGUARD

Buka [Agent registry](http://127.0.0.1:8010/#agents) untuk melihat daftar yang diambil dari [backend/team.py](../backend/team.py). Di [Data feeds](http://127.0.0.1:8010/#feeds), buka satu pengiriman lalu lihat **Agent activity** dan **Audit trail**. ZIP menyertakan `agents.json` untuk jejak peran serta `attempts.json` untuk menghubungkan usulan dengan hasil pemeriksaan.

Keempat peran berjalan bergantian di worker. Satu model bisa melayani semuanya. Hak tiap peran dibatasi oleh data yang diberikan, bentuk jawaban yang diizinkan, dan pemeriksaan di luar model.

| Agen | Bukti yang diterima | Keputusan | Batas kewenangan |
| --- | --- | --- | --- |
| **Investigator** | Nama field dan frekuensi per versi, aturan lama, deklarasi, pemeriksaan yang gagal, dependensi SQL | Menjelaskan dugaan penyebab, menyebut sumber dan menilai kecukupan bukti | Tanpa deklarasi yang berlaku dan mencakup setiap versi, proses berhenti sebelum membuat patch |
| **Repair Engineer** | Profil, diagnosis, deklarasi, daftar mapping yang gagal dan contoh sintetis | Mengusulkan field dan satuan `major` atau `minor` untuk setiap versi | Tidak menerima ledger atau data transaksi mentah. Tidak dapat mengubah kontrak, menjalankan SQL atau menerbitkan hasil |
| **Challenger** | Mapping kandidat dan aturan vendor | Menambah hingga 10 nilai uji untuk pengembalian dana, batas nilai atau pembulatan | Hanya mengusulkan input. Pemeriksaan wajib dan hasil yang seharusnya dihitung oleh kode terpisah |
| **Recovery Planner** | Graf ketergantungan, perubahan mapping, jumlah pengujian dan alarm | Memilih urutan pemeriksaan view dan dapat meminta tinjauan tambahan | Urutan harus mencakup setiap simpul tepat sekali dan mematuhi semua dependensi. Tidak berwenang menyetujui rilis |

## Bagaimana keempatnya bekerja bersama

1. Monitor membandingkan transformasi lama dengan ledger baru. Bukti yang belum lengkap membuat data tetap terisolasi.
2. Investigator menerima profil sumber. Jika deklarasi belum ada, operator dapat menggunakan **Attach evidence** untuk meminta pemeriksaan ulang dengan bukti baru.
3. Repair Engineer mengusulkan mapping. Challenger menambahkan input uji. Executor menjalankan mapping terbatas pada batch serta kasus sintetis.
4. Validator mencocokkan identitas, nominal, mata uang, merchant, komisi, duplikat, agregat dan dukungan deklarasi. Jika usulan salah, hanya nama pemeriksaan yang gagal dan contoh sintetis yang dikirim kembali. Ada paling banyak tiga percobaan. Jika mapping sudah sesuai deklarasi tetapi ledger tetap berbeda, batch langsung ditahan.
5. Recovery Planner mengurutkan pemeriksaan transaksi, omzet, komisi, dan dashboard. Worker menyimpan staging. Perubahan mapping, deklarasi baru, dan alarm wajib mendapat persetujuan.
6. Release controller memeriksa kembali staging, versi induk, bukti, dan keluaran SQL sebelum commit. Jika satu pemeriksaan gagal, versi sebelumnya tetap aktif. Batch berikutnya yang cocok dengan aturan aktif dapat melewati panggilan agen, namun tetap menjalani validasi dan rekonsiliasi.

## Pilihan mesin

| Pilihan di formulir | Perilaku nyata |
| --- | --- |
| **Local rules** | Empat fungsi deterministik, tanpa panggilan model. Memberi hasil yang dapat diulang untuk demo dan pemrosesan folder |
| **Qwen · local AI** | [Qwen2.5-0.5B-Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) dipanggil melalui [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md). Model memilih tindakan dari daftar terbatasi. Kode mengikat tindakan ke nama field pada deklarasi dan mengisi teks penjelasan |
| **OpenAI · four roles** | Adapter Responses API meminta objek terstruktur per peran melalui [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs). Memerlukan `OPENAI_MODEL` dan `OPENAI_API_KEY` pada server. Integrasi ini diuji dengan respons tiruan |

Pada mode Qwen, Repair Engineer memilih aturan per versi, semua sen, atau semua dolar. Opsi seragam yang sudah terbantahkan dikeluarkan dari iterasi berikutnya. Pada mode OpenAI, model menghasilkan mapping terstruktur dan dapat mengusulkan nilai uji sendiri. Keduanya tunduk pada validator yang sama.

**Batas biaya dan kegagalan.** Untuk setiap batch, worker mencadangkan maksimum 10 panggilan sebelum menghubungi model, termasuk percobaan ulang. Worker memeriksa jumlah token yang dilaporkan dan waktu inferensi yang sudah terpakai sebelum panggilan berikutnya, dengan ambang 48.000 token dan 120 detik. Satu panggilan terakhir dapat melampaui ambang tersebut. Gangguan jaringan atau timeout mendapat tiga retry per investigasi. Pengguna dapat memilih **Retry with local rules** jika inferensi gagal. Perubahan mode tercatat. Estimasi biaya OpenAI membutuhkan tarif input dan output. Biaya listrik dan perangkat untuk inferensi lokal tidak dihitung.

**Batas data.** Pada Data feeds, model menerima metadata schema dan teks deklarasi yang ditulis pengguna. Jangan sertakan rahasia atau data pribadi dalam nama field maupun pernyataan vendor. ZIP bukti memuat data transaksi dan ledger lengkap. Batasi akses file tersebut.

## Komponen pendukung

- [Worker](../backend/worker.py) memeriksa inbox dan menyimpan heartbeat. [Operations](../backend/operations.py) menangani antrean, checkpoint, percobaan ulang, token klaim pekerjaan dan riwayat persetujuan.
- [Kontrak dan executor](../backend/contracts.py) membatasi patch ke path field serta satuan. [Validator](../backend/domain.py) menghitung uang dengan aritmetika eksak dan memeriksa tiap transaksi.
- [View SQLite](../backend/operations.sql) mengikuti riwayat rilis aktif. Controller mengubah pointer versi dalam transaksi yang sama dengan rekonsiliasi akhir.
- [API dan izin](../backend/feeds.py) memisahkan impor, unggah ledger, persetujuan dan ekspor. Manusia tetap menentukan apakah dokumen serta ledger benar-benar datang dari sumber yang dapat dipercaya.

Bagian **Simulator** memakai alur terpisah di [backend/agents.py](../backend/agents.py). Hasil *Evaluation lab* mengukur tiga skenario sintetis pada alur tersebut. Untuk menguji alur impor, gunakan [panduan verifikasi](VERIFICATION.md).
