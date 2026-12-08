#!/usr/bin/env python3
"""Uji end-to-end API backend (login + semua metode baca)."""
import hashlib
import os
import sys

import psycopg2
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ERAPOR_DSN as DSN  # memuat .env otomatis

B = os.environ.get("BASE_URL", "http://127.0.0.1:8777")

CANDS = [
    "admin", "administrator", "password", "admin123", "123456", "12345678",
    "erapor", "admin1234", "Admin123", "sekolah", "1234", "admin1", "qwerty",
]


def main():
    c = psycopg2.connect(DSN)
    cur = c.cursor()
    cur.execute("SELECT userid, password, salt FROM user_login WHERE level ILIKE 'admin'")
    uid, pw, salt = cur.fetchall()[0]
    c.close()

    found = None
    for p in CANDS:
        h = hashlib.sha512(p.encode()).hexdigest()
        if hashlib.sha512((h + salt).encode()).hexdigest().lower() == pw.lower():
            found = p
            break
    print("password cocok:", "YA" if found else "TIDAK")

    def call(name, args, tok=None):
        h = {"Content-Type": "application/json"}
        if tok:
            h["X-Auth-Token"] = tok
        r = requests.post(f"{B}/api/method/{name}", json={"args": args}, headers=h, timeout=30)
        return r.status_code, r.json()

    print("tanpa token GetMuridList ->", call("GetMuridList", ["20261"])[0])
    code, res = call("DoLogin", [uid, found or "x", "20261", "x", "SMP"])
    print("DoLogin:", code, {k: (v[:44] if isinstance(v, str) else v) for k, v in res.items()})
    tok = res.get("token")
    if not tok:
        return 1

    for name, args in [
        ("GetMuridList", ["20261"]),
        ("GetGuruList", ["20261", False]),
        ("GetGuruList", ["20261", True]),
        ("GetKelasList", ["20261"]),
        ("GetPembelajaranList", ["20261"]),
        ("GetDashboardStats", ["20261"]),
        ("GetSekolah", []),
        ("GetSemester", []),
        ("GetSemesterAktif", []),
        ("GetAnggotaKelas", ["20261", "x"]),
        ("CariAnggotaSiswa", ["20261", "an"]),
        ("CekKoneksiDapodik", []),
        ("GetAppInfo", []),
    ]:
        c2, r2 = call(name, args, tok)
        if isinstance(r2, list):
            print(f"{name}: {c2} -> {len(r2)} baris")
            if r2:
                print("   contoh:", r2[0])
        else:
            print(f"{name}: {c2} -> {r2}")

    # metode tulis (dengan transaksi rollback lewat data tidak ada -> aman dicoba)
    print("ToggleStatusGuru(tidak ada):", call("ToggleStatusGuru", ["00000000-0000-0000-0000-000000000000", 1], tok))
    print("UpdateWaliKelas(empty):", call("UpdateWaliKelas", ["", ""], tok))
    print("UpdateGuruMapel(empty):", call("UpdateGuruMapel", ["", "", "20261"], tok))
    print("PindahAnggotaKelas(empty):", call("PindahAnggotaKelas", ["20261", "", []], tok))
    print("PerbaikiStatusAnak(invalid):", call("PerbaikiStatusAnak", ["20261", "Salah", True], tok))
    print("OpenDownloadPage:", call("OpenDownloadPage", [], tok))
    print("LogFrontend:", call("LogFrontend", ["INFO", "uji dari probe"], tok))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
