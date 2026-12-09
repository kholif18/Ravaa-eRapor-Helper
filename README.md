# Ravaa eRapor Helper v2.20 — Versi Web

Pengganti web dari aplikasi Windows `BagMedia_eRapor_Helper_v2.20.exe`.
**GUI frontend asli dipertahankan identik**, backend (SQL + semua pesan)
diimplementasi ulang sebagai server web, dijalankan sebagai container
di home server dan diakses via LAN.

> 🆕 **Baru pertama kali memasang?** Ikuti **[INSTALL.md](INSTALL.md)** — panduan
> dari nol: pasang Docker → unduh → isi `.env` → sambung ke e-Rapor → cek koneksi,
> ditulis untuk pengguna awam.

## Akses

```
http://localhost:8777/
```

Ganti `localhost` dengan hostname server jika aplikasi diakses dari perangkat lain.

> `static/index.html` **tidak bisa** dibuka lewat `file://` — hanya lewat
> server web seperti alamat di atas.

## Struktur

| Path | Isi |
|---|---|
| `main.py` | Server FastAPI: endpoint `/api/method/<Nama>` (pengganti binding Go) + `/api/events` (SSE pengganti `runtime.EventsOnMultiple`) |
| `ops.py` | Seluruh logika fitur — SQL & pesan identik dengan binary asli |
| `db.py` | Koneksi psycopg2, sanitasi JSON, bus event, log `[%s] [%s] %s` |
| `config.py` | DSN, port, branding, `TARIK_SLEEP` |
| `static/` | 217 file frontend hasil ekstrak dari `.exe` (sudah di-brand Ravaa Creative) + `shim.js` |
| `static/shim.js` | Shim `window.go.main.App.*` & `window.runtime.EventsOnMultiple` (disuntik di `index.html` sebelum bundle) |
| `analysis/` | Hasil rekayasa balik dan tangkapan layar uji UI (lokal, tidak di-commit) |
| `tools/` | Skrip ekstrak & uji (`probe_db`, `probe_e2e`, `probe_write`, `probe_ui`) |
| `backups/` | Cadangan `pg_dump` (lokal, tidak di-commit) |

## Konfigurasi `.env`

Kredensial database **tidak ikut di-commit** (repo publik). Salin contohnya lalu isi nilai asli:

```bash
cp .env.example .env    # lalu edit ERAPOR_DSN / DAPODIK_DSN
```

`config.py` memuat `.env` otomatis; `docker-compose.yml` menyuntikkannya lewat `env_file`.
Tanpa `.env`, aplikasi tetap jalan tapi memakai DSN default `127.0.0.1` (tidak akan menemukan database).

### Menyambung ke bundle [e-Rapor SMP (Linux/Docker)](https://github.com/kholif18/erapor-smp-vlinux)

Bundle e-Rapor membuka **jaringan Docker `erapor`**, dan `docker-compose.yml` repo ini
sudah bergabung ke jaringan tersebut (eksternal). Cukup isi satu baris:

```env
ERAPOR_DSN=host=erapor-db port=55575 user=postgres password='rsp_2025*dev_rebornrapor#' dbname=dbraporkemdikbud25
```

| Bagian | Nilai | Keterangan |
|--------|-------|------------|
| `host` | `erapor-db` | Nama container DB e-Rapor (container-to-container).<br>Ganti `127.0.0.1` bila helper dijalankan di atas host. |
| `port` | `55575` | Port PostgreSQL e-Rapor |
| `user` | `postgres` | `POSTGRES_USER` e-Rapor |
| `password` | `rsp_2025*dev_rebornrapor#` | `POSTGRES_PASSWORD` e-Rapor — ganti bila Anda mengubahnya |
| `dbname` | `dbraporkemdikbud25` | `POSTGRES_DB` e-Rapor |

Prasyarat: bundle e-Rapor sudah jalan (`./run.sh`) sehingga jaringan `erapor` ada.

**Uji koneksi:** buka `http://localhost:8777` — bila dropdown **Sekolah** dan
**Semester** terisi (bukan *"Memuat data sekolah..."*), helper sudah tersambung
dan bisa login dengan akun e-Rapor (`administrator` / `administrator`).

`DAPODIK_DSN` **opsional** — hanya dipakai fitur *Tarik Data Murid Dapodik*;
bundle e-Rapor tidak menyertakan database Dapodik. Bila Dapodik berjalan sebagai
container di host yang sama, gunakan `host=host.docker.internal` (sudah dipetakan
lewat `extra_hosts` di `docker-compose.yml`).

### Sesi login

* Token disimpan di `localStorage`, jadi **refresh halaman tidak kembali ke
  layar login** — sesi dan tab terakhir dipulihkan otomatis.
* Logout otomatis setelah **30 menit tanpa aktivitas** (`SESSION_IDLE_MINUTES`),
  dengan batas umur sesi **12 jam** (`SESSION_ABSOLUTE_HOURS`).
* Sesi juga disimpan di `data/sessions.json` sehingga **bertahan saat container
  restart/rebuild**. File ini berisi token login — jangan dibagikan.

## Menjalankan

### Lokal

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py          # http://127.0.0.1:8777/
```

### Container

```bash
rsync -az --exclude '.venv' --exclude 'backups' ./ user@server:~/ravaa-erapor-helper/
ssh user@server 'cd ~/ravaa-erapor-helper && docker compose up -d --build'
# berhentikan:  docker compose down
# lihat log:    docker logs -f ravaa-erapor-helper  (atau lihat logs/app.log)
```

> Di server, file `.env` sudah dibuat terpisah (tidak ikut git). Pastikan ada
> sebelum `docker compose up`.

Container membuka port **8777**. Atur DSN database melalui file `.env` sesuai lingkungan:

* `ERAPOR_DSN` untuk database e-Rapor.
* `DAPODIK_DSN` untuk database Dapodik.

## Backup & restore database (WAJIB sebelum uji perubahan data)

```bash
# backup (tanpa pg_dump lokal -> pakai container database)
ssh user@server "docker exec <database-container> pg_dump -h 127.0.0.1 -p <database-port> \
  -U postgres -d <database-name> -Fc" > backups/erapor_$(date +%Y%m%d_%H%M).dump

# restore
cat backups/erapor_YYYYMMDD_HHMM.dump | ssh user@server \
  "docker exec -i <database-container> pg_restore -h 127.0.0.1 -p <database-port> -U postgres \
   -d <database-name> --clean --if-exists"
```

## Perbedaan dari versi Windows

* **Lisensi dihapus total** — `GetAppInfo` selalu `expired:false`
  (tidak ada layar "Masa Berlaku Aplikasi Habis").
* Branding **Ravaa** — nama aplikasi `Ravaa eRapor Helper` (title, heading,
  navbar), plus QRIS, gambar, dan footer.
* `OpenDownloadPage` tetap membuka URL unduhan bawaan.
* Login: hash asli terverifikasi `sha512(hex(sha512(password)) + salt)`.
* Semua `tahun_ajaran_id` memakai **4 karakter pertama** `semester_id`
  (`20261` → `2026`), persis perilaku binary.

## Hasil uji

* `tools/probe_e2e.py` — semua metode baca (murid 299, guru 18, kelas 18, pembelajaran 131, dashboard 18/299/11/131).
* `tools/probe_write.py` — seluruh jalur tulis (edit murid, status anak,
  alamat ortu, guru lokal, wali kelas, mapel, pindah kelas) **lulus** dan
  datanya dikembalikan ke kondisi semula.
* `tools/probe_ui.py` — Chrome headless: login + 7 tab, **tanpa error JS** (tangkapan layar di `analysis/ui/`).
* `tools/test_tarik_local.py` — Tarik Data Murid end-to-end di Postgres semu
  (docker): wilayah 4 tingkat, pekerjaan, registrasi/sekolah asal, wali →
  `UPDATE tabel_siswa` + `tabel_siswa_pelengkap` (INSERT bila belum ada) →
  fallback NISN → data manual tidak tertimpa → event
  `tarik-alamat-progress` diterima **EventSource browser** → 100% (LULUS).
* Uji sesi (Playwright): refresh memulihkan sesi + tab terakhir, logout idle
  30 menit otomatis, dan token tetap valid setelah container restart (LULUS).
