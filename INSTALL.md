# 📦 Panduan Pemasangan (INSTALL)

Panduan langkah-demi-langkah untuk **orang awam** — memasang **Ravaa eRapor Helper**
dari nol sampai siap dipakai. Tidak perlu tahu pemrograman; ikuti urutannya.

> **Ringkasan 5 langkah:**
> 1. Pasang Docker → 2. Unduh repo → 3. Salin `.env.example` jadi `.env`
> 4. Sambungkan ke database e-Rapor → 5. `docker compose up -d --build`

---

## Daftar Isi

- [1. Apa yang Anda Butuhkan](#1-apa-yang-anda-butuhkan)
- [2. Pasang Docker (Windows / macOS / Linux)](#2-pasang-docker-windows--macos--linux)
- [3. Unduh Aplikasi](#3-unduh-aplikasi)
- [4. Siapkan File `.env`](#4-siapkan-file-env)
- [5. Menjalankan — Versi Container (Disarankan)](#5-menjalankan--versi-container-disarankan)
- [6. Menjalankan — Versi Lokal (Tanpa Docker)](#6-menjalankan--versi-lokal-tanpa-docker)
- [7. Menyambung ke e-Rapor SMP](#7-menyambung-ke-e-rapor-smp)
- [8. Cek Berhasil atau Tidak](#8-cek-berhasil-atau-tidak)
- [9. Masalah Umum](#9-masalah-umum)
- [10. Deploy ke Server (VPS)](#10-deploy-ke-server-vps)
- [11. Pertanyaan yang Sering Ditanyakan](#11-pertanyaan-yang-sering-ditanyakan)

---

## 1. Apa yang Anda Butuhkan

| Kebutuhan | Keterangan |
|-----------|-----------|
| Komputer / server | Windows 10/11, macOS, atau Linux |
| RAM | Minimal **1 GB** |
| Disk kosong | Minimal **500 MB** |
| Database e-Rapor | **Wajib jalan dulu** — lihat [langkah 7](#7-menyambung-ke-e-rapor-smp) |
| Internet | Saat unduh saja |

> Versi **container** (disarankan): hanya perlu Docker — Python & dependensi
> sudah dibundel di dalam image.
> Versi **lokal**: butuh Python 3.10+ sendiri.

---

## 2. Pasang Docker (Windows / macOS / Linux)

**Windows / macOS:** unduh Docker Desktop di <https://www.docker.com/products/docker-desktop/> →
install → buka aplikasinya → tunggu ikon paus berhenti bergerak.

**Ubuntu / Debian:**

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"
newgrp docker
```

**AlmaLinux / RockyLinux / CentOS:**

```bash
sudo dnf -y install dnf-plugins-core
sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
newgrp docker
```

Cek kesiapan:

```bash
docker --version          # muncul versi Docker
docker compose version    # muncul versi Compose
```

---

## 3. Unduh Aplikasi

### Cara A — lewat git (disarankan)

```bash
git clone https://github.com/kholif18/Ravaa-eRapor-Helper.git
cd Ravaa-eRapor-Helper
```

### Cara B — unduh ZIP

1. Buka <https://github.com/kholif18/Ravaa-eRapor-Helper>
2. **Code** → **Download ZIP** → ekstrak:

```bash
cd Ravaa-eRapor-Helper-main
```

---

## 4. Siapkan File `.env`

`.env` **tidak ikut di repo** (berisi kredensial). Salin dari contohnya:

```bash
cp .env.example .env
```

Lalu buka `.env` dengan editor teks (Notepad / VS Code / nano) dan isi:

```env
ERAPOR_DSN=host=erapor-db port=55575 user=postgres password='rsp_2025*dev_rebornrapor#' dbname=dbraporkemdikbud25
```

### Arti tiap bagian

| Bagian | Contoh | Arti |
|--------|--------|------|
| `host=` | `erapor-db` | **Nama container** database e-Rapor → untuk container-to-container.<br>Ganti `127.0.0.1` bila helper jalan **di atas host** (tanpa Docker). |
| `port=` | `55575` | Port PostgreSQL e-Rapor |
| `user=` | `postgres` | Username database |
| `password=` | `'rsp_2025*dev_rebornrapor#'` | Password database — **samakan** dengan `.env` e-Rapor |
| `dbname=` | `dbraporkemdikbud25` | **Nama database** (bukan nama container!) |

> ⚠️ `host=` dan `dbname=` sering tertukar. Ingat: **host = nama container,
> dbname = nama database**.

### Nilai lengkap bisa dilihat dari e-Rapor

Semua nilai di atas ada di file **`.env` milik bundle e-Rapor**:

| Di `.env` e-Rapor | Jadi di `.env` helper |
|---|---|
| `database.default.database` | `dbname=` |
| `database.default.username` | `user=` |
| `database.default.password` | `password=` |
| `database.default.port` | `port=` |
| *(tidak ada — nama container)* | `host=erapor-db` |

---

## 5. Menjalankan — Versi Container (Disarankan)

```bash
docker compose up -d --build
```

Tunggu sampai selesai (1–3 menit pertama), lalu cek status:

```bash
docker ps
# harus ada container ravaa-erapor-helper dengan status "healthy"
```

Lihat log bila perlu:

```bash
docker logs -f ravaa-erapor-helper
# berhenti melihat log: tekan Ctrl + C
```

Aplikasi terbuka di: **http://localhost:8777**

### Perintah sehari-hari

| Aksi | Perintah |
|------|----------|
| Jalankan | `docker compose up -d` |
| Setelah mengubah kode | `docker compose up -d --build` |
| Berhenti | `docker compose down` |
| Log | `docker logs -f ravaa-erapor-helper` |
| Isi ulang `.env` | edit `.env` lalu `docker compose up -d` |

### Sesi login (otomatis)

* **Refresh halaman tidak logout** — sesi dan tab terakhir dipulihkan.
* **Logout otomatis** setelah 30 menit tanpa aktivitas.
* Sesi disimpan di folder `data/` (volume Docker), jadi tetap aktif setelah
  container restart/rebuild. Folder ini berisi token — jangan dibagikan.
* Ubah batas waktu lewat `.env` bila perlu:
  `SESSION_IDLE_MINUTES=30` dan `SESSION_ABSOLUTE_HOURS=12`.

---

## 6. Menjalankan — Versi Lokal (Tanpa Docker)

Butuh **Python 3.10+**. Cek: `python3 --version`

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ERAPOR_DSN="host=127.0.0.1 port=55575 user=postgres password='rsp_2025*dev_rebornrapor#' dbname=dbraporkemdikbud25" \
  .venv/bin/python main.py
```

> Windows: hapus `\` di akhir baris, atau tulis satu baris penuh.
> Catatan: versi lokal **tidak ikut** `docker-compose.yml`; nilai DSN harus
> diset lewat variabel lingkungan seperti di atas (file `.env` tetap terbaca `config.py`).

---

## 7. Menyambung ke e-Rapor SMP

Helper **memakai database yang sama** dengan e-Rapor — tidak ada impor/ekspor data.

### Prasyarat

1. Bundle **[e-Rapor SMP 2025.2 (Linux/Docker)](https://github.com/kholif18/erapor-smp-vlinux)**
   sudah terpasang dan jalan:

   ```bash
   cd erapor-smp-vlinux
   ./run.sh            # tunggu sampai muncul "✅ Database siap"
   ```

2. Pastikan jaringan `erapor` ada:

   ```bash
   docker network ls | grep erapor     # harus muncul: erapor
   ```

3. Isi `.env` helper sesuai [langkah 4](#4-siapkan-file-env).

4. Jalankan helper: `docker compose up -d --build`

### Bila helper dipakai di komputer/OS lain (bukan satu mesin dengan e-Rapor)

e-Rapor membuka port ke host: **55575**. Maka pakai IP komputer e-Rapor:

```env
ERAPOR_DSN=host=<IP_SERVER> port=55575 user=postgres password='...' dbname=dbraporkemdikbud25
```

Contoh: `host=192.168.1.10`. Cek IP dengan `ip addr` (Linux) atau
`ipconfig` (Windows).

---

## 8. Cek Berhasil atau Tidak

Buka **http://localhost:8777**

| Tanda | Arti |
|-------|------|
| Dropdown **Sekolah** & **Semester** **terisi** | ✅ Koneksi database sukses |
| Dropdown *"Memuat data sekolah..."* | ❌ `.env` belum benar / e-Rapor belum jalan |

Login memakai **akun e-Rapor** (mis. `administrator` / `administrator`).

### Cek dari terminal

```bash
docker ps                                    # ravaa-erapor-helper: healthy
curl -s http://localhost:8777/api/version    # {"version":"v2.20", ...}
```

---

## 9. Masalah Umum

### `docker: command not found`

Docker belum terpasang / Docker Desktop belum dibuka. Lihat [langkah 2](#2-pasang-docker-windows--macos--linux).

### `.env` not found / container langsung mati

```bash
cp .env.example .env     # file .env belum dibuat
docker compose up -d
```

### Dropdown "Memuat data sekolah..." tidak terisi

1. Pastikan e-Rapor jalan: `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8534/` → `200`
2. Pastikan jaringan ada: `docker network ls | grep erapor`
3. Uji nama container dari dalam helper:

   ```bash
   docker exec ravaa-erapor-helper python -c "import socket;print(socket.gethostbyname('erapor-db'))"
   ```

   - Muncul IP (mis. `172.x.x.x`) → nama container benar, lanjut ke 4.
   - Error `Name or service not known` → container helper belum masuk jaringan:
     jalankan ulang `docker compose up -d --build` di folder helper
     (lihat `networks: erapor` di `docker-compose.yml`).
4. Cek isi `.env` — perhatikan tanda kutip pada password.

### `password authentication failed`

Password di `.env` helper tidak sama dengan `.env` e-Rapor. Samakan, lalu:

```bash
docker compose up -d        # di folder helper
```

### `port is already allocated` (8777)

Ubah `docker-compose.yml` baris `- "8777:8777"` → `- "9777:8777"`, lalu
`docker compose up -d` dan buka `http://localhost:9777`.

### Perubahan tampilan tidak muncul (favicon/logo lama)

Browser menyimpan favicon terpisah. Gunakan **Ctrl + Shift + R** (Windows/Linux)
atau **Cmd + Shift + R** (macOS) sekali.

### Versi tampil `vv2.20`

Frontend menambah awalan `v` sendiri. Versi dikirim dari backend tanpa awalan `v`
(`ops.py` → `get_app_info()`). Pastikan image dibangun ulang:
`docker compose up -d --build`.

### Ingin memakai versi lokal + container e-Rapor di mesin yang sama

Ganti `host=erapor-db` menjadi `host=127.0.0.1` di perintah
[langkah 6](#6-menjalankan--versi-lokal-tanpa-docker) (karena dari host, port
`55575` sudah terbuka).

---

## 10. Deploy ke Server (VPS)

```bash
# 1. pindahkan kode
rsync -az --exclude '.venv' --exclude 'backups' --exclude '.env' ./ user@server:~/ravaa-eRapor-Helper/

# 2. di server
ssh user@server
cd ~/ravaa-eRapor-Helper
cp .env.example .env
nano .env                       # isi ERAPOR_DSN sesuai database asli
docker compose up -d --build
```

Buka `http://IP_SERVER:8777`.

> File `.env` sengaja **tidak ikut rsync/git** — selalu dibuat/diisi ulang di server.

---

## 11. Pertanyaan yang Sering Ditanyakan

**Q: Apakah e-Rapor harus dipasang juga?**
A: Ya. Helper adalah *pendamping* — semua data (murid, guru, nilai, alamat) dibaca
& ditulis langsung ke database e-Rapor.

**Q: Perlu impor/ekspor file?**
A: Tidak. Keduanya memakai database yang sama.

**Q: Fitur "Tarik Data Murid Dapodik" tidak jalan?**
A: Normal bila Anda tidak punya database Dapodik. Isi `DAPODIK_DSN` bila ada.
Fitur ini menyalin alamat, telepon, nama & pekerjaan orang tua/wali, sekolah
asal, anak ke, dan kelas diterima; kolom yang sudah diisi manual tidak ditimpa.
Fitur lain tetap jalan tanpa Dapodik.

**Q: Kenapa saya tidak perlu login ulang setelah refresh/restart?**
A: Sesi disimpan di `localStorage` + folder `data/`. Sesi berakhir otomatis
setelah 30 menit tanpa aktivitas, atau 12 jam sejak login.

**Q: Berapa port yang dipakai?**
A: **8534** = e-Rapor, **8777** = helper, **55575** = PostgreSQL e-Rapor.

**Q: Data saya aman?**
A: Helper hanya membaca/menulis ke database e-Rapor. Satu-satunya data yang
disimpan sendiri adalah file sesi login di `data/sessions.json` (berisi token).
Backup data utama tetap dilakukan di sisi e-Rapor.

---

## 🔗 Tautan Terkait

- [README lengkap](README.md)
- [e-Rapor SMP 2025.2 (Linux/Docker)](https://github.com/kholif18/erapor-smp-vlinux)
- [INSTALL e-Rapor](https://github.com/kholif18/erapor-smp-vlinux/blob/main/INSTALL.md)
