#!/usr/bin/env python3
"""Uji rantai Tarik Alamat end-to-end di Postgres SEMU (docker).

Menguji: query Dapodik (join 3 level wilayah) -> UPDATE tabel_siswa ->
event `tarik-alamat-progress` -> SSE -> shim runtime.EventsOnMultiple.
Data produksi TIDAK disentuh (container tes terpisah, port 55599/8799).
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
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

PW = "rahasia123"
SALT = "a" * 128
PW_HASH = hashlib.sha512((hashlib.sha512(PW.encode()).hexdigest() + SALT).encode()).hexdigest()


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

    # --- Dapodik semu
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

    d = psycopg2.connect(DAPODIK_DSN)
    d.autocommit = True
    cur = d.cursor()
    cur.execute("CREATE SCHEMA ref")
    cur.execute(
        "CREATE TABLE ref.mst_wilayah (kode_wilayah varchar, nama varchar, mst_kode_wilayah varchar)"
    )
    # kb (kabupaten) -> k (kecamatan) -> d (desa)
    cur.execute(
        "INSERT INTO ref.mst_wilayah VALUES "
        "('35', 'Kab. Blitar', NULL), "
        "('3507', 'Kec. Ngluyu', '35'), "
        "('3507020', 'Desa/Kel. Ngluyu', '3507'), "
        "('3507021', 'Desa/Kel. Genjong', '3507'), "
        "('3507022', 'Desa/Kel. Suruwalang', '3507')"
    )
    cur.execute(
        "CREATE TABLE peserta_didik ("
        "peserta_didik_id uuid PRIMARY KEY, alamat_jalan varchar, rt numeric, rw numeric, kode_wilayah varchar)"
    )
    ids = []
    for i in range(5):
        pid = f"00000000-0000-0000-0000-00000000000{i + 1}"
        ids.append(pid)
        cur.execute(
            "INSERT INTO peserta_didik VALUES (%s, %s, %s, %s, %s)",
            (pid, f"JL. DAPODIK NO {i + 1}", 3 + i, 1 + i,
             ["3507020", "3507021", "3507022", "3507020", "3507021"][i]),
        )
    # 1 murid tanpa alamat -> tidak ikut tersinkron
    cur.execute(
        "INSERT INTO peserta_didik VALUES ('00000000-0000-0000-0000-000000000009', NULL, 0, 0, '3507020')"
    )
    d.close()

    # --- e-Rapor semu
    e = psycopg2.connect(ERAPOR_DSN)
    e.autocommit = True
    cur = e.cursor()
    cur.execute("CREATE TABLE tabel_siswa (peserta_didik_id uuid PRIMARY KEY, nm_siswa varchar, alamat_siswa text)")
    cur.execute(
        "CREATE TABLE user_login (userid varchar, email varchar, password varchar, nama varchar, "
        "level varchar, is_active int, salt varchar)"
    )
    for i in range(5):
        cur.execute(
            "INSERT INTO tabel_siswa VALUES (%s, %s, NULL)",
            (ids[i], f"Murid Uji {i + 1}"),
        )
    cur.execute(
        "INSERT INTO user_login VALUES (%s, %s, %s, %s, %s, %s, %s)",
        ("administrator", "", PW_HASH, "Administrator", "Admin", 1, SALT),
    )
    e.close()
    return ids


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
    ids = setup_db()
    env = dict(
        os.environ,
        ERAPOR_DSN=ERAPOR_DSN,
        DAPODIK_DSN=DAPODIK_DSN,
        PORT=str(WEBPORT),
        LOG_FILE=os.path.join(ROOT, "logs", "test_tarik.log"),
        TARIK_SLEEP="0.15",
    )
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-u", os.path.join(ROOT, "main.py")],
        env=env, cwd=ROOT,
        stdout=open(os.path.join(ROOT, "logs", "test_server.out"), "w"),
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

        # 1. login (publik)
        res = post("DoLogin", ["administrator", PW, "20261", "x", "SMP"])
        print("DoLogin ->", res["type"], res["message"])
        tok = res["token"]

        # 2. koneksi dapodik (butuh sesi, seperti di aplikasi asli)
        print("CekKoneksiDapodik ->", post("CekKoneksiDapodik", [], tok))

        # 3. buka SSE lewat browser asli (EventSource + shim runtime)
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        br = pw.chromium.launch(
            executable_path="/usr/bin/google-chrome",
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

        # 4. jalankan tarik alamat
        hasil = post("JalankanTarikAlamat", [], tok)
        print("JalankanTarikAlamat ->", hasil)
        time.sleep(2.0)
        events = pg.evaluate("() => window.__ev")
        br.close()
        pw.stop()

        # 5. verifikasi data
        e = psycopg2.connect(ERAPOR_DSN)
        cur = e.cursor()
        cur.execute("SELECT peserta_didik_id, alamat_siswa FROM tabel_siswa ORDER BY peserta_didik_id")
        rows = cur.fetchall()
        e.close()
        print("\nisi tabel_siswa:")
        for r in rows:
            print("  ", r[0][-3:], ":", r[1])

        payload = [ev.get("data", ev) if isinstance(ev, dict) else ev for ev in events]
        print(f"\njumlah event diterima: {len(events)}")
        for ev in payload:
            print("  ", ev.get("persen"), "|", ev.get("pesan"), "| berhasil:", ev.get("berhasil"))

        terisi = all(r[1] for r in rows)
        contoh = rows[0][1] or ""
        ok = (
            hasil.get("status") == "success"
            and hasil.get("berhasil") == 5
            and len(payload) >= 5
            and payload[-1]["persen"] == 100
            and terisi
            and "Desa/Kel. Ngluyu" in contoh
            and "Kec. Ngluyu" in contoh
            and "Kab. Blitar" in contoh
            and "RT/RW" in contoh
        )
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
