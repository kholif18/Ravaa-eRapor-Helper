"""Konfigurasi aplikasi Ravaa eRapor Helper (versi web).

Nilai rahasia (DSN database) diambil dari environment, atau dari file
`.env` di folder yang sama (file `.env` tidak ikut di-commit ke git —
lihat `.env.example`).
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def _load_env_file(path: str) -> None:
    """Muat pasangan KEY=VALUE sederhana ke os.environ (tidak menimpa
    variabel yang sudah ada di environment proses)."""
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                # buka tanda kutip bila mengapit nilai
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
                if key:
                    os.environ.setdefault(key, val)
    except OSError:
        pass


_load_env_file(os.path.join(BASE_DIR, ".env"))

VERSION = "v2.20"
APP_TITLE = "Ravaa eRapor Helper"
DOWNLOAD_URL = "https://smpn4kertosono.sch.id/bagmedia/"

# DSN database e-Rapor (container erapor-db / postgres:14)
ERAPOR_DSN = os.environ.get(
    "ERAPOR_DSN",
    "host=127.0.0.1 port=5432 user=postgres dbname=dbraporkemdikbud25",
)

# DSN database Dapodik (container dapodik_db / postgres:11, auth trust)
DAPODIK_DSN = os.environ.get(
    "DAPODIK_DSN",
    "host=127.0.0.1 port=5432 user=postgres dbname=pendataan connect_timeout=5",
)

# File log (format sama dengan aplikasi asli: [%s] [%s] %s\n)
LOG_FILE = os.environ.get("LOG_FILE", os.path.join(BASE_DIR, "app.log"))

# Sesi login. Disimpan di file agar sesi tidak hilang saat container restart.
SESSION_FILE = os.environ.get("SESSION_FILE", os.path.join(BASE_DIR, "data", "sessions.json"))
SESSION_IDLE_MINUTES = int(os.environ.get("SESSION_IDLE_MINUTES", "30"))
SESSION_ABSOLUTE_HOURS = int(os.environ.get("SESSION_ABSOLUTE_HOURS", "12"))

# Port HTTP
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8777"))

# Jeda antar baris pada proses Tarik Alamat (detik) — meniru time.Sleep di versi asli
TARIK_SLEEP = float(os.environ.get("TARIK_SLEEP", "0.05"))
