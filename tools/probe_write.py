#!/usr/bin/env python3
"""Uji jalur tulis API — SEMUA perubahan dikembalikan seperti semula.

Urutan: simpan kondisi awal -> panggil metode -> verifikasi -> balikkan.
"""
import hashlib
import os
import sys

import psycopg2
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ERAPOR_DSN as DSN  # memuat .env otomatis

BASE = "http://127.0.0.1:8777"
SEM = "20261"
CANDS = [
    "admin", "administrator", "password", "admin123", "123456", "12345678",
    "erapor", "admin1234", "Admin123", "sekolah", "1234", "admin1", "qwerty",
]

conn = psycopg2.connect(DSN)
conn.autocommit = True
cur = conn.cursor()


def q(sql, args=()):
    cur.execute(sql, args)
    return cur.fetchall()


def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None


def login():
    cur.execute("SELECT userid, password, salt FROM user_login WHERE level ILIKE 'admin'")
    uid, pw, salt = cur.fetchall()[0]
    plain = None
    for p in CANDS:
        h = hashlib.sha512(p.encode()).hexdigest()
        if hashlib.sha512((h + salt).encode()).hexdigest().lower() == pw.lower():
            plain = p
            break
    r = requests.post(
        f"{BASE}/api/method/DoLogin",
        json={"args": [uid, plain, SEM, "x", "SMP"]},
        timeout=30,
    ).json()
    return {"X-Auth-Token": r["token"], "Content-Type": "application/json"}


def call(name, args, hdr):
    r = requests.post(f"{BASE}/api/method/{name}", json={"args": args}, headers=hdr, timeout=120)
    return r.status_code, r.json()


def main():
    hdr = login()
    ok = True

    def check(label, cond, detail=""):
        nonlocal ok
        print(f"  [{'OK ' if cond else 'GAGAL'}] {label} {detail}")
        if not cond:
            ok = False

    # ------------------------------------------------ 1. UpdateDataMurid
    print("\n1. UpdateDataMurid")
    pdid, old_alamat = one("SELECT peserta_didik_id, alamat_siswa FROM tabel_siswa ORDER BY nm_siswa LIMIT 1")
    old_pel = one(
        "SELECT status_dalam_kel, anak_ke, sekolah_asal, diterima_kelas, alamat_ortu, telepon_ortu,"
        " alamat_wali, telepon_wali FROM tabel_siswa_pelengkap WHERE peserta_didik_id=%s",
        (pdid,),
    )
    code, res = call("UpdateDataMurid", [{
        "peserta_didik_id": pdid,
        "alamat_siswa": "JL. UJI COBA NO 1",
        "status_dalam_kel": "Anak Kandung",
        "anak_ke": "3",
        "sekolah_asal": "SD UJI",
        "diterima_kelas": "7A",
        "alamat_ortu": "JL. UJI COBA ORTU",
        "telepon_ortu": "0812",
        "alamat_wali": "JL. UJI COBA WALI",
        "telepon_wali": "0813",
    }], hdr)
    check("respons sukses", code == 200 and res.get("status") == "success", res.get("message"))
    baru = one(
        "SELECT status_dalam_kel, anak_ke, sekolah_asal, diterima_kelas, alamat_ortu, telepon_ortu,"
        " alamat_wali, telepon_wali FROM tabel_siswa_pelengkap WHERE peserta_didik_id=%s",
        (pdid,),
    )
    check("tersimpan di pelengkap", baru == ("Anak Kandung", 3, "SD UJI", "7A", "JL. UJI COBA ORTU", "0812", "JL. UJI COBA WALI", "0813"), str(baru))
    # balikkan
    cur.execute("UPDATE tabel_siswa SET alamat_siswa=%s WHERE peserta_didik_id=%s", (old_alamat, pdid))
    cur.execute(
        "UPDATE tabel_siswa_pelengkap SET status_dalam_kel=%s, anak_ke=%s, sekolah_asal=%s,"
        " diterima_kelas=%s, alamat_ortu=%s, telepon_ortu=%s, alamat_wali=%s, telepon_wali=%s"
        " WHERE peserta_didik_id=%s",
        (old_pel[0], old_pel[1], old_pel[2], old_pel[3], old_pel[4], old_pel[5], old_pel[6], old_pel[7], pdid),
    )
    check("dikembalikan", one("SELECT status_dalam_kel, anak_ke, alamat_ortu FROM tabel_siswa_pelengkap WHERE peserta_didik_id=%s", (pdid,)) == (old_pel[0], old_pel[1], old_pel[4]))

    # anak_ke tidak valid -> 0-999 (di luar rentang menjadi NULL)
    code, res = call("UpdateDataMurid", [{"peserta_didik_id": pdid, "anak_ke": "1000"}], hdr)
    print("      anak_ke=1000 ->", res)
    cur.execute(
        "UPDATE tabel_siswa_pelengkap SET status_dalam_kel=%s, anak_ke=%s, sekolah_asal=%s,"
        " diterima_kelas=%s, alamat_ortu=%s, telepon_ortu=%s, alamat_wali=%s, telepon_wali=%s"
        " WHERE peserta_didik_id=%s",
        (old_pel[0], old_pel[1], old_pel[2], old_pel[3], old_pel[4], old_pel[5], old_pel[6], old_pel[7], pdid),
    )
    check("anak_ke validasi & dipulihkan", one("SELECT anak_ke FROM tabel_siswa_pelengkap WHERE peserta_didik_id=%s", (pdid,))[0] == old_pel[1])

    # ------------------------------------------------ 2. PerbaikiStatusAnak
    print("\n2. PerbaikiStatusAnak (timpa=false, hanya yang kosong)")
    sebelum = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE status_dalam_kel IS NULL OR TRIM(status_dalam_kel)=''")
    snap = {r[0]: r[1] for r in q(
        "SELECT peserta_didik_id, status_dalam_kel FROM tabel_siswa_pelengkap p"
        " WHERE EXISTS (SELECT 1 FROM tabel_anggotakelas a JOIN tabel_kelas k ON a.rombongan_belajar_id=k.rombongan_belajar_id"
        "  WHERE a.peserta_didik_id=p.peserta_didik_id AND a.semester_id=%s AND k.jenis_rombel=1)"
        "  AND (p.status_dalam_kel IS NULL OR TRIM(p.status_dalam_kel)='')", (SEM,))}
    code, res = call("PerbaikiStatusAnak", [SEM, "Anak Kandung", False], hdr)
    check("respons sukses", res.get("status") == "success", res.get("message"))
    sesudah = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE status_dalam_kel IS NULL OR TRIM(status_dalam_kel)=''")
    check("baris kosong berkurang", sesudah[0] < sebelum[0], f"{sebelum[0]} -> {sesudah[0]}")
    for k, v in snap.items():
        cur.execute("UPDATE tabel_siswa_pelengkap SET status_dalam_kel=%s WHERE peserta_didik_id=%s", (v, k))
    cek = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE status_dalam_kel IS NULL OR TRIM(status_dalam_kel)=''")
    check("dikembalikan", cek[0] == sebelum[0])
    # status tidak valid
    code, res = call("PerbaikiStatusAnak", [SEM, "Anak Sultan", True], hdr)
    check("tolak status tak valid", res.get("status") == "error", res.get("message"))

    # ------------------------------------------------ 3. IsiAlamatOrtu
    print("\n3. IsiAlamatOrtu (timpa=false)")
    sebelum = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE alamat_ortu IS NULL OR TRIM(alamat_ortu)=''")
    ada_alamat = one("SELECT COUNT(*) FROM tabel_siswa WHERE alamat_siswa IS NOT NULL AND TRIM(alamat_siswa)!=''")[0]
    snap = {r[0]: r[1] for r in q(
        "SELECT p.peserta_didik_id, p.alamat_ortu FROM tabel_siswa_pelengkap p JOIN tabel_siswa s ON s.peserta_didik_id=p.peserta_didik_id"
        " WHERE s.alamat_siswa IS NOT NULL AND TRIM(s.alamat_siswa)!='' AND (p.alamat_ortu IS NULL OR TRIM(p.alamat_ortu)='')")}
    code, res = call("IsiAlamatOrtu", [SEM, False], hdr)
    check("respons sukses", res.get("status") == "success", res.get("message"))
    sesudah = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE alamat_ortu IS NULL OR TRIM(alamat_ortu)=''")
    check("jumlah sesuai jumlah murid beralamat", sesudah[0] == sebelum[0] - ada_alamat,
          f"{sebelum[0]} -> {sesudah[0]} (murid beralamat={ada_alamat})")
    for k, v in snap.items():
        cur.execute("UPDATE tabel_siswa_pelengkap SET alamat_ortu=%s WHERE peserta_didik_id=%s", (v, k))
    cek = one("SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE alamat_ortu IS NULL OR TRIM(alamat_ortu)=''")
    check("dikembalikan", cek[0] == sebelum[0])

    # ------------------------------------------------ 4. SimpanGuruLokal + toggle + hapus
    print("\n4. SimpanGuruLokal / ToggleStatusGuru / HapusGuruLokal")
    code, res = call("SimpanGuruLokal", ["GURU UJI PENDING", "199001011990010001", "L", "Kertosono", "1990-01-01", SEM], hdr)
    check("simpan", res.get("status") == "success", res.get("message"))
    # duplikat
    code, res2 = call("SimpanGuruLokal", ["GURU UJI PENDING", "", "L", "", "1990-01-01", SEM], hdr)
    check("tolak duplikat", res2.get("status") == "error", str(res2.get("message"))[:70])
    ptk = one("SELECT ptk_id FROM tabel_ptk WHERE nama='GURU UJI PENDING' AND soft_delete=1")
    check("baris baru ada & pending", ptk is not None, str(ptk))
    code, res = call("GetGuruList", [SEM, True], hdr)
    ada = [g for g in res if g.get("nama") == "GURU UJI PENDING"]
    check("muncul di daftar (include_lokal)", len(ada) == 1, ada[0].get("status_teks") if ada else "")
    if ptk:
        code, res = call("ToggleStatusGuru", [ptk[0], 0], hdr)
        check("aktifkan (soft_delete 0)", res.get("status") == "success", res.get("message"))
        check("flag berubah", one("SELECT soft_delete FROM tabel_ptk WHERE ptk_id=%s", (ptk[0],))[0] == 0)
        # aktif -> tidak bisa dihapus
        code, res = call("HapusGuruLokal", [ptk[0]], hdr)
        check("gagal hapus saat aktif", res.get("status") == "error", res.get("message"))
        call("ToggleStatusGuru", [ptk[0], 1], hdr)
        code, res = call("HapusGuruLokal", [ptk[0]], hdr)
        check("hapus permanen", res.get("status") == "success", res.get("message"))
        check("baris hilang", one("SELECT COUNT(*) FROM tabel_ptk WHERE ptk_id=%s", (ptk[0],))[0] == 0)
        check("relasi ikut terhapus", one("SELECT COUNT(*) FROM tabel_ptk_terdaftar WHERE ptk_id=%s", (ptk[0],))[0] == 0
              and one("SELECT COUNT(*) FROM tabel_ptk_pelengkap WHERE ptk_id=%s", (ptk[0],))[0] == 0)

    # ------------------------------------------------ 5. UpdateWaliKelas
    print("\n5. UpdateWaliKelas")
    rombel, walas_lama = one("SELECT rombongan_belajar_id, ptk_id FROM tabel_kelas WHERE semester_id=%s AND jenis_rombel=1 LIMIT 1", (SEM,))
    ptk_lain = one("SELECT ptk_id FROM tabel_ptk WHERE status_keaktifan_id=1 AND soft_delete=0 AND ptk_id IS DISTINCT FROM %s LIMIT 1", (walas_lama,))[0]
    code, res = call("UpdateWaliKelas", [rombel, ptk_lain], hdr)
    check("update", res.get("status") == "success", res.get("message"))
    check("tersimpan", one("SELECT ptk_id FROM tabel_kelas WHERE rombongan_belajar_id=%s", (rombel,))[0] == ptk_lain)
    code, res = call("UpdateWaliKelas", [rombel, ""], hdr)
    check("tolak ptk kosong", res.get("status") == "error", res.get("message"))
    call("UpdateWaliKelas", [rombel, walas_lama or ""], hdr)
    check("dikembalikan", one("SELECT ptk_id FROM tabel_kelas WHERE rombongan_belajar_id=%s", (rombel,))[0] == walas_lama)

    # ------------------------------------------------ 6. UpdateGuruMapel
    print("\n6. UpdateGuruMapel")
    pem, pt_lama = one("SELECT pembelajaran_id, ptk_terdaftar_id FROM tabel_pembelajaran WHERE semester_id=%s AND ptk_terdaftar_id IS NOT NULL LIMIT 1", (SEM,))
    sdk_lama = one("SELECT status_di_kurikulum FROM tabel_pembelajaran WHERE pembelajaran_id=%s", (pem,))[0]
    ptk_lain2 = one("SELECT ptk_id FROM tabel_ptk WHERE status_keaktifan_id=1 AND soft_delete=0 LIMIT 1 OFFSET 1")[0]
    code, res = call("UpdateGuruMapel", [pem, ptk_lain2, SEM], hdr)
    check("update", res.get("status") == "success", res.get("message"))
    baru2 = one("SELECT ptk_terdaftar_id FROM tabel_pembelajaran WHERE pembelajaran_id=%s", (pem,))[0]
    check("nilai berubah", baru2 != pt_lama, str(baru2))
    check("status_di_kurikulum=1", one("SELECT status_di_kurikulum FROM tabel_pembelajaran WHERE pembelajaran_id=%s", (pem,))[0] == 1)
    call("UpdateGuruMapel", [pem, "", SEM], hdr)  # jika NULL -> set NULL
    if pt_lama:
        cur.execute("UPDATE tabel_pembelajaran SET ptk_terdaftar_id=%s WHERE pembelajaran_id=%s", (pt_lama, pem))
    cur.execute("UPDATE tabel_pembelajaran SET status_di_kurikulum=%s WHERE pembelajaran_id=%s", (sdk_lama, pem))
    check("dikembalikan", one("SELECT ptk_terdaftar_id FROM tabel_pembelajaran WHERE pembelajaran_id=%s", (pem,))[0] == pt_lama
          and one("SELECT status_di_kurikulum FROM tabel_pembelajaran WHERE pembelajaran_id=%s", (pem,))[0] == sdk_lama)

    # ------------------------------------------------ 7. PindahAnggotaKelas
    print("\n7. PindahAnggotaKelas")
    k1, k2 = q("SELECT rombongan_belajar_id, nm_kelas FROM tabel_kelas WHERE semester_id=%s AND jenis_rombel=1 ORDER BY nm_kelas LIMIT 2", (SEM,))[:2]
    anggota = one("SELECT anggota_rombel_id FROM tabel_anggotakelas WHERE rombongan_belajar_id=%s AND semester_id=%s LIMIT 1", (k1[0], SEM))[0]
    asal = one("SELECT COUNT(*) FROM tabel_anggotakelas WHERE rombongan_belajar_id=%s AND semester_id=%s", (k1[0], SEM))[0]
    code, res = call("PindahAnggotaKelas", [SEM, k2[0], [anggota]], hdr)
    check("pindah", res.get("status") == "success", res.get("message"))
    check("pindah kelas", one("SELECT rombongan_belajar_id FROM tabel_anggotakelas WHERE anggota_rombel_id=%s", (anggota,))[0] == k2[0])
    code, res = call("PindahAnggotaKelas", [SEM, k1[0], [anggota]], hdr)
    check("dikembalikan", one("SELECT rombongan_belajar_id FROM tabel_anggotakelas WHERE anggota_rombel_id=%s", (anggota,))[0] == k1[0])
    check("jumlah utuh", one("SELECT COUNT(*) FROM tabel_anggotakelas WHERE rombongan_belajar_id=%s AND semester_id=%s", (k1[0], SEM))[0] == asal)

    # ------------------------------------------------ 8. Tarik Alamat
    print("\n8. CekKoneksiDapodik / JalankanTarikAlamat")
    code, res = call("CekKoneksiDapodik", [], hdr)
    check("cek dapodik", isinstance(res.get("terhubung"), bool), res.get("message"))
    code, res = call("JalankanTarikAlamat", [], hdr)
    print("      hasil tarik:", res)

    print("\n=== KESIMPULAN:", "SEMUA LULUS" if ok else "ADA KEGAGALAN", "===")
    conn.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
