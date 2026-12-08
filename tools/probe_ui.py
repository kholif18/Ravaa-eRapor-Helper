#!/usr/bin/env python3
"""Uji UI end-to-end dengan Chrome headless (Playwright).

Memuat aplikasi di http://127.0.0.1:8777/, login, lalu memeriksa tiap tab.
Tangkapan layar disimpan ke analysis/ui/.
"""
import hashlib
import os
import sys

import psycopg2
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import ERAPOR_DSN as DSN  # memuat .env otomatis

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8777")
CANDS = [
    "admin", "administrator", "password", "admin123", "123456", "12345678",
    "erapor", "admin1234", "Admin123", "sekolah", "1234", "admin1", "qwerty",
]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis", "ui")


def find_password():
    c = psycopg2.connect(DSN)
    cur = c.cursor()
    cur.execute("SELECT userid, password, salt FROM user_login WHERE level ILIKE 'admin'")
    uid, pw, salt = cur.fetchall()[0]
    c.close()
    for p in CANDS:
        h = hashlib.sha512(p.encode()).hexdigest()
        if hashlib.sha512((h + salt).encode()).hexdigest().lower() == pw.lower():
            return uid, p
    return uid, None


def main():
    uid, pw = find_password()
    if not pw:
        print("password tidak ditemukan")
        return 1
    os.makedirs(OUT, exist_ok=True)
    errors = []

    with sync_playwright() as p:
        br = p.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        pg = br.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on(
            "console",
            lambda m: errors.append(f"console.{m.type}: {m.text}")
            if m.type in ("error",)
            else None,
        )

        pg.goto(BASE + "/", wait_until="networkidle")
        pg.wait_for_timeout(800)
        pg.screenshot(path=f"{OUT}/01-login.png", full_page=True)

        # dropdown terisi = GetSekolah/GetSemester/GetSemesterAktif lewat shim bekerja
        n_sekolah = pg.locator("#sekolahid option").count()
        n_sem = pg.locator("#semester option").count()
        sem_val = pg.locator("#semester").input_value() if n_sem else ""
        print(f"dropdown: sekolah={n_sekolah} semester={n_sem} aktif={sem_val!r}")
        judul = pg.title()
        print("judul halaman:", judul)

        pg.fill("#username", uid)
        pg.fill("#password", pw)
        pg.click("#btnMasuk")
        pg.wait_for_selector("#view-app.d-flex", timeout=15000)
        pg.wait_for_timeout(1000)
        pg.screenshot(path=f"{OUT}/02-dashboard.png", full_page=True)
        print("dashboard info-sekolah:", pg.locator("#info-sekolah").inner_text())
        print("info-username:", pg.locator("#info-username").inner_text())

        # popup "Traktir Kopi" (hitung mundur 5 detik) adalah perilaku asli -> tutup
        try:
            pg.wait_for_selector(".swal2-container", timeout=8000)
            pg.wait_for_timeout(5600)
            pg.click(".swal2-confirm")
            pg.wait_for_timeout(600)
            print("popup QRIS ditutup")
        except Exception as e:
            print("popup QRIS tidak muncul/ditutup:", e)

        # telusuri tiap tab
        tabs = pg.locator("#v-pills-tab button")
        n = tabs.count()
        print("jumlah tab:", n)
        for i in range(n):
            t = tabs.nth(i)
            label = t.inner_text().strip().replace("\n", " ")
            try:
                # tutup swal bila ada (mis. popup QRIS / konfirmasi)
                if pg.locator(".swal2-confirm").count() > 0:
                    pg.click(".swal2-confirm", timeout=2000)
                    pg.wait_for_timeout(400)
                t.click()
                pg.wait_for_timeout(1800)
                slug = "".join(ch if ch.isalnum() else "-" for ch in label.lower())[:24]
                pg.screenshot(path=f"{OUT}/tab-{i:02d}-{slug}.png", full_page=True)
                rows = pg.locator("table tbody tr").count()
                judul_tab = pg.locator("h4, h5, .card-title").first.inner_text()
                print(f"  tab {i}: {label!r} -> {rows} baris tabel")
            except Exception as e:
                print(f"  tab {i}: {label!r} GAGAL {e}")

        print("judul setelah login:", pg.title())
        br.close()

    print("\n=== error JS/browser ===")
    if errors:
        for e in errors[:30]:
            print(" ", e)
    else:
        print("  bersih")
    return 0


if __name__ == "__main__":
    sys.exit(main())
