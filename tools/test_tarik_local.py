#!/usr/bin/env python3
"""Uji rantai Tarik Data Dapodik end-to-end di Postgres SEMU (docker).

Menguji: query Dapodik (wilayah 4 tingkat, pekerjaan, registrasi, wali) ->
UPDATE tabel_siswa + tabel_siswa_pelengkap -> event `tarik-alamat-progress`
-> SSE -> shim runtime.EventsOnMultiple.

Data produksi TIDAK disentuh (container tes terpisah, port 55599/8799).
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import psycopg2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONT = "erapor-test-db"
PGPORT = 55599
WEBPORT = 8799
PG = ["host=127.0.0.1", f"port={PGPORT}", "user=postgres", "password=test"]
ERAPOR_DSN = " ".join(PG + ["dbname=dbraportest"])
DAPODIK_DSN = " ".join(PG + ["dbname=pendataan", "connect_timeout=5"])
SESSION_FILE = "/tmp/opencode/test_tarik_sessions.json"

PW = "rahasia123"
SALT = "a" * 128
PW_HASH = hashlib.sha512((hashlib.sha512(PW.encode()).hexdigest() + SALT).encode()).hexdigest()

# UUID Dapodik untuk 5 murid + 1 murid yang tidak ada di e-Rapor.
IDS = [f"00000000-0000-0000-0000-00000000000{i}" for i in range(1, 7)]
# Murid ke-5 sengaja memakai UUID berbeda di e-Rapor; harus cocok lewat NISN.
ERAPOR_ID_5 = "00000000-0000-0000-0000-000000000099"


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def wait_port(port, host="127.0.0.1", timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection((host, port), 1.5):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def setup_db():
    sh("docker", "rm", "-f", CONT)
    sh(
        "docker", "run", "-d", "--name", CONT,
        "-e", "POSTGRES_PASSWORD=test",
        "-p", f"{PGPORT}:5432",
        "postgres:14-alpine",
    )
    if not wait_port(PGPORT):
        raise SystemExit("postgres tes tidak siap")

    c = None
    for _ in range(40):
        try:
            c = psycopg2.connect(" ".join(PG + ["dbname=postgres"]))
            break
        except Exception:
            time.sleep(1)
    if c is None:
        raise SystemExit("gagal koneksi ke postgres tes")
    c.autocommit = True
    cur = c.cursor()
    cur.execute("CREATE DATABASE pendataan")
    cur.execute("CREATE DATABASE dbraportest")
    c.close()

    # ------------------------------------------------------------ Dapodik semu
    d = psycopg2.connect(DAPODIK_DSN)
    d.autocommit = True
    cur = d.cursor()
    cur.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')
    cur.execute("CREATE SCHEMA ref")
    cur.execute(
        "CREATE TABLE ref.mst_wilayah (kode_wilayah varchar, nama varchar, mst_kode_wilayah varchar)"
    )
    cur.execute(
        "INSERT INTO ref.mst_wilayah VALUES "
        "('35', 'Prov. Jawa Timur', NULL), "
        "('3507', 'Kab. Blitar', '35'), "
        "('3507020', 'Kec. Ngluyu', '3507'), "
        "('3507020001', 'Desa/Kel. Ngluyu', '3507020'), "
        "('3507020002', 'Desa/Kel. Genjong', '3507020'), "
        "('3507020003', 'Desa/Kel. Suruwalang', '3507020')"
    )
    cur.execute("CREATE TABLE ref.pekerjaan (pekerjaan_id int PRIMARY KEY, nama varchar)")
    cur.execute(
        "INSERT INTO ref.pekerjaan VALUES "
        "(1, 'Petani'), (2, 'Guru'), (3, 'Pedagang'), (4, 'Tidak bekerja')"
    )
    cur.execute(
        "CREATE TABLE peserta_didik ("
        "peserta_didik_id uuid PRIMARY KEY, nisn varchar, "
        "alamat_jalan varchar, rt numeric, rw numeric, nama_dusun varchar, "
        "desa_kelurahan varchar, kode_wilayah varchar, kode_pos varchar, "
        "nomor_telepon_seluler varchar, nomor_telepon_rumah varchar, "
        "nama_ayah varchar, nama_ibu_kandung varchar, nama_wali varchar, "
        "pekerjaan_id_ayah int, pekerjaan_id_ibu int, pekerjaan_id_wali int, "
        "anak_keberapa numeric, soft_delete numeric)"
    )
    cur.execute(
        "CREATE TABLE registrasi_peserta_didik ("
        "registrasi_id uuid, peserta_didik_id uuid, sekolah_asal varchar, "
        "tanggal_masuk_sekolah date, soft_delete numeric, create_date timestamp)"
    )

    data = [
        # id, nisn, jalan, rt, rw, dusun, desa_kel, kode_wilayah, kodepos,
        # seluler, rumah, ayah, ibu, wali, krj_ayah, krj_ibu, krj_wali, anak_ke
        (IDS[0], "0091234501", "JL. DAPODIK NO 1", 1, 2, "Krajan", "Ngluyu", "3507020001", "66152",
         "081234567801", None, "Ayah Satu", "Ibu Satu", None, 1, 2, None, 1),
        (IDS[1], "0091234502", "JL. DAPODIK NO 2", 3, 4, None, "Genjong", "3507020002", "66153",
         None, "0341123456", "Ayah Dua", "Ibu Dua", "Budi Wali", 2, 4, 3, 2),
        (IDS[2], "0091234503", None, None, None, None, None, "3507020003", None,
         "081234567803", None, "Ayah Tiga", "Ibu Tiga", None, 3, 1, None, 3),
        (IDS[3], "0091234504", "JL. DAPODIK NO 4", 5, 6, None, "Ngluyu", "3507020001", None,
         "081234567804", None, "Ayah Empat", "Ibu Empat", None, 4, 1, None, 4),
        (IDS[4], "0091234505", "JL. DAPODIK NO 5", 7, 8, None, "Suruwalang", "3507020003", "66155",
         "081234567805", None, "Ayah Lima", "Ibu Lima", None, 1, 2, None, 5),
        (IDS[5], "0091234599", "JL. TIDAK ADA DI ERAPOR", 9, 9, None, "Ngluyu", "3507020001", None,
         "081234567899", None, "Ayah Enam", "Ibu Enam", None, 1, 1, None, 6),
    ]
    for r in data:
        cur.execute(
            "INSERT INTO peserta_didik VALUES "
            "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0)",
            r,
        )
        if r[0] != IDS[5]:
            cur.execute(
                "INSERT INTO registrasi_peserta_didik VALUES "
                "(uuid_generate_v4(), %s, %s, DATE '2024-07-15', 0, NOW())",
                (r[0], "SDN SUMBER REJO " + r[0][-1]),
            )
    d.close()

    # ------------------------------------------------------------ e-Rapor semu
    e = psycopg2.connect(ERAPOR_DSN)
    e.autocommit = True
    cur = e.cursor()
    cur.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')
    cur.execute(
        "CREATE TABLE tabel_siswa ("
        "peserta_didik_id uuid PRIMARY KEY, nis varchar NOT NULL, nisn varchar, "
        "nm_siswa varchar NOT NULL, alamat_siswa text, telepon_siswa varchar(20), "
        "diterima_tanggal date, nm_ayah varchar(100), nm_ibu varchar(100), "
        "pekerjaan_ayah varchar(30), pekerjaan_ibu varchar(30), "
        "nm_wali varchar(100), pekerjaan_wali varchar(30))"
    )
    cur.execute(
        "CREATE TABLE tabel_siswa_pelengkap ("
        "pelengkap_siswa_id uuid PRIMARY KEY DEFAULT uuid_generate_v4(), "
        "peserta_didik_id uuid NOT NULL, status_dalam_kel varchar(30), "
        "anak_ke numeric(3,0), sekolah_asal varchar(100), diterima_kelas varchar(20), "
        "alamat_ortu text, telepon_ortu varchar(20), alamat_wali text, "
        "telepon_wali varchar(20))"
    )
    cur.execute(
        "CREATE TABLE user_login (userid varchar, email varchar, password varchar, nama varchar, "
        "level varchar, is_active int, salt varchar)"
    )
    cur.execute("CREATE TABLE semester (semester_id varchar, nama_semester varchar)")
    cur.execute("INSERT INTO semester VALUES ('20261', 'Semester 1 Tahun 2026')")

    # s1: sebagian sudah manual -> tidak boleh tertimpa
    # s2: belum punya baris pelengkap -> harus di-INSERT
    # s3: tidak punya alamat di Dapodik -> alamat e-Rapor lama dipertahankan
    # s4: data normal
    # s5: UUID e-Rapor berbeda, harus cocok lewat NISN
    er_ids = [IDS[0], IDS[1], IDS[2], IDS[3], ERAPOR_ID_5]
    nisns = ["0091234501", "0091234502", "0091234503", "0091234504", "0091234505"]
    for i, pid in enumerate(er_ids):
        alamat = "ALAMAT LAMA" if i == 2 else None
        telepon = "081200000001" if i == 0 else None
        cur.execute(
            "INSERT INTO tabel_siswa (peserta_didik_id, nis, nisn, nm_siswa, alamat_siswa, telepon_siswa) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (pid, f"202500{i + 1}", nisns[i], f"Murid Uji {i + 1}", alamat, telepon),
        )
    cur.execute(
        "INSERT INTO tabel_siswa_pelengkap "
        "(peserta_didik_id, status_dalam_kel, diterima_kelas, alamat_ortu) "
        "VALUES (%s, 'Anak Kandung', 'VIII', 'ALAMAT ORTU MANUAL')",
        (IDS[0],),
    )
    cur.execute(
        "INSERT INTO user_login VALUES (%s, %s, %s, %s, %s, %s, %s)",
        ("administrator", "", PW_HASH, "Administrator", "Admin", 1, SALT),
    )
    e.close()
    return er_ids


def sse_collect(url, sink, stop):
    req = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
    with urllib.request.urlopen(req, timeout=120) as r:
        buf = ""
        while not stop.is_set():
            chunk = r.read(256)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            while "\n\n" in buf:
                line, buf = buf.split("\n\n", 1)
                for ln in line.split("\n"):
                    if ln.startswith("data:"):
                        try:
                            sink.append(json.loads(ln[5:].strip()))
                        except Exception:
                            sink.append(ln[5:].strip())


def main():
    er_ids = setup_db()
    for path in (SESSION_FILE,):
        try:
            os.remove(path)
        except OSError:
            pass
    env = dict(
        os.environ,
        ERAPOR_DSN=ERAPOR_DSN,
        DAPODIK_DSN=DAPODIK_DSN,
        PORT=str(WEBPORT),
        LOG_FILE="/tmp/opencode/test_tarik.log",
        SESSION_FILE=SESSION_FILE,
        TARIK_SLEEP="0.02",
    )
    os.makedirs("/tmp/opencode", exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-u", os.path.join(ROOT, "main.py")],
        env=env, cwd=ROOT,
        stdout=open("/tmp/opencode/test_server.out", "w"),
        stderr=subprocess.STDOUT,
    )
    try:
        if not wait_port(WEBPORT, timeout=25):
            raise SystemExit("server tes tidak siap")
        base = f"http://127.0.0.1:{WEBPORT}"

        def post(method, args, token=None):
            req = urllib.request.Request(
                f"{base}/api/method/{method}",
                data=json.dumps({"args": args}).encode(),
                headers={"Content-Type": "application/json"},
            )
            if token:
                req.add_header("X-Auth-Token", token)
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())

        res = post("DoLogin", ["administrator", PW, "20261", "x", "SMP"])
        print("DoLogin ->", res["type"], res["message"])
        tok = res["token"]

        print("CekKoneksiDapodik ->", post("CekKoneksiDapodik", [], tok))

        # SSE lewat browser asli (EventSource + shim runtime).
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        br = pw.chromium.launch(
            executable_path="/usr/bin/google-chrome-stable",
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        pg = br.new_page()
        pg.goto(base + "/", wait_until="domcontentloaded")
        pg.wait_for_function("!!(window.runtime && window.runtime.EventsOnMultiple)")
        pg.evaluate(
            "() => { window.__ev = []; window.__err = null;"
            " window.runtime.EventsOnMultiple('tarik-alamat-progress',"
            "   d => window.__ev.push(d)); }"
        )
        pg.on("pageerror", lambda e: globals().setdefault("__js", []).append(str(e)))
        time.sleep(1.0)

        hasil = post("JalankanTarikAlamat", [], tok)
        print("JalankanTarikAlamat ->", hasil)
        time.sleep(2.0)
        events = pg.evaluate("() => window.__ev")
        br.close()
        pw.stop()

        # ------------------------------------------------------------ verifikasi
        e = psycopg2.connect(ERAPOR_DSN)
        cur = e.cursor()
        cur.execute(
            "SELECT peserta_didik_id, alamat_siswa, telepon_siswa, nm_ayah, nm_ibu, "
            "diterima_tanggal, pekerjaan_ayah FROM tabel_siswa ORDER BY nis"
        )
        siswa = cur.fetchall()
        cur.execute(
            "SELECT peserta_didik_id, status_dalam_kel, anak_ke, sekolah_asal, "
            "diterima_kelas, alamat_ortu, telepon_ortu, alamat_wali, telepon_wali "
            "FROM tabel_siswa_pelengkap ORDER BY peserta_didik_id"
        )
        pel = {r[0]: r for r in cur.fetchall()}
        e.close()

        print("\nisi tabel_siswa:")
        for r in siswa:
            print("  ", r[0][-4:], "|", r[1], "|", r[2], "|", r[3], "|", r[4], "|", r[5])
        print("\nisi tabel_siswa_pelengkap:")
        for pid, r in pel.items():
            print("  ", pid[-4:], "|", r[1], "|", r[2], "|", r[3], "|", r[4], "|", r[5], "|", r[6])

        payload = [ev.get("data", ev) if isinstance(ev, dict) else ev for ev in events]
        print(f"\njumlah event diterima: {len(events)}")
        for ev in payload:
            print("  ", ev.get("persen"), "|", ev.get("pesan"), "| berhasil:", ev.get("berhasil"))

        s1 = next(r for r in siswa if r[0] == er_ids[0])
        s2 = next(r for r in siswa if r[0] == er_ids[1])
        s3 = next(r for r in siswa if r[0] == er_ids[2])
        s5 = next(r for r in siswa if r[0] == er_ids[4])
        p1 = pel.get(er_ids[0])
        p2 = pel.get(er_ids[1])

        def alamat_ok(a):
            return all(x in (a or "") for x in (
                "RT/RW", "Desa/Kel. Ngluyu", "Kec. Ngluyu", "Kab. Blitar",
                "Prov. Jawa Timur", "Kode Pos 66152",
            ))

        checks = {
            "hasil success": hasil.get("status") == "success",
            "total 6": hasil.get("total") == 6,
            "berhasil 5": hasil.get("berhasil") == 5,
            "dilewati 1": hasil.get("dilewati") == 1,
            "SSE >= 6": len(payload) >= 6,
            "SSE 100%": bool(payload) and payload[-1].get("persen") == 100,
            "alamat s1 lengkap": alamat_ok(s1[1]),
            "telepon siswa manual s1 tidak tertimpa": s1[2] == "081200000001",
            "ayah s1 terisi": s1[3] == "Ayah Satu",
            "ibu s1 terisi": s1[4] == "Ibu Satu",
            "tanggal masuk s1": s1[5] is not None,
            "status anak s1 dipertahankan": p1[1] == "Anak Kandung",
            "diterima kelas s1 dipertahankan": p1[4] == "VIII",
            "alamat ortu manual s1 dipertahankan": p1[5] == "ALAMAT ORTU MANUAL",
            "anak ke s1": int(p1[2]) == 1,
            "sekolah asal s1": p1[3].startswith("SDN SUMBER REJO"),
            "pelengkap s2 dibuat": p2 is not None,
            "telepon ortu s2 dari rumah": p2[6] == "0341123456",
            "diterima kelas s2 VII": p2[4] == "VII",
            "alamat ortu s2 = alamat siswa": p2[5] == s2[1],
            "alamat wali s2 terisi": p2[7] == s2[1],
            "telepon wali s2 terisi": p2[8] == "0341123456",
            "alamat lama s3 dipertahankan": s3[1] == "ALAMAT LAMA",
            "telepon s3 terisi": s3[2] == "081234567803",
            "fallback NISN s5": s5[1] and "JL. DAPODIK NO 5" in s5[1],
        }
        print("\n=== pemeriksaan ===")
        for name, ok in checks.items():
            print(("  OK   " if ok else "  GAGAL") + " " + name)
        ok = all(checks.values())
        print("\nKESIMPULAN:", "LULUS" if ok else "GAGAL")
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        sh("docker", "rm", "-f", CONT)


if __name__ == "__main__":
    sys.exit(main())
