# Arsitektur meja pesanan

Aplikasi memproses setiap pesan di inbox Harbor Point sampai ada tindakan ERP yang dapat diaudit atau keputusan yang jelas untuk operator. Agen dan UI operator menggunakan layanan transaksi Django yang sama. PostgreSQL menyimpan status antarpermintaan. Agen hanya memperoleh tool ERP dengan lingkup yang ditentukan, sedangkan setiap perintah memeriksa kewenangan pelakunya.

Pada preview yang memakai cabang Neon tersendiri, satu email permintaan penawaran baru diproses dari Vercel Queues melalui Groq hingga tercatat sebagai penawaran di Neon. Worker selesai dalam satu percobaan dan jumlah sales order tetap 22. Pada 40 email demo utama, E018 menghasilkan tugas untuk tim retur dan piutang, sedangkan keluhan E027 tetap tercatat bersama order yang tertahan oleh kebijakan kredit.

## Komponen dan komunikasi

```mermaid
flowchart LR
    pack["ERP SQLite + inbox JSONL"] --> imp["import_pack"]
    imp --> db[("PostgreSQL operasional")]
    browser["Browser operator"] -->|HTTPS dan sesi| web["Konsol Django"]
    web --> cmd["Perintah order dan harga"]
    q["Callback QStash atau subscriber Vercel Queues"] -->|ID pekerjaan| worker["Pemroses job Django"]
    worker <-->|HTTPS dan JSON| model["Model Groq"]
    worker -->|Pencarian dalam akun pelanggan| db
    worker --> cmd
    cmd -->|Transaksi atomik| db
    worker -->|Catat pengiriman simulasi| db
    db -->|Riwayat kasus dan kotak pesan| web
```

| Komponen | Antarmuka dan tanggung jawab |
|---|---|
| Importer | Python membuka snapshot SQLite dalam mode baca dan memuat inbox JSONL dari ZIP. Satu transaksi memasukkan sembilan tabel ERP, mengonversi uang, tanggal, serta kuantitas, lalu merekam identitas paket. Mengimpor paket yang sama kembali mempertahankan keadaan order aktif. |
| Aplikasi web | Django Templates, Forms, dan JavaScript ringan menyajikan UI operator. Perintah POST menggunakan sesi pengguna dan perlindungan CSRF Django. Setiap perintah atas usulan mencantumkan versinya. Jika pengguna lain sudah mengubah usulan, UI menampilkan konflik. |
| Worker dan penyimpanan | Pada deployment, Vercel Queues mengirim ID pekerjaan ke subscriber. Subscriber memanggil handler Django dan menerbitkan pekerjaan jatuh tempo setelah selesai. Percobaan ulang memakai pengiriman tertunda, dan Vercel Cron memeriksa pekerjaan yang terlewat sekali sehari. QStash tersedia sebagai alternatif dengan callback HTTPS bertanda tangan. SDK-nya memeriksa URL tujuan serta isi permintaan. Kedua jalur dan worker lokal memakai tabel pekerjaan PostgreSQL dan handler yang sama. |
| Model dan tool | Secara default, `O2C_INFERENCE_MODE=single` membuat aplikasi memilih istilah dari sumber, mengambil bukti ERP dalam lingkup akun, lalu mengirim keduanya dalam satu panggilan Groq berskema ketat. Pydantic memvalidasi maksud, barang, satuan, tanggal, dan kutipan. Worker memanggil tool bisnis `save_proposal` untuk menyimpan hasilnya. Mode `two_stage` menambah satu panggilan Groq untuk memilih argumen `inspect_erp`. Hasil tahap inferensi dicatat berdasarkan pesan, model, versi prompt dan identitas sumber. |
| Layanan pengambil keputusan | Python dan Django ORM memeriksa kecocokan barang, konversi satuan jual, harga, kredit, identitas order, stok, dan status pengiriman. Model tidak diberi akses untuk memilih peran database, menetapkan persetujuan harga, atau mengirim SQL umum. |
| Cloud dan alat pengembangan | Aplikasi Django berjalan di Vercel dengan PostgreSQL di Neon. Dua cabang Neon memungkinkan pengujian perubahan secara terpisah. Runtime memakai koneksi dengan pooling dan migrasi dapat memakai koneksi langsung. MCP Neon dan Vercel membantu pengembang mengelola serta memeriksa lingkungan. Aplikasi berjalan lewat koneksi SQL dan HTTPS. |

## Dari email sampai keputusan

1. Setiap evaluasi dimulai dari snapshot pukul 07.00 pada 2 November 2026. Job diproses menurut waktu penerimaan, lalu ID email jika waktunya sama. Tanggal bisnis pengirim digunakan untuk interpretasi tanggal dan masa berlaku kontrak. Kasus yang menunggu operator sudah memiliki tindak lanjut intake yang tercatat.
2. Pengirim menentukan akun yang dicari. Tool dapat mencari deskripsi barang dan riwayat order akun tersebut. Agen mengutip teks sumber dan menyiapkan usulan per maksud serta tujuan pengiriman. SKU tertulis yang berkonflik dengan deskripsi, satuan yang meragukan, dan kuantitas yang hilang memerlukan klarifikasi. Kegagalan membaca database tidak membuktikan stok kosong.
3. Satu kasus dapat mencakup beberapa usulan pengiriman dan beberapa email sumber. Untuk menautkan pengiriman ulang secara otomatis, sistem menilai maksud pengirim, pelanggan, nomor PO, dan isi permintaan yang sama terhadap satu kasus asal. PO berbeda dari pengirim yang sama tetap diperlakukan terpisah.
4. Usulan yang jelas dapat dirilis otomatis. Saat commit, layanan memeriksa kembali pengirim, alamat kirim, SKU, satuan jual, duplikasi, stok terkini, harga, dan kredit. Operator dapat menyimpan draf yang belum lengkap. Draf yang sudah disentuh operator menunggu pelepasan eksplisit. Aplikasi mengunci usulan, pelanggan, stok, dan target order yang terkait.
5. Kekurangan stok yang terverifikasi menghasilkan notifikasi tertunda. Pengiriman simulasi memiliki status dan kunci idempotensi sendiri. Jika pasokan alternatif benar-benar sudah diterima, operator berwenang dapat mencatat SKU, jumlah, referensi unik baris bukti penerimaan, dan keterangannya. Stok fisik bertambah satu kali. Pelepasan tetap memerlukan pemeriksaan baru.
6. Audit menyimpan sumber, bukti, ID model, versi prompt, panggilan tool, pelaku keputusan, dan hasil transaksi. Keluhan, sengketa invoice, penawaran, atau retur dapat diteruskan beserta referensinya. Operator dapat melaporkan keputusan yang salah, menghentikan sementara alur otomatis terkait, dan melacak pemulihannya.

## Kewenangan dan konkurensi

| Aturan | Penerapan |
|---|---|
| Harga dan kredit | Kontrak yang berlaku pada tanggal order menentukan harga sebelum harga katalog. Operator mengajukan pengecualian harga. Delegasi standar mencakup diskon maksimal 10% per baris dan USD 25 total per order. Delegasi khusus pelanggan harus memiliki referensi dan masa berlaku. Jika melampaui batas yang berlaku, pengguna dengan izin `workflow.approve_price` mencatat dasar persetujuannya. Perubahan draf membatalkan persetujuan versi sebelumnya. |
| Stok dan komitmen order | Satu transaksi menulis order, baris barang, perubahan alokasi, reservasi kredit bersih, dan audit. Kunci pada pelanggan serta persediaan mengatur transaksi bersamaan. Stok tersedia dihitung dari stok fisik dikurangi alokasi. Saldo awal dipertahankan, sedangkan reservasi kredit baru mencakup kenaikan eksposur sejak snapshot. |
| Order lama | Revisi barang pada order terbuka memakai versi target dan harus sesuai dengan PO yang disebutkan pembeli. Revisi yang sekaligus meminta perubahan tanggal kirim ditahan untuk klarifikasi. Perubahan setelah pengiriman parsial memerlukan review dan menjaga kuantitas yang sudah dikirim. Order yang selesai dikirim terkunci. Pembatalan revisi memeriksa versi dan status pengiriman terhadap catatan sesudah revisi, lalu mengembalikan selisih stok dan kredit. |
| Retry dan pengawasan | Usulan, versi, dan jenis perintah membentuk identitas tindakan. Pengulangan yang sama membaca kembali hasil sukses. Muatan berbeda atau versi usang menghasilkan konflik. Job memiliki batas waktu kepemilikan, percobaan terbatas, dan status tertahan untuk gangguan persisten. Penjadwal menemukan pekerjaan tertunda. Alur otomatis yang dihentikan beralih ke tinjauan operator. |
| Isi email | Email lengkap tersedia bagi operator. Masukan untuk model membedakan catatan administratif dari syarat pembelian. Hanya aturan ERP atau keputusan pengguna terautentikasi yang dapat mengubah kewenangan komersial. UI memperlihatkan harga permintaan pelanggan dan harga referensi. |
| Perubahan oleh operator | Pengirim yang terdaftar hanya dapat memesan atas nama akun yang mencantumkannya sebagai kontak. Jika pengirim belum terdaftar atau tercatat pada beberapa akun, operator harus memverifikasi akun yang dipilih dan mencatat buktinya. Mengganti SKU yang sudah dikenali atau tertulis di email, mengubah tanggal kirim atau PO yang sudah disebutkan, dan menaikkan harga yang diminta pembeli memerlukan konfirmasi pembeli yang dicatat operator. Riwayat menampilkan bukti dan nilai sebelum serta sesudah perubahan. |

## Antarmuka operasional

| Antarmuka | Kegunaan |
|---|---|
| `/`, `/cases/<id>/`, `/proposals/<id>/edit/` | Melihat inbox dan bukti, memeriksa usulan yang independen, dan menyimpan perubahan per kolom. |
| `/pricing/`, `/activity/`, `/controls/` | Mencari pengecualian harga, audit keputusan, masalah, dan kendali alur. Operator biasa dan pemberi persetujuan harga memiliki kewenangan berbeda. |
| `/tester/`, `/tester/new/`, `/tester/emails/` | Akun penguji dapat menjawab pertanyaan, memasukkan email fiktif, mencari contoh, serta memeriksa status email uji. |
| `/mailbox/` | Membaca pesan simulasi kepada pelanggan dan memeriksa notifikasi yang belum terkirim. |
| `POST /internal/jobs/dispatch`, `POST /internal/jobs/reconcile`, `GET /healthz` | Memproses job terdaftar, menerbitkan job jatuh tempo, dan menguji koneksi database. Dua endpoint pertama memerlukan autentikasi QStash. |
| `GET /internal/jobs/tick` | Vercel Cron menyertakan kredensial bearer agar penjadwal menerbitkan pekerjaan jatuh tempo. Pengujian dengan kredensial yang sama dapat mengirim satu pekerjaan uji lalu membaca statusnya di database. |

Gunakan `python manage.py import_pack` pada lingkungan baru dan `python manage.py drain_jobs --watch` untuk worker lokal. Perintah `record_receipt` menerima `--proposal`, `--sku`, `--quantity`, `--reference`, `--operator`, dan `--note`. Gunakan satu referensi unik per baris bukti penerimaan fisik. Untuk worker hosted, `O2C_QUEUE_TRANSPORT=vercel` memilih Vercel Queues seperti pada deployment, sedangkan `qstash` memilih callback bertanda tangan. Jika variabel kosong, token QStash yang terkonfigurasi memilih QStash dan lingkungan hosted lainnya memakai Vercel Queues.

Pada pengujian live dengan autentikasi, pekerjaan uji melewati Vercel Queues dan subscriber mencatat `done` di Neon dalam satu percobaan. Callback alternatif QStash diuji secara lokal. Pengujian pengiriman ini mengukur transport, sedangkan hasil inferensi model tercantum dalam laporan evaluasi.

## Verifikasi dan batas produk

Replay membandingkan status usulan dan dampak pada ERP dengan ekspektasi independen untuk seluruh 40 email. Pengujian live mencatat penggunaan token, ID model, kegagalan, dan latensi yang terukur. Fixture model statis mendukung pengujian transaksi dan UI yang dapat diulang. Tes PostgreSQL mencakup perebutan stok dan kredit, pengulangan perintah, rollback, serta persetujuan versi usang. Laporan penyerahan membedakan hasil inferensi live dari simulasi dan mencatat run yang belum tuntas.

Komunikasi pelanggan berakhir pada kotak masuk simulasi. Inbox berasal dari paket data dan sistem operasional tidak mengirim email eksternal. Layanan AI menerima teks order serta bukti ERP terbatas pada lingkup akun. Kredensial model berada di server. CI/CD, secret project, login MCP, dan akses evaluator dibahas dalam README serta panduan deployment. [README proyek](../README.md) · [Panduan Inggris](architecture.en.md)

## Menyelesaikan pesanan yang belum lengkap

1. Aplikasi mencocokkan referensi riwayat dari agen dengan akun, alamat tujuan dan tanggal bisnis yang terverifikasi. Operator bisa membandingkan kuantitas dan membuka detail pesanan. Hanya pesanan yang sudah dikirim yang bisa dijadikan acuan pemesanan ulang. Nomor PO, jadwal dan harga lama tetap melekat pada pesanan asal.
2. **Request clarification** menyusun pertanyaan yang bisa diedit berdasarkan selisih riwayat dan data yang belum pasti. Django memverifikasi kontak, mengunci proposal, lalu menyimpan `Clarification`, `Notification` dan catatan audit dalam satu transaksi. Setiap proposal hanya boleh memiliki satu pertanyaan aktif. Antrean dijalankan setelah transaksi berhasil.
3. Penguji yang masuk ke **Buyer inbox** dapat menyimulasikan satu balasan dari alamat fiktif yang terdaftar. Server menautkannya ke pertanyaan terkait. Pekerjaan `reply` mencocokkan nomor pesanan, pilihan napkin yang membedakan dua pesanan, atau daftar SKU aktif dengan jumlah dan satuan jual yang eksplisit. Tahap ini memakai fungsi Python tanpa panggilan model. Balasan ambigu tetap ditinjau operator. Jumlah email sumber tetap 40.
4. Operator meninjau balasan, perubahan, stok saat ini, sisa kredit dan harga ERP pada tanggal pesanan. **Apply to draft** menyimpan bukti, menutup pertanyaan dan mengatur ulang izin harga. **Approve and release** memeriksa ulang ERP dengan penguncian baris lalu menyimpan pesanan, alokasi dan audit sekaligus. Persetujuan harga dan rilis tertahan selama pertanyaan masih terbuka. Menutup pertanyaan tanpa menerapkan perubahan perlu catatan.
5. Riwayat mencatat interpretasi awal, pertanyaan, pengiriman, balasan, hasil pencocokan dan keputusan operator. Filter **Awaiting reply** dan **Reply received** menampilkan pertanyaan aktif. Apabila pemrosesan gagal empat kali, operator bisa menjalankannya kembali dari **Controls**.

[Hasil pengujian dan tangkapan layar](results/clarification/README.md)

## Akun Tester dan simulasi email

Akun penguji memerlukan izin `workflow.simulate_email` dan terpisah dari akun operasional. Aplikasi memeriksa izin di halaman dan layanan yang memproses pesan. Di **Buyer inbox**, penguji bisa membalas satu kali untuk setiap pertanyaan yang sudah terkirim. Server menautkan balasan ke penerima dan kasus asal. Operator membaca balasan lewat kasus atau **Mailbox**.

**New email** menyediakan pilihan pengirim fiktif dari kontak dan contoh yang tersedia. **Email library** dapat menyalin contoh sebagai templat. Aplikasi menetapkan alamat tujuan, mencatat akun penguji, dan menggunakan UUID untuk mencegah pengiriman ganda. Pesan dengan awalan `T-` masuk ke antrean setelah transaksi tersimpan. Waktu penerimaan menentukan urutan antrean. Tanggal bisnis terakhir dalam paket data menentukan penafsiran tanggal dan harga. Pengiriman ulang hanya ditautkan dalam lingkup sumber dan akun penguji yang sama.

Gunakan data fiktif karena Groq memproses isi email baru. Operator dapat mencari pesan uji melalui filter **Test emails**. Pesanan uji memerlukan persetujuan operator meskipun semua pemeriksaan ERP lulus. Persetujuan dapat mengubah stok dan kredit yang digunakan bersama di demo.
