# Histori laporan keuangan emiten

Database PostgreSQL menyimpan metadata dokumen di `research.financial_filings` dan angka di
`research.financial_facts`. Cakupan laporan konsolidasian dan entitas induk disimpan terpisah.
Laporan Q1, semester pertama, sembilan bulan, dan tahunan memakai periode fiskal yang dilaporkan.
Angka arus kas dan laba rugi kumulatif disimpan sesuai dokumen.

Halaman Fundamental, perintah `history`, dan impor baru mencakup laporan dengan akhir
periode sejak 1 Januari 2025. Filter ini tidak menghapus arsip dari PostgreSQL.
Jika satu berkas impor mencampur periode lama dan baru, impor ditolak sebelum ada perubahan.

Sumber dokumen yang dituju adalah [Laporan Keuangan dan Tahunan IDX](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan)
atau publikasi resmi emiten. Importer menerima hasil normalisasi yang sudah diperiksa. Tabel
`research.idx_fundamentals` tetap melayani snapshot rasio Screener.

## Perintah lokal

Jalankan dari akar `idx-scraper` dengan `DATABASE_URL` PostgreSQL lokal pada lingkungan atau `.env`.

```powershell
.\.venv\Scripts\python.exe scripts/financial_filings.py init
.\.venv\Scripts\python.exe scripts/financial_filings.py import .\data\financial-filings.json
.\.venv\Scripts\python.exe scripts/financial_filings.py history BBCA --as-of 2026-08-01T00:00:00+07:00
```

Berkas berupa array JSON. Gunakan `code`, `period_start`, `period_end`, `period_kind`
(`q1`, `h1`, `9m`, `annual`), `scope` (`consolidated` atau `standalone`),
`currency`, `audit_status`, `source` (`idx` atau `issuer`), `source_url`, dan `facts`.
Isi tepat satu dari `published_at` (ISO 8601 dengan zona waktu) atau `published_on` (tanggal).
Tautan sumber menunjuk dokumen yang mendasari angka tersebut.

Gunakan kode metrik seperti `revenue`, `gross_profit`, `operating_income`, `net_income`,
`total_assets`, `total_liabilities`, `total_equity`, `operating_cash_flow`, dan
`capital_expenditure`. Nilai moneter memakai mata uang laporan dalam satuan penuh.
Misalnya, nilai 1,25 juta dicatat sebagai desimal `"1250000"`. Gunakan string desimal untuk
menjaga presisi. Simpan metrik yang tersedia saja. Angka nol berarti dokumen memang mencatat nol.

## Normalisasi lampiran IDX

Gunakan lampiran `instance.zip` atau XML XBRL dari dokumen yang sesuai pada
[halaman laporan IDX](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan).
Isi berkas metadata JSON dengan satu objek yang memuat field laporan di atas selain
`source` dan `facts`. `source_url` harus berupa tautan langsung lampiran resmi.
Konfirmasi periode, cakupan, mata uang, status audit, dan waktu publikasi dari pengumuman.
Jika identitas di XML berbeda dari kode emiten, tambahkan `entity_identifier` berisi
identitas yang telah diperiksa pada dokumen tersebut.

```powershell
.\.venv\Scripts\python.exe scripts/normalize_idx_xbrl.py .\data\metadata.json --output .\data\normalized.json
.\.venv\Scripts\python.exe scripts/normalize_idx_xbrl.py .\data\metadata.json --input .\data\instance.zip --output .\data\normalized.json
```

Pilih salah satu perintah. Tinjau hasilnya lalu jalankan perintah `import` di atas,
atau tambahkan `--import-db` pada saat normalisasi. Berkas keluaran baru dibuat hanya
setelah validasi lulus. Downloader berhenti jika IDX menolak permintaan.

Parser mengambil fakta moneter pada konteks emiten, periode, dan mata uang yang diminta.
Fakta `nil`, periode pembanding, dan rincian berdimensi selain cakupan laporan dilewati.
Atribut `decimals` menyatakan presisi pelaporan dan tidak mengalikan angka.
Berkas iXBRL HTML, PDF, dan Excel belum didukung. Pemetaan tag perlu diverifikasi
terhadap lampiran resmi sebelum impor massal.

## Publikasi dan revisi

- Impor ulang dokumen identik dilewati. Publikasi revisi dengan waktu yang lebih baru disimpan
  sebagai baris baru, sehingga laporan awal tetap dapat dibaca. Jika identitas dan waktu sama
  tetapi isi berbeda, seluruh batch ditolak.
- Jika sumber hanya mencatat tanggal, laporan dianggap tersedia pada akhir hari WIB. Untuk
  beberapa versi laporan yang terbit pada hari yang sama, gunakan waktu resmi masing-masing.
  Importer menolak pencampuran entri bertanggal saja dengan entri berjam pada hari yang sama
  karena urutan publikasinya tidak dapat dipastikan.
- `--as-of` membaca versi terakhir yang sudah dipublikasikan pada batas waktu itu. Pilihan
  `--recorded-as-of` menambahkan batas waktu saat Market Labs sudah mencatat dokumennya.
  Gunakan kedua batas untuk merekonstruksi apa yang tersedia di Market Labs saat itu.
