# IDX Scraper

Near‑real‑time Indonesia Stock Exchange (IDX) data scraper for algorithmic research. All sources are public and free; no paid licenses are required.

## Quick Start

### 1. Install & Setup
```powershell
cd D:\Project\market-labs\idx-scraper
.venv\Scripts\python.exe -m pip install -e .
```

### 2. Environment (`.env`)
```dotenv
# Storage backend: sqlite (default) or postgres
IDX_STORAGE=sqlite
IDX_SQLITE_PATH=./data/idx.db

# Watch‑list (comma‑separated symbols)
IDX_WATCHLIST=BBCA,BBRI,BMRI,TLKM,ASII

# Polling intervals (seconds)
IDX_INDEX_INTERVAL=60
IDX_WATCHLIST_INTERVAL=60

# Market hours (WIB)
IDX_MARKET_OPEN=09:00
IDX_MARKET_CLOSE=16:00

# Transport IDX: auto (HTTP dulu, Chrome cadangan) | http (tanpa browser) | browser
IDX_TRANSPORT=auto

# Hanya perlu bila memakai Chrome (IDX_TRANSPORT=browser atau fallback auto):
# IDX_CHROME_PROFILE_DIR=C:\Users\<you>\AppData\Local\idx-scraper-chrome-p3
```
> **Tip** – Set `IDX_STORAGE=postgres` and add `DATABASE_URL=...` when running in production (PostgreSQL lokal di server yang sama; lihat `DEPLOY-LINUX.md` §4).

### 3. Run the service
```powershell
python -m idx_scraper.cli serve
```
`serve` menjalankan dua hal sekaligus di dalam satu proses:

- **loop polling** — hanya pada hari bursa di dalam `IDX_MARKET_OPEN`–`IDX_MARKET_CLOSE` (default 09:00–16:00 WIB).
- **scheduler cron (APScheduler)** — job 08:50, 16:10, 17:45, 19:20, dan job akhir pekan, jadi tetap bekerja di luar jam polling.

Scheduler hidup di proses `idx serve`, **bukan** di proses API. Kalau hanya
`python -m idx_scraper.api.serve` yang jalan, API tetap melayani data terakhir
tetapi tidak ada data baru yang masuk.

#### Cara menjalankan backend (agar data selalu update)

Backend terdiri dari dua proses yang harus jalan bersamaan, di folder `idx-scraper` dengan venv aktif:

| Proses | Perintah | Fungsi |
| --- | --- | --- |
| API (FastAPI) | `python -m idx_scraper.api.serve --port 8000` | Melayani endpoint `/api/*` untuk frontend (`idx-web/web`, `PUBLIC_API_BASE_URL=http://localhost:8000`) |
| Scheduler | `python -m idx_scraper.cli serve` | Menarik dan menyimpan data IDX (harga, broker, foreign flow) ke database |

```powershell
# Terminal 1: API
python -m idx_scraper.api.serve --port 8000

# Terminal 2: Scheduler (wajib jalan agar data terisi)
python -m idx_scraper.cli serve
```

- Jika hanya API yang jalan, dashboard tetap tampil tetapi data tidak bertambah.
- Loop polling hanya bekerja Senin–Jumat 09:00–16:00 WIB; job cron tetap jalan di luar jam itu (mis. `refresh_preopen` 08:50, `refresh_s2` 16:10, `health_eod` 17:45). Di luar jam pasar, API melayani data EOD terakhir dari `research.latest_pit`.
- Data broker mengikuti hari bursa. Pada Sabtu/Minggu atau hari libur, log `broker summary ...: 0 baris` adalah perilaku normal, bukan error.
- Cek API: `curl http://localhost:8000/health`.

> **Deploy produksi (Linux):** lihat [DEPLOY-LINUX.md](DEPLOY-LINUX.md) — spec server,
> PostgreSQL + urutan skema, unit & timer systemd, nginx + TLS, backup/restore, dan runbook kegagalan.

### 4. Optional one‑off commands
```powershell
python -m idx_scraper.cli snapshot          # fetch a single snapshot
python -m idx_scraper.cli eod 20261005      # fetch EOD for a specific date
python -m idx_scraper.cli seed --days 365   # seed historic OHLCV from Yahoo Finance
```

---

## Framework Analisis Saham (peran → modul → output)
Peta ini **mencerminkan kode yang benar-benar ada** — tiap baris menyebut modul
nyata dan output/tabel nyata. Yang belum ada didaftarkan terpisah di bawah,
supaya tidak diandalkan.

| Peran | Modul | Output nyata |
|-------|-------|--------------|
| **Data engine / ingester** | `client.py`, `cf_transport.py`, `storage.py`, `market_segment.py`, `live_capture.py`; penjadwal di `cli.py` | `raw_eod` (source of truth), `prices_pit`, `index_quotes` / `index_summary_daily`, `stock_quotes` / `stock_summary_daily`, `research.market_segment_daily`, `research.intraday_ticks`, `research.corporate_actions`, `research.quarantine_eod` |
| **Analis Teknikal** | `analysis.py` (SMA20/50, RSI, Bollinger, MACD, ADX; `generate_signal` / `signal_series`) | `research.signal_log` (riwayat BUY/SELL + outcome forward) |
| **Analis Rezim & base‑rate** | `research/regime.py`, `research/events.py` | `research.regime_daily`; event study (median forward & abnormal) dihitung saat diminta |
| **Analis Faktor & kalibrasi IC** | `research/factors.py`, `research/ic.py`, `research/ic_history.py`, `research/monthly_ic.py` | `research.factor_ic_history` (IC, ICIR, t‑stat, bobot) |
| **Analis Aliran (proksi broker)** | `research/broker_activity.py`, `research/orderbook.py`, `broker_flow.py`, `smart_money.py` | skor aktivitas broker + jejak smart money (dihitung); `research.broker_daily` = agregat **per firma se‑pasar**, bukan per saham |
| **Analis Sentimen (dari transaksi, bukan berita)** | `research/sentiment.py` | gauge pasar 0–100 + skor emiten −1..+1, dari arus asing + order book + breadth (dihitung) |
| **Analis Kepemilikan** | `ownership.py`, `ownership_store.py` | `research.ownership` (snapshot pemegang saham) |
| **Sintesis / Researcher** | `research/composite.py`, `services.get_hold_check`, `analytics.get_stock_decision`, `research/recommend.py` | verdict Hold Check, Ruang Keputusan, papan Rekomendasi Beli |
| **Evaluasi / track record** | `research/signal_log.py`, `research/recommendation_log.py`, track record `smart_money` | `research.signal_log`, `research.recommendation_log` + hit‑rate/abnormal per horizon |
| **Simulator (bukan eksekusi)** | `backtest.py`, `api/simulation.py` | equity curve, cost model, ledger rebalance — **tanpa persistensi & tanpa kirim order** |
| **API (read‑only)** | `api/` (`analytics.py`, `services.py`, `app.py`) | JSON lewat connection pool; **nol kalkulasi baru**, hanya membaca DB |
| **Frontend** | `idx-web/web/` (SvelteKit 3 + Tailwind 4, `adapter-static`) | presentasi saja; semua hitungan di backend |

### Belum ada (jangan diandalkan)

| Diklaim dokumen lama | Kenyataan |
|---|---|
| `research.fundamental`, `fundamental_score` | ❌ tidak ada. Tidak ada P/E–PBV di endpoint IDX gratis; `/valuation` hanya z‑score harga terhadap band‑nya sendiri |
| `research.news`, `news_log` (“Analis Berita”) | ❌ tabel itu belum ada. Berita kini masuk ke `news_items` (lihat *API Berita*) |
| `research.tech_signal` | ❌ tidak ada; sinyal disimpan di `research.signal_log` |
| `research.risk_log` (“Risk Management”) | ❌ tidak ada. Sizing/stop baru ada sebagai perhitungan di `research/recommend.py`, belum dipersist |
| “Trader Agent” yang mengirim order | ❌ tidak ada. Yang tersedia hanya simulator backtest |

---

## Rekomendasi Beli (kandidat + level eksekusi + track record)

Menjawab "mana saham yang masuk akal dibeli, di harga berapa, stop di mana?".
Berbeda dari **Hold Check** (yang bertanya "masih layak dipegang?", band
`STRONG HOLD / HOLD / TRIM / EXIT`), modul ini menyusun **daftar kandidat beli
berperingkat se‑pasar** dengan level eksekusi.

* `research/recommend.py` (pure): skor 0–100, `entry_plan`
  (pullback / breakout / trend), stop, target, R/R, `position_size_pct`, dan
  `assign_grades` (peringkat pool harian).
* `research/recommendation_log.py`: log harian `research.recommendation_log` +
  evaluasi forward return T+1 & abnormal vs pasar per grade/horizon.
* **Hanya lapisan terukur yang menggerakkan skor.** Komposisi skor
  (`COMPONENT_WEIGHTS`, per horizon) datang dari walk-forward
  `research/score_eval.py` — gate |t| Newey-West ≥ 1,5 & |edge| ≥ 0,15% per
  fold, shrinkage 0,5, lalu stabilitas tanda lintas fold. Lapisan
  **faktor IC** dan **aliran broker** ikut HANYA bila lolos gate IC-nya sendiri
  — kalau belum, kontribusinya nol dan statusnya disebut apa adanya.
* Tiap kandidat **wajib** punya level pembatalan (stop) yang bisa dihitung;
  kalau tidak, emiten tidak ditampilkan.
* **Grade = peringkat relatif di dalam pool hari itu** (C 25% · B 10% · A 2%
  teratas), bukan ambang skor absolut dan bukan probabilitas. Ambang absolut
  pernah dicoba (kalibrasi 2026-10-06) dan gagal: distribusi skor
  ber-titik-massa membuat band B/C jatuh di ambang yang sama (terukur 28%/28%
  padahal labelnya 10%/25%). Lantai likuiditas tetap **Rp 500 jt** (≈ median
  nilai transaksi harian emiten yang benar-benar diperdagangkan).
* **Hasil walk-forward 2026-10-09 (190 sesi, 3 fold) ditulis apa adanya:**
  komposisi yang lolos gate semuanya berbobot negatif (penalti), jadi skor =
  "seberapa bersih nama dari ciri yang historis merugikan", bukan kekuatan
  kandidat. Bukti OOS pooled: h5 IC +0,010 · **h10 −0,019** · h21 +0,038
  (t 1,95) → `DEFAULT_HORIZON = 21`. Track record pasca-perubahan juga **tidak**
  monoton terhadap grade — itu temuan, bukan alasan menyembunyikan angkanya.
* **Pola jejak smart money tampil sebagai alasan, belum menimbang skor.**
  Bukan karena polanya lemah (`pattern_initiation` edge +3,19% di h21), tapi
  karena `foreign_net` baru tersedia sejak Jul 2026 (~50 sesi) sementara jendela
  train 100 sesi — tak ada fold yang memuat kejadiannya, jadi bobotnya belum
  bisa diukur. Harness-nya sudah siap (`MIN_EDGE_DAYS`) untuk mengukur begitu
  histori memanjang.
* Job harian mengisi log setelah `jejak sinyal`, dan alert Telegram dikirim
  sekali saat sebuah emiten **baru masuk grade A** (`RecommendationState`).
* Alat bantu riset, **bukan** rekomendasi keuangan.

---

## IDX & Cloudflare (tanpa browser)
Endpoint JSON IDX memang di belakang Cloudflare, tapi **tidak butuh browser**.
curl_cffi sudah cukup: dengan `impersonate="chrome124"` seluruh endpoint yang
dipakai (`GetIndexList`, `GetStockSummary`, `GetBrokerSummary`,
`GetTradingInfoDaily`, `GetSecuritiesStock`) menjawab 200 tanpa kuki apa pun.
Diuji 15 Okt 2026: 23/23 permintaan 200 selama 45 menit tanpa satu pun proses
browser hidup. (Catatan lama di dokumen ini — "wajib Chrome headful" — sudah
tidak berlaku.)

| `IDX_TRANSPORT` | Perilaku |
|---|---|
| `auto` (default) | HTTP dulu; Chrome dibuka **hanya** kalau IDX menolak, lalu HTTP diistirahatkan `IDX_HTTP_COOLDOWN_SEC` (default 600s) |
| `http` | Tanpa browser sama sekali — mode server Linux, tanpa Chrome & Xvfb |
| `browser` | Selalu lewat Chrome (perilaku lama) |

`IDX_IMPERSONATE` (default `chrome124`) adalah satu-satunya tombol bila suatu
hari Cloudflare memperketat pemeriksaan fingerprint.

**Uji 16 Okt 2026**: keluarga Chrome sudah ditolak (`chrome124`, `chrome131`,
`chrome136` → `403` di `GetIndexList`), sedangkan `safari18_0` dan `firefox135`
dijawab `200`. Kalau EOD tiba-tiba 0 baris dengan `status 403`, ganti ke
`IDX_IMPERSONATE=safari18_0` dulu sebelum menuduh yang lain — dan catat tanggal
ujinya, karena fingerprint bisa tertutup lagi kapan saja.

### Cadangan: Chrome headful (opsional)
Hanya terpakai bila `IDX_TRANSPORT=auto` dan IDX menolak jalur HTTP, atau bila
`IDX_TRANSPORT=browser`. Butuh Google Chrome terpasang dan Playwright
(`pip install -e ".[browser]"`); di Linux tanpa display jalankan di bawah `xvfb-run`.

1. Export a working Chrome profile (e.g. *Profile 3*) to a dedicated folder:
```powershell
$src = "$env:LOCALAPPDATA\Google\Chrome\User Data"
$dst = "$env:LOCALAPPDATA\idx-scraper-chrome-p3"
robocopy "$src\Profile 3" "$dst\Profile 3" /E /XD Cache "Code Cache" GPUCache
Copy-Item "$src\Local State" "$dst\Local State"
```
2. Point `IDX_CHROME_PROFILE_DIR` in `.env` to that folder.
3. The scheduler automatically launches Chrome with this profile; no further action is needed.

> **Gotchas**
> * Chrome refuses two simultaneous instances on the same `user-data-dir`. Use a different temporary profile for manual runs.
> * The first run may fail with `Execution context destroyed`; simply retry once.

---

## Storage & Schemas
* **SQLite** – default, file `./data/idx.db` (local development).
* **PostgreSQL** – production; set `IDX_STORAGE=postgres` and `DATABASE_URL` in `.env`. The schema is created on first connection (`sql/schema.sql` is the same DDL, for manual runs).

### Core Tables (excerpt)
| Table | Description |
|-------|-------------|
| `raw_eod` | Raw end‑of‑day data from IDX (`GetStockSummary`). |
| `prices_pit` / `research.prices_asof_adj` | Point‑in‑time price series (bitemporal, no look‑ahead). |
| `index_quotes` / `index_summary_daily` | Live IHSG composite quote (official close). |
| `research.market_segment_daily` | Daily aggregation of **regular** vs **non‑regular** market volume/value. |
| `research.signal_log` | BUY/SELL signal history. |
| `research.factor_ic_history` | Information‑Coefficient for factor models. |
| `research.recommendation_log` | Daily buy-candidate log (grade + execution levels) whose forward outcomes are measured. |

---

## API Reference (FastAPI – `/api`)

Base URL lokal: `http://localhost:8000`. Sumber kebenaran selalu
`GET /openapi.json`; tabel di bawah adalah ringkasan endpoint yang dipakai
`idx-web`.

**Tidak ada autentikasi.** API ini dirancang untuk jaringan lokal/tepercaya
(lihat docstring `src/idx_scraper/api/app.py`): jangan diekspos ke internet tanpa
menambah autentikasi dan rate limit.

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Simple health check (exit 0 = OK). |
| `/api/freshness` | GET | Kesegaran data per sumber. |
| `/api/market/overview` | GET | IHSG: quote terbaru, breadth, nilai transaksi. |
| `/api/market/leaders` | GET | Papan pemimpin (gainers/losers/value). |
| `/api/search` | GET | Cari emiten berdasarkan kode/nama. |
| `/api/watchlist` | GET | Daftar watchlist + quote terakhir. |
| `/api/watchlist` | PUT | Ganti seluruh isi watchlist. |
| `/api/watchlist` | POST | Tambah kode ke watchlist. |
| `/api/watchlist/{code}` | DELETE | Hapus kode dari watchlist. |
| `/api/stocks/{code}/technical` | GET | Seri indikator teknikal untuk chart. |
| `/api/stocks/{code}/fundamentals` | GET | Histori laporan keuangan dan dokumen sumber per emiten. |
| `/api/foreign-flow` | GET | Arus asing se-pasar. |
| `/api/smart-money/patterns` | GET | Papan pola jejak smart money. |
| `/api/screener/value` | GET | Saham di bawah median valuasi industri yang tutup dalam zona pullback Fibonacci. |
| `/api/cache/clear` | POST | Bersihkan cache API. |
| `/api/chart-tools/{code}` | GET | Deteksi, transaksi, dan simulasi harga. |

---

## Scheduler & Jobs

Jalankan scheduler dengan `idx serve` (APScheduler, zona WIB).

| Tugas | Jadwal |
|---|---|
| Harga indeks dan watchlist | Setiap 60 detik saat sesi bursa |
| Refresh pra-buka | Senin?Jumat 08:50 |
| Refresh sesi I | Senin?Kamis 12:00, Jumat 11:30 |
| Refresh penutupan | Senin?Jumat 16:10 |
| Pemeriksaan dan pengisian harga yang tertinggal | Saat startup dan setiap jam 16:30?20:30 pada hari bursa |
| Pemeriksaan kesegaran EOD | Senin?Jumat 17:45 |
| Refresh akhir pekan | 08:45 dan 16:00 |

Sapuan harga per emiten berjalan jika `IDX_LIVE_TOP` diatur di atas nol.
Impor fundamental bulanan tetap dijalankan terpisah.

## CLI Commands
```powershell
python -m idx_scraper.cli snapshot                # one‑off fetch
python -m idx_scraper.cli serve                   # start scheduler
python -m idx_scraper.cli eod [YYYYMMDD]           # fetch specific EOD
python -m idx_scraper.cli seed [--days N]        # seed historic OHLCV from Yahoo
python -m idx_scraper.cli signals                 # list BUY/SELL signals
python -m idx_scraper.cli signal-log              # view signal history
python -m idx_scraper.cli recommendations [--months N]  # backfill + track record kandidat beli
python -m idx_scraper.cli health                # health‑check (exit 0 = OK)
python -m idx_scraper.cli ic [--days N]         # compute IC and store in factor table
python -m idx_scraper.cli alerts [--test]        # send Telegram alerts for signal changes
python -m idx_scraper.cli ownership [--codes AA,BB] [--all] [--date YYYY-MM-DD]
python -m idx_scraper.cli trade-summary [--date YYYY-MM-DD] [--rebuild]
python -m idx_scraper.cli watchlist               # fetch current watch‑list prices
python -m idx_scraper.cli source [YAHOO|IDX]      # view/set live data source
```

### Back‑fill Scripts (run manually or via scheduler)
* `scripts/refresh_idx_fundamentals.py` — impor EPS trailing, nilai buku per saham, ROE dan tanggal laporan dari Statistik Digital IDX. Jalankan `python -m scripts.refresh_idx_fundamentals --month YYYY-MM` setelah publikasi bulan tersebut tersedia. Tanpa argumen, perintah memilih bulan kalender sebelumnya.
* `scripts/backfill_broker_eod.py`
* `scripts/backfill_index_eod_idx.py`
* `scripts/backfill_index_history_yahoo.py` — isi riwayat harian IHSG (COMPOSITE) dari Yahoo untuk rentang tanggal yang bolong ke `index_summary_daily`; **tidak menyentuh** `index_quotes` dan tidak menimpa baris yang sudah ada (nilai resmi IDX tetap menang).
* `scripts/backfill_corp_actions.py`
* `scripts/backfill_raw_eod.py` — backfill EOD IDX resmi; berjeda 4 s (`--pace`) + deteksi blokir 403/429 (berhenti dengan tanggal resume, bukan salah hitung libur). Gunakan `--ulang` untuk menarik ulang tanggal yang sudah ada (upsert semua kolom).
* `scripts/check_eod_gaps.py` — cari hari kerja yang **sama sekali tanpa sesi** di `research.raw_eod` lalu tarik ulang per hari (satu transaksi per sesi; `--dry-run` untuk melihat lubang tanpa menyentuh IDX). Ini pencari **hari kosong, bukan pencari kolom kosong** — untuk kolom yang bolong pakai `repair_foreign_flow.py`. Hari libur bursa dan tanggal di luar jendela retensi IDX (±720 hari) bukan kegagalan (exit tetap 0).
* `scripts/repair_foreign_flow.py` — tambal kolom foreign NULL pada sesi yang **sudah ada**: tarik ulang per sesi (`--start-date/--end-date`, jeda `--pace` 4 s, `--limit` untuk uji cepat), tulis **hanya** `foreign_buy/sell/net` lewat penjaga `foreign_net is null` + `ingested_at=now()` (idempoten, OHLCV tak tersentuh, terbitkan versi `prices_pit` baru), sesi tanpa kolom NULL dilewati tanpa request IDX, dan blokir 403/429 berhenti dengan tanggal resume + exit 1.
* `scripts/backfill_eod_yahoo.py`
* `scripts/intraday_capture.py`
* `scripts/refresh_sector_map.py`
* `scripts/backfill_market_segment.py`

---

## Health‑Check & Monitoring
* `cli health` memeriksa **empat** hal dan berhenti dengan exit 1 kalau salah satu
  bermasalah (`idx health || kirim-alert` aman dipakai cron). Sesi hari ini yang
  belum terbit bukan "bermasalah": labelnya `SESI BERJALAN — belum jatuh tenggat
  17:30 WIB` dan exit code-nya 0, jadi cron tidak berbunyi tiap siang. Labelnya
  dipilih dari sebabnya: `TELAT` (lewat tenggat), `TERTINGGAL` (sesi lampau yang
  belum masuk, termasuk sesi Jumat yang hilang saat akhir pekan), `CEK KONFIGURASI`
  (`DATABASE_URL` tidak diset).
  1. **kesegaran** — hari bursa yang diharapkan vs tanggal EOD terbaru
  2. **cakupan kolom** — `foreign_*` bolong di `sessions` sesi terakhir
  3. **sesi separuh** — baris per sesi di bawah 50% median jendela (ciri insert tersela)
  4. **lubang sesi** — hari bursa tanpa baris di antara sesi pertama & terakhir

  Pemeriksa 3 melewati sesi hari ini: sesi yang sedang ditulis (jaring kedua baru
  menarik EOD sesi ini pukul 17:30) bukan kerusakan. Kalau sesi itu tetap kurang,
  cek sesi berikutnya yang mengadukan — kerusakan ketahuan dalam ≤1 sesi.
  (Pemeriksa 4 tidak butuh perlakuan itu: lubang hanya dihitung di dalam rentang
  sesi yang sudah ada, jadi sesi hari ini tak pernah bisa muncul di sana.)
* **"Tidak ada yang diperiksa" ≠ hijau.** Kalau `research.raw_eod` kosong atau
  `DATABASE_URL` tidak diset, pemeriksa 2–4 lolos tanpa suara; `idx health`
  menghitungnya bermasalah (exit 1, `CEK KONFIGURASI`/`TIMPANG`) dan job Telegram
  mengirim satu pesan "Penjaga data tidak memeriksa apa pun" (satu, bukan tiga —
  akar masalahnya sama).
* **Perbaikan "sesi separuh"**: `python -m scripts.backfill_raw_eod --start-date
  <tgl> --end-date <tgl> --ulang`. `--ulang` wajib — tanpa itu backfill melewati
  tanggal yang sudah ada, dan justru itulah definisi sesi separuh.
* Kartu "Kesehatan Data" di dashboard (`GET /api/data-health`) membaca pemeriksa
  yang sama, jadi cerita di layar dan alarm Telegram tidak pernah berbeda.
  Bedanya cuma penyajian: kartu menampilkan empat tingkat keparahan, CLI memakai
  exit code.
* Tiap pemeriksa di jalur alarm punya penangkap sendiri: satu yang melempar
  (DB putus) hanya kehilangan laporannya sendiri, alarm jalur lain tetap jalan.
* Telegram notifications (via `src/idx_scraper/notify.py`) are sent for:
  * Scheduler start / stop
  * Job failures
  * Data‑lag warnings
* Optional Prometheus metrics – enable with `IDX_PROMETHEUS=true` in `.env` (exposes `/metrics`).

---

## Logo Emiten (TradingView)
* Script: `scripts/fetch_tradingview_logos.py` mengambil logo dari halaman `tradingview.com/symbols/IDX-{KODE}/` untuk setiap kode di `stock_summary_daily`.
* Output: `idx-web/public/logos/{KODE}.png|svg` dan `idx-web/public/logos/manifest.json` (status `ok` / `fallback` / `failed`).
* Jalankan (dari `idx-scraper/`): `.\.venv\Scripts\python.exe scripts\fetch_tradingview_logos.py`. Kode yang sudah `ok` dilewati; `--only BBCA,TLKM` untuk kode tertentu, `--force` untuk unduh ulang.
* UI (`idx-web/web/src/lib/components/TickerLogo.svelte`) memakai logo lokal bila `ok`, selain itu monogram.
* **Hak cipta: [BELUM TERVERIFIKASI].** Logo milik masing-masing emiten dan TradingView. Gunakan hanya untuk tampilan internal; cek lisensi sebelum dipublikasikan.

---

## Glossary
* **EOD** – End‑of‑Day snapshot.
* **PIT** – Point‑In‑Time, bitemporal view without look‑ahead bias.
* **Regular market** – Trades during official IDX session (09:00‑16:00 WIB).
* **Non‑regular market** – After‑hours / pre‑market trades (captured via Yahoo fallback).
* **Chrome Transport** – Playwright‑Chrome process yang me‑reuse kuki Cloudflare. Cadangan opsional; jalur utama sekarang HTTP murni (`HttpTransport`).
* **Back‑fill** – Re‑compute historic aggregates after a schema or source change.

---

*Last updated: 2026‑10‑25*
