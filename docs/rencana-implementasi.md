# Rencana implementasi Order-to-Cash Harbor Point

Evaluator harus dapat menelusuri satu email dari permintaan pembeli sampai tindakan ERP atau keputusan operator, lalu mencoba sendiri proses persetujuan. Satu agen menafsirkan permintaan dan menggunakan tool ERP. Django dan PostgreSQL memegang kewenangan untuk mengubah order, stok dan komitmen kredit.

## Urutan pekerjaan dan bukti penerimaan

| Tahap | Pekerjaan | Bukti yang harus tersedia |
|---|---|---|
| 1. Lingkungan | Siapkan Python 3.12, Django, PostgreSQL, koneksi MCP Neon dan Vercel, serta lingkungan preview yang terpisah. | Permintaan HTTPS dari aplikasi membaca Neon. Pekerjaan latar belakang selesai setelah permintaan browser berakhir. |
| 2. Impor ERP | Muat snapshot SQLite dan 40 email JSONL dari ZIP secara atomik. Pertahankan ID sumber, harga desimal, tanggal bisnis, stok awal dan alokasi lama. | Impor berulang mempertahankan keadaan aplikasi. Jumlah tersedia dapat direkonsiliasi terhadap baris order yang belum dikirim. |
| 3. Agen dan keputusan | Ambil bukti pelanggan, katalog, alamat, harga, kredit, ketersediaan dan order lama. Ekstrak maksud serta kutipan dari email. Simpan usulan per tujuan dan maksud. | E001 menghasilkan satu order USD 672. E005 menghasilkan tiga usulan independen. E015 dan E016 tertaut, sedangkan PO lain dari pengirim yang sama tetap terpisah. |
| 4. Kendali operator | Tampilkan data sumber, edit terstruktur, versi draf, perubahan sebelum/sesudah, pembatalan revisi, penolakan dan persetujuan harga. | Menyimpan edit mempertahankan draf. E025 memerlukan pemberi izin harga khusus. Perintah dari tab yang usang menampilkan konflik. |
| 5. Ketahanan proses | Lindungi pelepasan dengan transaksi dan kunci baris. Pisahkan pengiriman notifikasi, sediakan percobaan ulang, audit, laporan kesalahan dan penundaan otomatisasi per tindakan. | Dua persetujuan bersamaan tidak menggandakan alokasi. Gangguan ERP tidak menimbulkan notifikasi stok kosong palsu. E008 menghasilkan pemberitahuan simulasi satu kali. |
| 6. Evaluasi | Tetapkan ekspektasi semua email sebelum mencoba model. Bandingkan 20B dan 120B pada database terisolasi dalam urutan waktu yang sama. Ukur kesalahan rilis, kebutuhan review, token, estimasi biaya dan latensi. | Hasil historis dan perbaikan dapat dibandingkan per email. Catatan administratif pada E012 menghasilkan dampak ERP yang sama dengan versi yang telah dihapus catatannya. |
| 7. Penyerahan | Deploy melalui kode, validasi login dua peran serta antrean, dan sediakan dokumentasi evaluator berbahasa Inggris serta panduan arsitektur Indonesia. | URL stabil, akses reviewer terpisah, Git bundle yang bisa di-clone, product brief 1–2 halaman, spesifikasi coding agent dan hasil satu halaman. |

## Struktur implementasi

| Lokasi | Isi |
|---|---|
| `config/`, `manage.py` | Pengaturan Django, URL dan entry point WSGI. |
| `o2c/ingest/`, `o2c/erp/` | Impor snapshot, master data, stok, order dan barisnya. |
| `o2c/agent/` | Adapter Groq, schema Pydantic, pencarian katalog, pencocokan bukti dan pembuatan usulan. |
| `o2c/workflow/` | Kasus, wewenang harga, revisi, penerimaan fisik, transaksi pelepasan, audit dan notifikasi. |
| `o2c/jobs/`, `queue_worker.py` | Pekerjaan tahan restart, pengiriman terjadwal, pemulihan dan konfirmasi delivery simulasi. |
| `o2c/console/` | Antarmuka operator, form per kolom, riwayat keputusan, antrean harga dan mailbox. |
| `evals/`, `tests/` | Ekspektasi per email, observasi asli, eksperimen live, replay aturan dan pengujian otomatis. |
| `ops/`, `.github/workflows/`, `vercel.json` | Otomasi build, evaluasi, deployment dan pengujian pada URL yang sudah terbit. |

Rencana awal memakai QStash, dua panggilan model dan tiga pengulangan live per kandidat. Hasil pengujian mengarahkan deployment ke Vercel Queues dan satu panggilan ekstraksi per email. Batas kuota Groq memengaruhi jumlah pengulangan independen yang selesai. Penyerahan kode menggunakan Git bundle lokal sesuai pilihan pengguna. Alasan, konsekuensi operasional dan bukti setiap perubahan tersedia di [catatan eksperimen](experiments.md), [register pengujian](results/per-run.md), serta [panduan arsitektur](architecture.id.md).
