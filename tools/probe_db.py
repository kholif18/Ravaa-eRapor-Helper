#!/usr/bin/env python3
"""Probe skema & koneksi DB e-Rapor + Dapodik (read-only)."""
import os, sys, psycopg2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ERAPOR_DSN, DAPODIK_DSN  # memuat .env otomatis

TABLES = [
    "tabel_siswa", "tabel_siswa_pelengkap", "tabel_anggotakelas", "tabel_kelas",
    "tabel_ptk", "tabel_ptk_pelengkap", "tabel_ptk_terdaftar", "tabel_pembelajaran",
    "tabel_sekolah", "semester", "user_login", "tabel_kurikulum",
    "tabel_cat_wali", "tabel_nilai_formatif", "tabel_sumatif_pas",
    "tabel_deskripsi", "tabel_deskripsi_tengah", "tabel_ptspas",
]

def main():
    print("=== e-Rapor ===")
    try:
        conn = psycopg2.connect(ERAPOR_DSN, connect_timeout=6)
    except Exception as e:
        print("GAGAL:", e)
        return 1
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "SELECT table_name, column_name, data_type, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema='public' AND table_name = ANY(%s) "
        "ORDER BY table_name, ordinal_position",
        (TABLES,),
    )
    for t, c, dt, nul, dflt in cur.fetchall():
        print(f"{t:26s} {c:26s} {dt:20s} {'NULL' if nul=='YES' else 'NOT NULL':9s} {dflt or ''}")

    print("\n=== user_login ===")
    cur.execute("SELECT userid, nama, level, is_active, length(password), length(COALESCE(salt,'')) FROM user_login")
    for r in cur.fetchall():
        print(r)

    print("\n=== semester ===")
    cur.execute("SELECT semester_id, nama_semester, periode_aktif FROM semester ORDER BY semester_id DESC")
    for r in cur.fetchall():
        print(r)

    print("\n=== tabel_sekolah kolom ===")
    cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name='tabel_sekolah' ORDER BY ordinal_position")
    print([f"{a}:{b}" for a, b in cur.fetchall()])
    cur.execute("SELECT nama, npsn, nm_kepsek, nip_kepsek FROM tabel_sekolah LIMIT 1")
    print(cur.fetchone())
    conn.close()

    print("\n=== Dapodik ===")
    try:
        d = psycopg2.connect(DAPODIK_DSN, connect_timeout=6)
        d.autocommit = True
        c2 = d.cursor()
        c2.execute("SELECT count(*) FROM \"peserta_didik\" WHERE \"alamat_jalan\" IS NOT NULL")
        print("alamat_jalan count:", c2.fetchone())
        c2.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name='peserta_didik' AND table_schema='public' ORDER BY ordinal_position")
        print("pd cols:", [f"{a}:{b}" for a, b in c2.fetchall()][:40])
        d.close()
    except Exception as e:
        print("Dapodik GAGAL:", e)
    return 0

if __name__ == "__main__":
    sys.exit(main())
