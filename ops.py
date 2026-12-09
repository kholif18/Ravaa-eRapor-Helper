"""Implementasi seluruh metode window.go.main.App.* (meniru aplikasi asli).

Setiap fungsi memakai SQL yang sama persis dengan yang tertanam di binary
lihat: analysis/strings_sql.txt, dan pesan status/error identik dengan aslinya.
"""
import hashlib
import json
import os
import secrets
import threading
import time
import uuid as uuid_mod
from datetime import datetime

from config import (
    DAPODIK_DSN,
    DOWNLOAD_URL,
    ERAPOR_DSN,
    SESSION_ABSOLUTE_HOURS,
    SESSION_FILE,
    SESSION_IDLE_MINUTES,
    TARIK_SLEEP,
    VERSION,
)
from db import app_log, bus, row, rows, srows, scalar, vals, execute, tx

# ---------------------------------------------------------------------------
# Sesi login (token sederhana pengganti binding Wails yang selalu trusted)
#
# Sesi disimpan di file JSON agar tidak hilang saat container restart, dan
# memiliki dua batas: idle (default 30 menit) serta umur absolut (12 jam).
# ---------------------------------------------------------------------------
SESSIONS = {}
SESSION_LOCK = threading.Lock()
SESSION_IDLE_TTL = max(1, SESSION_IDLE_MINUTES) * 60
SESSION_TTL = max(1, SESSION_ABSOLUTE_HOURS) * 3600

STATUS_ANAK_VALID = ("Anak Kandung", "Anak Angkat", "Anak Tiri")


def _persist_sessions_locked():
    """Tulis SESSIONS ke disk secara atomik. Dipanggil sambil memegang lock."""
    try:
        folder = os.path.dirname(os.path.abspath(SESSION_FILE))
        os.makedirs(folder, exist_ok=True)
        tmp = SESSION_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(SESSIONS, fh, ensure_ascii=False, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, SESSION_FILE)
    except OSError as e:
        app_log("WARN", f"Gagal menyimpan sesi ke {SESSION_FILE}: {e}")


def _load_sessions():
    """Muat sesi dari disk; buang yang sudah kedaluwarsa."""
    try:
        with open(SESSION_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    now = time.time()
    for token, s in data.items():
        if not isinstance(s, dict):
            continue
        exp = float(s.get("exp") or 0)
        last_seen = float(s.get("last_seen") or s.get("created") or 0)
        if exp < now or now - last_seen > SESSION_IDLE_TTL:
            continue
        SESSIONS[token] = s


def _put_session(token, user, level, **extra):
    now = time.time()
    entry = {
        "user": user,
        "level": level,
        "created": now,
        "last_seen": now,
        "exp": now + SESSION_TTL,
        "_saved": now,
    }
    entry.update({k: v for k, v in extra.items() if v is not None})
    with SESSION_LOCK:
        SESSIONS[token] = entry
        _persist_sessions_locked()


def check_session(token):
    if not token:
        return None
    now = time.time()
    with SESSION_LOCK:
        s = SESSIONS.get(token)
        if not s:
            return None
        idle = now - float(s.get("last_seen") or s.get("created") or 0)
        if float(s.get("exp") or 0) < now or idle > SESSION_IDLE_TTL:
            SESSIONS.pop(token, None)
            _persist_sessions_locked()
            return None
        s["last_seen"] = now
        # Jangan tulis file pada setiap request; cukup sekali per 15 detik.
        if now - float(s.get("_saved") or 0) >= 15:
            s["_saved"] = now
            _persist_sessions_locked()
        return dict(s)


def session_info(token):
    """Snapshot sesi tanpa field internal."""
    s = check_session(token)
    if not s:
        return None
    return {k: v for k, v in s.items() if not k.startswith("_")}


def remove_session(token):
    if not token:
        return False
    with SESSION_LOCK:
        found = SESSIONS.pop(token, None) is not None
        if found:
            _persist_sessions_locked()
    return found


_load_sessions()


# ---------------------------------------------------------------------------
# Utilitas
# ---------------------------------------------------------------------------
def _num(v, default=0):
    try:
        if v is None or v == "":
            return default
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _strip(v):
    return ("" if v is None else str(v)).strip()


def _int_or_none(v, lo=0, hi=999):
    s = _strip(v)
    if s == "":
        return None
    try:
        n = int(float(s))
    except ValueError:
        return None
    return n if lo <= n <= hi else None


def _tahun(semester_id):
    """Tahun ajaran dari semester_id — binary memangkas ke 4 karakter pertama
    (mis. '20261' -> '2026'), lihat: cmp rcx,0x4 / mov ecx,0x4 di 4 titik
    pemakaian tahun_ajaran_id (GetGuruList, TotalGuru, SimpanGuruLokal,
    UpdateGuruMapel)."""
    return _strip(semester_id)[:4]


def format_nama(depan, nama, belakang):
    """Meniru main.formatNamaGelar: 'GelarDepan Nama, GelarBelakang'."""
    d, n, b = _strip(depan), _strip(nama), _strip(belakang)
    s = " ".join(x for x in (d, n) if x)
    if b:
        s = f"{s}, {b}" if s else b
    return s


def _ok(message, **extra):
    out = {"status": "success", "message": message}
    out.update(extra)
    return out


def _err(message, **extra):
    out = {"status": "error", "message": message}
    out.update(extra)
    return out


# ---------------------------------------------------------------------------
# Info aplikasi & dropdown login
# ---------------------------------------------------------------------------
def get_app_info():
    # Lisensi dihapus sesuai permintaan: aplikasi selalu aktif.
    # Frontend menambahkan awalan "v" sendiri (fungsi st() di bundle),
    # jadi kirim versi polos agar tampilannya "v2.20" — bukan "vv2.20".
    return {"version": VERSION.removeprefix("v"), "expiry": "Tanpa Batas", "expired": False}


def get_sekolah():
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, "SELECT sekolah_id, nama FROM tabel_sekolah ORDER BY npsn ASC")
    return [{"id": srows([r])[0]["sekolah_id"], "nama": r["nama"]} for r in rs]


def get_semester():
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, "SELECT semester_id, nama_semester FROM semester ORDER BY semester_id DESC")
    return [{"id": r["semester_id"], "nama": r["nama_semester"]} for r in rs]


def get_semester_aktif():
    with tx(ERAPOR_DSN, autocommit=True) as c:
        v = scalar(
            c,
            "SELECT semester_id FROM semester WHERE periode_aktif = '1' "
            "ORDER BY semester_id DESC LIMIT 1",
        )
    return v or ""


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
def _verify_password(plain, stored, salt):
    """Cocokkan password plain dari frontend dengan hash di user_login.

    Algoritma asli (terverifikasi dari data): sha512(hex(sha512(pw)) + salt).
    Varian lain dicoba sebagai cadangan untuk kompatibilitas.
    """
    stored = _strip(stored).lower()
    if not stored:
        return False
    salt = _strip(salt)
    plain = plain or ""

    # urutan 1: algoritma asli
    if salt:
        h = hashlib.sha512(plain.encode("utf-8")).hexdigest()
        if hashlib.sha512((h + salt).encode("utf-8")).hexdigest().lower() == stored:
            return True
        if hashlib.sha512((salt + h).encode("utf-8")).hexdigest().lower() == stored:
            return True

    # urutan 2: varian umum (cadangan)
    cands = [plain]
    for algo in ("sha512", "sha256", "sha1", "md5"):
        h = hashlib.new(algo, plain.encode("utf-8")).hexdigest()
        cands.append(h)
        if salt:
            cands.append(hashlib.new(algo, (salt + plain).encode("utf-8")).hexdigest())
            cands.append(hashlib.new(algo, (plain + salt).encode("utf-8")).hexdigest())
            cands.append(hashlib.new(algo, (h + salt).encode("utf-8")).hexdigest())
            cands.append(hashlib.new(algo, (salt + h).encode("utf-8")).hexdigest())
    return stored in {c.lower() for c in cands}


def do_login(user, password, semester_id, sekolah_id, sekolah_nama):
    user = _strip(user)
    if not user:
        return {"type": "error", "message": "Nama Pengguna atau Kata Sandi tidak sesuai!"}
    try:
        with tx(ERAPOR_DSN, autocommit=True) as c:
            # gate instan: level harus Admin
            g = row(
                c,
                "SELECT level FROM user_login WHERE LOWER(TRIM(userid)) = LOWER(TRIM(%s)) "
                "OR LOWER(TRIM(email)) = LOWER(TRIM(%s)) LIMIT 1",
                (user, user),
            )
            if g is None:
                app_log("ERROR", f"User tidak ditemukan di user_login: {user}")
                return {"type": "error", "message": "Nama Pengguna atau Kata Sandi tidak sesuai!"}
            level = _strip(g["level"])
            if level.lower() != "admin":
                app_log("WARN", f"Login ditolak (gate instan DB): user '{user}' level '{level}' bukan Admin")
                return {
                    "type": "error",
                    "message": "Aplikasi ini hanya dapat diakses oleh akun Administrator.",
                    "level": level,
                }

            r = row(
                c,
                "SELECT password, nama, level, is_active, COALESCE(salt, '') AS salt "
                "FROM user_login WHERE LOWER(TRIM(userid)) = LOWER(TRIM(%s)) "
                "OR LOWER(TRIM(email)) = LOWER(TRIM(%s)) LIMIT 1",
                (user, user),
            )
            if r is None:
                app_log("ERROR", f"User tidak ditemukan di user_login: {user}")
                return {"type": "error", "message": "Nama Pengguna atau Kata Sandi tidak sesuai!"}
            app_log(
                "INFO",
                "DB user_login ditemukan: nama='%s', level='%s', active=%s"
                % (r["nama"], r["level"], r["is_active"]),
            )
            if _num(r["is_active"], 1) != 1:
                app_log("WARN", f"Login ditolak: user '{user}' tidak aktif (is_active={r['is_active']})")
                return {"type": "error", "message": "Akun Tidak Aktif",
                        "detail": "Akun Anda tidak aktif. Silakan hubungi administrator sekolah."}
            if not _verify_password(password, r["password"], r["salt"]):
                app_log("WARN", f"Password tidak cocok untuk user: {user} (active: {r['is_active']})")
                return {"type": "error", "message": "Nama Pengguna atau Kata Sandi tidak sesuai!"}

            semester_nama = ""
            if _strip(semester_id):
                semester_nama = _strip(
                    scalar(
                        c,
                        "SELECT nama_semester FROM semester WHERE semester_id = %s LIMIT 1",
                        (_strip(semester_id),),
                    )
                    or ""
                )
    except Exception as e:  # database belum siap / error koneksi
        app_log("ERROR", f"DoLogin gagal: {e}")
        return {"type": "error", "message": "Koneksi database belum siap. Silakan coba lagi."}

    nama = _strip(r["nama"]) or user
    lvl = _strip(r["level"]) or "Admin"
    token = secrets.token_urlsafe(32)
    _put_session(
        token,
        nama,
        lvl,
        semester_id=_strip(semester_id),
        semester_nama=semester_nama,
        sekolah_id=_strip(sekolah_id),
        sekolah_nama=_strip(sekolah_nama),
    )
    app_log("INFO", f"Login berhasil untuk: {user} ({lvl})")
    return {
        "type": "success",
        "message": "Selamat datang, " + nama,
        "user": nama,
        "level": lvl,
        "token": token,
        "semester_id": _strip(semester_id),
        "semester_nama": semester_nama,
        "sekolah_id": _strip(sekolah_id),
        "sekolah_nama": _strip(sekolah_nama),
    }


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
SQL_SEKOLAH_DASH = (
    "\n\t\tSELECT COALESCE(nama, ''), COALESCE(npsn, ''), COALESCE(alamat, ''), "
    "COALESCE(nm_kepsek, ''), COALESCE(nip_kepsek, '') \n\t\tFROM tabel_sekolah \n\t\tLIMIT 1\n\t"
)

SQL_TOTAL_GURU = """
		SELECT COUNT(DISTINCT(ptk.ptk_id)) 
		FROM tabel_ptk ptk
		LEFT JOIN tabel_ptk_terdaftar reg ON ptk.ptk_id = reg.ptk_id
		WHERE (
			(ptk.status_keaktifan_id = '1' AND ptk.soft_delete = 0 AND reg.soft_delete = 0 AND reg.tahun_ajaran_id = %s AND reg.jenis_keluar_id IS NULL AND ptk.jenis_ptk_id IN ('91', '92')
			AND ((ptk.nip IS NOT NULL AND ptk.nip != '' AND ptk.nip != '-') OR (ptk.nuptk IS NOT NULL AND ptk.nuptk != '' AND ptk.nuptk != '-')))
			OR (ptk.status_keaktifan_id = '3' AND ptk.soft_delete = 0)
		)
	"""


def get_dashboard_stats(semester_id):
    tahun = _tahun(semester_id)
    with tx(ERAPOR_DSN, autocommit=True) as c:
        s = vals(c, SQL_SEKOLAH_DASH) or ("", "", "", "", "")
        total_guru = scalar(c, SQL_TOTAL_GURU, (tahun,))
        total_siswa = scalar(
            c, "SELECT COUNT(DISTINCT peserta_didik_id) FROM tabel_anggotakelas WHERE semester_id = %s",
            (semester_id,),
        )
        total_rombel = scalar(
            c, "SELECT COUNT(*) FROM tabel_kelas WHERE semester_id = %s AND jenis_rombel = '1'",
            (semester_id,),
        )
        total_pem = scalar(
            c, "SELECT COUNT(*) FROM tabel_pembelajaran WHERE semester_id = %s", (semester_id,)
        )
    return {
        "nama_sekolah": s[0] or "",
        "npsn": s[1] or "",
        "alamat": s[2] or "",
        "nama_ks": s[3] or "",
        "nip_ks": s[4] or "",
        "total_siswa": _num(total_siswa),
        "total_guru": _num(total_guru),
        "total_rombel": _num(total_rombel),
        "total_pem": _num(total_pem),
    }


# ---------------------------------------------------------------------------
# Murid
# ---------------------------------------------------------------------------
SQL_MURID = """
		SELECT DISTINCT ON (s.peserta_didik_id)
		       s.peserta_didik_id::text AS peserta_didik_id,
		       COALESCE(s.nm_siswa, '-') AS nm_siswa,
		       COALESCE(s.nis, '-') AS nis,
		       COALESCE(s.nisn, '-') AS nisn,
		       COALESCE(s.jenis_kelamin, '') AS jenis_kelamin,
		       COALESCE(k.rombongan_belajar_id::text, '') AS rombongan_belajar_id,
		       COALESCE(k.nm_kelas, '-') AS nm_kelas,
		       COALESCE(k.tingkat_pendidikan_id, 0) AS tingkat,
		       COALESCE(s.alamat_siswa, '') AS alamat_siswa,
		       COALESCE(p.status_dalam_kel, '') AS status_dalam_kel,
		       COALESCE(p.anak_ke::text, '') AS anak_ke,
		       COALESCE(p.sekolah_asal, '') AS sekolah_asal,
		       COALESCE(p.diterima_kelas, '') AS diterima_kelas,
		       COALESCE(p.alamat_ortu, '') AS alamat_ortu,
		       COALESCE(p.telepon_ortu, '') AS telepon_ortu,
		       COALESCE(p.alamat_wali, '') AS alamat_wali,
		       COALESCE(p.telepon_wali, '') AS telepon_wali
		FROM tabel_anggotakelas a
		JOIN tabel_siswa s ON a.peserta_didik_id = s.peserta_didik_id
		JOIN tabel_kelas k ON a.rombongan_belajar_id = k.rombongan_belajar_id
		LEFT JOIN tabel_siswa_pelengkap p ON s.peserta_didik_id = p.peserta_didik_id
		WHERE a.semester_id = %s AND k.jenis_rombel = 1
		ORDER BY s.peserta_didik_id, k.tingkat_pendidikan_id ASC, k.nm_kelas ASC, s.nm_siswa ASC
	"""


def get_murid_list(semester_id):
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, SQL_MURID, (semester_id,))
    return srows(rs)


SQL_PELLENGKAP_UPDATE = """
			UPDATE tabel_siswa_pelengkap
			SET status_dalam_kel = NULLIF(TRIM(%s), ''),
			    anak_ke = %s,
			    sekolah_asal = NULLIF(TRIM(%s), ''),
			    diterima_kelas = NULLIF(TRIM(%s), ''),
			    alamat_ortu = NULLIF(TRIM(%s), ''),
			    telepon_ortu = NULLIF(TRIM(%s), ''),
			    alamat_wali = NULLIF(TRIM(%s), ''),
			    telepon_wali = NULLIF(TRIM(%s), '')
			WHERE peserta_didik_id = %s::uuid
		"""

SQL_PELLENGKAP_INSERT = """
			INSERT INTO tabel_siswa_pelengkap (
				pelengkap_siswa_id, peserta_didik_id, status_dalam_kel, anak_ke,
				sekolah_asal, diterima_kelas, alamat_ortu, telepon_ortu, alamat_wali, telepon_wali
			) VALUES (
				uuid_generate_v4(), %s::uuid, NULLIF(TRIM(%s), ''), %s,
				NULLIF(TRIM(%s), ''), NULLIF(TRIM(%s), ''), NULLIF(TRIM(%s), ''), NULLIF(TRIM(%s), ''),
				NULLIF(TRIM(%s), ''), NULLIF(TRIM(%s), '')
			)
		"""


def update_data_murid(obj):
    if not isinstance(obj, dict) or not _strip(obj.get("peserta_didik_id")):
        return _err("Data murid tidak ditemukan.")
    pdid = _strip(obj["peserta_didik_id"])
    anak_ke = _int_or_none(obj.get("anak_ke"))
    args = (
        _strip(obj.get("status_dalam_kel")),
        anak_ke,
        _strip(obj.get("sekolah_asal")),
        _strip(obj.get("diterima_kelas")),
        _strip(obj.get("alamat_ortu")),
        _strip(obj.get("telepon_ortu")),
        _strip(obj.get("alamat_wali")),
        _strip(obj.get("telepon_wali")),
        pdid,
    )
    try:
        with tx(ERAPOR_DSN) as c:
            execute(
                c,
                "UPDATE tabel_siswa SET alamat_siswa = NULLIF(TRIM(%s), '') "
                "WHERE peserta_didik_id = %s::uuid",
                (_strip(obj.get("alamat_siswa")), pdid),
            )
            cnt = scalar(
                c,
                "SELECT COUNT(*) FROM tabel_siswa_pelengkap WHERE peserta_didik_id = %s::uuid",
                (pdid,),
            )
            if _num(cnt):
                execute(c, SQL_PELLENGKAP_UPDATE, args)
            else:
                execute(c, SQL_PELLENGKAP_INSERT, (args[8],) + args[:8])
    except Exception as e:
        app_log("ERROR", f"Gagal menyimpan perubahan: {e}")
        return _err(f"Gagal menyimpan perubahan: {e}")
    app_log("INFO", f"Data murid {pdid} berhasil diperbarui")
    return _ok("Data murid berhasil diperbarui.")


SQL_PASTIKAN_PELLENGKAP = """
		INSERT INTO tabel_siswa_pelengkap (pelengkap_siswa_id, peserta_didik_id)
		SELECT uuid_generate_v4(), active.peserta_didik_id
		FROM (
			SELECT DISTINCT a.peserta_didik_id
			FROM tabel_anggotakelas a
			JOIN tabel_kelas k ON a.rombongan_belajar_id = k.rombongan_belajar_id
			WHERE a.semester_id = %s AND k.jenis_rombel = 1
		) active
		WHERE NOT EXISTS (
			SELECT 1 FROM tabel_siswa_pelengkap p WHERE p.peserta_didik_id = active.peserta_didik_id
		)
	"""

SQL_STATUS_ANAK = """
		UPDATE tabel_siswa_pelengkap p
		SET status_dalam_kel = %s
		FROM (
			SELECT DISTINCT a.peserta_didik_id
			FROM tabel_anggotakelas a
			JOIN tabel_kelas k ON a.rombongan_belajar_id = k.rombongan_belajar_id
			WHERE a.semester_id = %s AND k.jenis_rombel = 1
		) active
		WHERE p.peserta_didik_id = active.peserta_didik_id
	"""


def perbaiki_status_anak(semester_id, status_baru, timpa_semua):
    status_baru = _strip(status_baru) or "Anak Kandung"
    if status_baru not in STATUS_ANAK_VALID:
        return _err("Pilihan status anak tidak valid.")
    sql = SQL_STATUS_ANAK
    if not timpa_semua:
        sql += " AND (p.status_dalam_kel IS NULL OR TRIM(p.status_dalam_kel) = '')"
    try:
        with tx(ERAPOR_DSN) as c:
            execute(c, SQL_PASTIKAN_PELLENGKAP, (semester_id,))
            n = execute(c, sql, (status_baru, semester_id))
    except Exception as e:
        app_log("ERROR", f"Gagal memperbarui status anak: {e}")
        return _err(f"Gagal memperbarui status anak: {e}")
    msg = f"Berhasil memperbarui status anak ({status_baru}) untuk {n} murid aktif."
    app_log("INFO", f"StatusAnak semester={semester_id} status='{status_baru}' timpa={timpa_semua} -> {n} murid diperbarui")
    return _ok(msg)


SQL_ISI_ALAMAT_ORTU = """
		UPDATE tabel_siswa_pelengkap p
		SET alamat_ortu = TRIM(s.alamat_siswa)
		FROM (
			SELECT DISTINCT a.peserta_didik_id
			FROM tabel_anggotakelas a
			JOIN tabel_kelas k ON a.rombongan_belajar_id = k.rombongan_belajar_id
			WHERE a.semester_id = %s AND k.jenis_rombel = 1
		) active
		JOIN tabel_siswa s ON s.peserta_didik_id = active.peserta_didik_id
		WHERE p.peserta_didik_id = active.peserta_didik_id
		  AND s.alamat_siswa IS NOT NULL
		  AND TRIM(s.alamat_siswa) != ''
"""


def isi_alamat_ortu(semester_id, timpa_semua):
    sql = SQL_ISI_ALAMAT_ORTU
    if not timpa_semua:
        sql += " AND (p.alamat_ortu IS NULL OR TRIM(p.alamat_ortu) = '')"
    try:
        with tx(ERAPOR_DSN) as c:
            execute(c, SQL_PASTIKAN_PELLENGKAP, (semester_id,))
            n = execute(c, sql, (semester_id,))
    except Exception as e:
        app_log("ERROR", f"Gagal menyalin alamat ke alamat ortu: {e}")
        return _err(f"Gagal menyalin alamat ke alamat ortu: {e}")
    msg = f"Berhasil menyalin alamat murid ke alamat ortu untuk {n} murid aktif."
    app_log("INFO", f"IsiAlamatOrtu semester={semester_id} timpa={timpa_semua} -> {n} murid diperbarui")
    return _ok(msg)


# ---------------------------------------------------------------------------
# Guru
# ---------------------------------------------------------------------------
SQL_GURU_BASE = """
		SELECT ptk.ptk_id, ptk.nama, COALESCE(ptk.nip, '-') AS nip, COALESCE(ptk.nuptk, '-') AS nuptk,
		       COALESCE(ptk.jenis_kelamin, '') AS jenis_kelamin,
		       ptk.jenis_ptk_id, ptk.status_keaktifan_id, ptk.soft_delete,
		       COALESCE(pel.gelar_depan, '') AS gelar_depan,
		       COALESCE(pel.gelar_belakang, '') AS gelar_belakang
		FROM tabel_ptk ptk
		LEFT JOIN tabel_ptk_pelengkap pel ON ptk.ptk_id = pel.ptk_id
		LEFT JOIN tabel_ptk_terdaftar reg ON ptk.ptk_id = reg.ptk_id
		WHERE (
			(ptk.status_keaktifan_id = 1 AND ptk.jenis_ptk_id IN (91, 92) AND ptk.soft_delete = 0 AND (reg.tahun_ajaran_id = %s OR reg.tahun_ajaran_id IS NULL))
			OR
			(ptk.status_keaktifan_id = 3
"""

SQL_GURU_TAIL = (
    ")\n\t\t)\n\t\tGROUP BY ptk.ptk_id, ptk.nama, ptk.nip, ptk.nuptk, ptk.jenis_kelamin, "
    "ptk.jenis_ptk_id, ptk.status_keaktifan_id, ptk.soft_delete, pel.gelar_depan, pel.gelar_belakang"
    "\n\t\tORDER BY ptk.nama ASC"
)


def get_guru_list(semester_id, include_lokal=False):
    sql = SQL_GURU_BASE
    if not include_lokal:
        sql += " AND ptk.soft_delete = 0"
    sql += SQL_GURU_TAIL
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, sql, (_tahun(semester_id),))
    out = []
    for r in rs:
        status = _num(r.get("status_keaktifan_id"))
        soft = _num(r.get("soft_delete"))
        is_lokal = status == 3
        if not is_lokal:
            status_teks = "Dapodik"
        elif soft == 0:
            status_teks = "Aktif (Lokal)"
        else:
            status_teks = "Pending (Lokal)"
        item = dict(r)
        item.update(
            {
                "jenis_ptk_id": _num(r.get("jenis_ptk_id")),
                "status_keaktifan_id": status,
                "soft_delete": soft,
                "is_lokal": is_lokal,
                "status_teks": status_teks,
                "nama_lengkap": format_nama(r.get("gelar_depan"), r.get("nama"), r.get("gelar_belakang"))
                or _strip(r.get("nama")),
            }
        )
        out.append(item)
    return srows(out)


def simpan_guru_lokal(nama, nip, jenis_kelamin, tempat_lahir, tanggal_lahir, semester_id):
    nama = _strip(nama)
    tanggal_lahir = _strip(tanggal_lahir)
    if not nama or not tanggal_lahir:
        return _err("Nama dan Tanggal Lahir wajib diisi!")
    jk = _strip(jenis_kelamin) or "L"
    try:
        with tx(ERAPOR_DSN) as c:
            dup = scalar(
                c,
                "SELECT COUNT(*) FROM tabel_ptk WHERE nama = %s AND tanggal_lahir = %s",
                (nama, tanggal_lahir),
            )
            if _num(dup):
                return _err(f"Guru {nama} dengan tanggal lahir tersebut sudah ada di database.")
            # Bersihkan akun yatim lama (mis. guru pernah dihapus lalu ditambah
            # ulang dengan NIP yang sama) supaya tidak ada user_login ganda.
            nip_bersih = _strip(nip)
            if nip_bersih:
                execute(
                    c,
                    "DELETE FROM user_login u "
                    "WHERE LOWER(TRIM(u.userid)) = LOWER(TRIM(%s)) "
                    "AND NOT EXISTS (SELECT 1 FROM tabel_ptk p WHERE p.ptk_id = u.ptk_id)",
                    (nip_bersih,),
                )
            ptk_id = scalar(
                c,
                "INSERT INTO tabel_ptk (ptk_id, nama, nip, jenis_ptk_id, jenis_kelamin, tempat_lahir, "
                "tanggal_lahir, status_keaktifan_id, soft_delete) "
                "VALUES (uuid_generate_v4(), %s, NULLIF(%s, ''), 92, %s, %s, %s, 3, 1) RETURNING ptk_id",
                (nama, nip_bersih, jk, _strip(tempat_lahir), tanggal_lahir),
            )
            sekolah_id = scalar(c, "SELECT sekolah_id FROM tabel_sekolah LIMIT 1")
            execute(
                c,
                "INSERT INTO tabel_ptk_terdaftar (ptk_terdaftar_id, ptk_id, sekolah_id, tahun_ajaran_id, soft_delete) "
                "VALUES (uuid_generate_v4(), %s, %s, %s, 0)",
                (ptk_id, sekolah_id, _tahun(semester_id)),
            )
            execute(
                c,
                "INSERT INTO tabel_ptk_pelengkap (ptk_pelengkap_id, ptk_id) VALUES (uuid_generate_v4(), %s)",
                (ptk_id,),
            )
    except Exception as e:
        app_log("ERROR", f"Gagal insert PTK: {e}")
        return _err(f"Gagal menyimpan guru lokal: {e}")
    app_log("INFO", f"Guru {nama} berhasil ditambahkan secara lokal (status Pending).")
    return _ok(f"Guru {nama} berhasil ditambahkan secara lokal (status Pending).")


def toggle_status_guru(ptk_id, target_status):
    ptk_id = _strip(ptk_id)
    if not ptk_id:
        return _err("Data tidak ditemukan atau guru belum berstatus Pending.")
    try:
        with tx(ERAPOR_DSN) as c:
            n = execute(
                c,
                "UPDATE tabel_ptk SET soft_delete = %s WHERE ptk_id = %s AND status_keaktifan_id = 3",
                (_num(target_status), ptk_id),
            )
    except Exception as e:
        app_log("ERROR", f"Gagal mengubah status guru: {e}")
        return _err(f"Gagal mengubah status guru: {e}")
    if not n:
        return _err("Data tidak ditemukan atau guru belum berstatus Pending.")
    app_log("INFO", "Status guru lokal berhasil diperbarui.")
    return _ok("Status guru lokal berhasil diperbarui.")


def kelola_semua_lokal():
    try:
        with tx(ERAPOR_DSN) as c:
            pending = _num(
                scalar(c, "SELECT COUNT(*) FROM tabel_ptk WHERE status_keaktifan_id = 3 AND soft_delete = 1")
            )
            if pending:
                execute(c, "UPDATE tabel_ptk SET soft_delete = 0 WHERE status_keaktifan_id = 3")
                msg = "Seluruh guru lokal berhasil diaktifkan."
            else:
                execute(c, "UPDATE tabel_ptk SET soft_delete = 1 WHERE status_keaktifan_id = 3")
                msg = "Seluruh guru lokal dikembalikan ke status Pending."
    except Exception as e:
        app_log("ERROR", f"Gagal kelola guru lokal: {e}")
        return _err(f"Gagal kelola guru lokal: {e}")
    app_log("INFO", msg)
    return _ok(msg)


def hapus_guru_lokal(ptk_id):
    ptk_id = _strip(ptk_id)
    try:
        with tx(ERAPOR_DSN) as c:
            ada = _num(
                scalar(
                    c,
                    "SELECT COUNT(*) FROM tabel_ptk WHERE ptk_id = %s AND status_keaktifan_id = 3 AND soft_delete = 1",
                    (ptk_id,),
                )
            )
            if not ada:
                return _err("Data tidak ditemukan atau guru belum berstatus Pending.")
            # Hapus juga akun login guru ini. Tanpa ini, akun lama tertinggal
            # (menunjuk PTK yang sudah dihapus) dan bisa menutupi akun baru saat
            # guru ditambahkan ulang dengan NIP yang sama.
            execute(c, "DELETE FROM user_login WHERE ptk_id = %s", (ptk_id,))
            nip = scalar(c, "SELECT nip FROM tabel_ptk WHERE ptk_id = %s", (ptk_id,))
            if _strip(nip):
                execute(
                    c,
                    "DELETE FROM user_login u "
                    "WHERE LOWER(TRIM(u.userid)) = LOWER(TRIM(%s)) AND u.ptk_id IS NULL",
                    (_strip(nip),),
                )
            execute(c, "DELETE FROM tabel_ptk_terdaftar WHERE ptk_id = %s", (ptk_id,))
            execute(c, "DELETE FROM tabel_ptk_pelengkap WHERE ptk_id = %s", (ptk_id,))
            execute(
                c,
                "DELETE FROM tabel_ptk WHERE ptk_id = %s AND status_keaktifan_id = 3 AND soft_delete = 1",
                (ptk_id,),
            )
    except Exception as e:
        app_log("ERROR", f"Gagal menghapus: {e}")
        return _err(f"Gagal menghapus: {e}")
    app_log("INFO", "Guru lokal berhasil dihapus permanen.")
    return _ok("Guru lokal berhasil dihapus permanen.")


# ---------------------------------------------------------------------------
# Kelas / Rombel
# ---------------------------------------------------------------------------
SQL_KELAS = """
		SELECT r.rombongan_belajar_id, r.nm_kelas AS nama_rombel, r.jenis_rombel, 
		       r.tingkat_pendidikan_id AS tingkat, COALESCE(k.nama_kurikulum, '-') AS nama_kurikulum, 
		       COALESCE(p.nama, '-') AS nama_guru, COALESCE(p.ptk_id::text, '') AS ptk_id, 
		       COALESCE(pel.gelar_depan, '') AS gelar_depan, COALESCE(pel.gelar_belakang, '') AS gelar_belakang,
		       (SELECT COUNT(*) FROM tabel_anggotakelas ak WHERE ak.rombongan_belajar_id = r.rombongan_belajar_id) AS jml_siswa
		FROM tabel_kelas r
		LEFT JOIN tabel_ptk p ON r.ptk_id = p.ptk_id
		LEFT JOIN tabel_ptk_pelengkap pel ON p.ptk_id = pel.ptk_id
		LEFT JOIN tabel_kurikulum k ON r.kurikulum_id = k.kurikulum_id
		WHERE r.semester_id = %s
		GROUP BY r.rombongan_belajar_id, r.nm_kelas, r.jenis_rombel, r.tingkat_pendidikan_id, k.nama_kurikulum, p.nama, p.ptk_id, pel.gelar_depan, pel.gelar_belakang
		ORDER BY (CASE WHEN r.jenis_rombel = 1 THEN 1 WHEN r.jenis_rombel = 51 THEN 2 ELSE 3 END) ASC, r.tingkat_pendidikan_id ASC, r.nm_kelas ASC
	"""


def get_kelas_list(semester_id):
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, SQL_KELAS, (semester_id,))
    out = []
    for r in rs:
        item = dict(r)
        item["jenis_rombel"] = _num(r.get("jenis_rombel"))
        item["tingkat"] = _num(r.get("tingkat"))
        item["jml_siswa"] = _num(r.get("jml_siswa"))
        walas = format_nama(r.get("gelar_depan"), r.get("nama_guru"), r.get("gelar_belakang"))
        if not walas or walas == "-":
            walas = "Belum Diatur"
        item["nama_walas_lengkap"] = walas
        out.append(item)
    return srows(out)


def update_wali_kelas(rombel_id, ptk_id):
    if not _strip(ptk_id):
        return _err("Guru tidak boleh kosong.")
    try:
        with tx(ERAPOR_DSN) as c:
            execute(
                c,
                "UPDATE tabel_kelas SET ptk_id = %s WHERE rombongan_belajar_id = %s",
                (_strip(ptk_id), _strip(rombel_id)),
            )
    except Exception as e:
        app_log("ERROR", f"Gagal update wali kelas: {e}")
        return _err(f"Gagal update wali kelas: {e}")
    app_log("INFO", "Wali kelas berhasil diperbarui.")
    return _ok("Wali kelas berhasil diperbarui.")


# ---------------------------------------------------------------------------
# Pembelajaran
# ---------------------------------------------------------------------------
SQL_PEMBELAJARAN = """
		SELECT p.pembelajaran_id, p.rombongan_belajar_id, p.nama_mata_pelajaran, 
		       COALESCE(p.ptk_terdaftar_id::text, '') AS ptk_terdaftar_id,
		       r.nm_kelas, r.tingkat_pendidikan_id AS tingkat,
		       COALESCE(g1.ptk_id::text, g2.ptk_id::text, '') AS ptk_id,
		       COALESCE(g1.nama, g2.nama, 'Belum Diatur') AS nama_guru,
		       COALESCE(pel1.gelar_depan, pel2.gelar_depan, '') AS gelar_depan,
		       COALESCE(pel1.gelar_belakang, pel2.gelar_belakang, '') AS gelar_belakang
		FROM tabel_pembelajaran p
		LEFT JOIN tabel_kelas r ON p.rombongan_belajar_id = r.rombongan_belajar_id
		LEFT JOIN tabel_ptk_terdaftar pt ON p.ptk_terdaftar_id = pt.ptk_terdaftar_id
		LEFT JOIN tabel_ptk g1 ON pt.ptk_id = g1.ptk_id
		LEFT JOIN tabel_ptk_pelengkap pel1 ON g1.ptk_id = pel1.ptk_id
		LEFT JOIN tabel_ptk g2 ON p.ptk_terdaftar_id = g2.ptk_id
		LEFT JOIN tabel_ptk_pelengkap pel2 ON g2.ptk_id = pel2.ptk_id
		WHERE p.semester_id = %s
		GROUP BY p.pembelajaran_id, p.rombongan_belajar_id, p.nama_mata_pelajaran, p.ptk_terdaftar_id, 
		         r.nm_kelas, r.tingkat_pendidikan_id, g1.ptk_id, g2.ptk_id, g1.nama, g2.nama, 
		         pel1.gelar_depan, pel2.gelar_depan, pel1.gelar_belakang, pel2.gelar_belakang
		ORDER BY r.nm_kelas ASC, 
		         (CASE 
		             WHEN p.nama_mata_pelajaran LIKE '%%Agama%%' THEN 1 
		             WHEN p.nama_mata_pelajaran LIKE '%%Pancasila%%' OR p.nama_mata_pelajaran LIKE '%%PPKn%%' THEN 2 
		             WHEN p.nama_mata_pelajaran LIKE '%%Indonesia%%' THEN 3 
		             WHEN p.nama_mata_pelajaran LIKE '%%Matematika%%' THEN 4 
		             WHEN p.nama_mata_pelajaran LIKE '%%IPA%%' THEN 5 
		             WHEN p.nama_mata_pelajaran LIKE '%%IPS%%' THEN 6 
		             WHEN p.nama_mata_pelajaran LIKE '%%Inggris%%' THEN 7 
		             WHEN p.nama_mata_pelajaran LIKE '%%Seni%%' THEN 8 
		             WHEN p.nama_mata_pelajaran LIKE '%%Jasmani%%' OR p.nama_mata_pelajaran LIKE '%%PJOK%%' THEN 9 
		             WHEN p.nama_mata_pelajaran LIKE '%%Informatika%%' THEN 10 
		             WHEN p.nama_mata_pelajaran LIKE '%%Prakarya%%' THEN 11 
		             ELSE 12 END) ASC
	"""


def get_pembelajaran_list(semester_id):
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, SQL_PEMBELAJARAN, (semester_id,))
    out = []
    for r in rs:
        item = dict(r)
        item["tingkat"] = _num(r.get("tingkat"))
        item["nama_guru_lengkap"] = format_nama(
            r.get("gelar_depan"), r.get("nama_guru"), r.get("gelar_belakang")
        ) or "Belum Diatur"
        out.append(item)
    return srows(out)


def update_guru_mapel(pem_id, ptk_id, semester_id):
    pem_id = _strip(pem_id)
    ptk_id = _strip(ptk_id)
    if not pem_id:
        return _err("ID Pembelajaran tidak boleh kosong.")
    try:
        with tx(ERAPOR_DSN) as c:
            if not ptk_id:
                execute(
                    c,
                    "UPDATE tabel_pembelajaran SET ptk_terdaftar_id = NULL, status_di_kurikulum = 1 "
                    "WHERE pembelajaran_id = %s",
                    (pem_id,),
                )
            else:
                terdaftar = row(
                    c,
                    "SELECT ptk_terdaftar_id FROM tabel_ptk_terdaftar "
                    "WHERE ptk_id = %s AND tahun_ajaran_id = %s LIMIT 1",
                    (ptk_id, _tahun(semester_id)),
                )
                if terdaftar:
                    terdaftar_id = terdaftar["ptk_terdaftar_id"]
                else:
                    sekolah_id = scalar(c, "SELECT sekolah_id FROM tabel_sekolah LIMIT 1")
                    terdaftar_id = scalar(
                        c,
                        "INSERT INTO tabel_ptk_terdaftar (ptk_terdaftar_id, ptk_id, sekolah_id, tahun_ajaran_id, soft_delete) "
                        "VALUES (uuid_generate_v4(), %s, %s, %s, 0) RETURNING ptk_terdaftar_id",
                        (ptk_id, sekolah_id, _tahun(semester_id)),
                    )
                execute(
                    c,
                    "UPDATE tabel_pembelajaran SET ptk_terdaftar_id = %s, status_di_kurikulum = 1 "
                    "WHERE pembelajaran_id = %s",
                    (terdaftar_id, pem_id),
                )
    except Exception as e:
        app_log("ERROR", f"Gagal update guru pembelajaran: {e}")
        return _err(f"Gagal update guru pembelajaran: {e}")
    app_log("INFO", "Guru pengampu mata pelajaran berhasil diperbarui.")
    return _ok("Guru pengampu mata pelajaran berhasil diperbarui.")


# ---------------------------------------------------------------------------
# Anggota kelas
# ---------------------------------------------------------------------------
SQL_ANGGOTA_SELECT = """
		SELECT a.anggota_rombel_id, a.peserta_didik_id, a.rombongan_belajar_id, a.semester_id,
		       COALESCE(s.nm_siswa, '-') AS nm_siswa, COALESCE(s.nis, '-') AS nis, COALESCE(s.nisn, '-') AS nisn, 
		       COALESCE(s.jenis_kelamin, '-') AS jenis_kelamin, COALESCE(k.nm_kelas, '-') AS nm_kelas,
		       COALESCE(k.tingkat_pendidikan_id::text, '-') AS tingkat
		FROM tabel_anggotakelas a
		JOIN tabel_siswa s ON a.peserta_didik_id = s.peserta_didik_id
		JOIN tabel_kelas k ON a.rombongan_belajar_id = k.rombongan_belajar_id
	"""


def get_anggota_kelas(semester_id, rombel_id):
    sql = (
        SQL_ANGGOTA_SELECT
        + "\n\t\tWHERE a.semester_id = %s AND a.rombongan_belajar_id = %s AND k.jenis_rombel = 1"
        + "\n\t\tORDER BY s.nm_siswa ASC\n\t"
    )
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, sql, (semester_id, rombel_id))
    return srows(rs)


def cari_anggota_siswa(semester_id, kata):
    kata = _strip(kata)
    if len(kata) < 2:
        return []
    sql = (
        SQL_ANGGOTA_SELECT
        + "\n\t\tWHERE a.semester_id = %s AND k.jenis_rombel = 1 "
        + "\n\t\t  AND (s.nm_siswa ILIKE %s OR s.nis ILIKE %s OR s.nisn ILIKE %s)"
        + "\n\t\tORDER BY k.tingkat_pendidikan_id ASC, k.nm_kelas ASC, s.nm_siswa ASC"
        + "\n\t\tLIMIT 100\n\t"
    )
    pattern = f"%{kata}%"
    with tx(ERAPOR_DSN, autocommit=True) as c:
        rs = rows(c, sql, (semester_id, pattern, pattern, pattern))
    return srows(rs)


SQL_PINDAH_PESERTA = """
			SELECT peserta_didik_id FROM tabel_anggotakelas 
			WHERE anggota_rombel_id = %s AND semester_id = %s
			LIMIT 1
		"""
SQL_PINDAH_ANGGOTA = """
			UPDATE tabel_anggotakelas 
			SET rombongan_belajar_id = %s 
			WHERE anggota_rombel_id = %s AND semester_id = %s
		"""


def pindah_anggota_kelas(semester_id, rombel_tujuan, anggota_ids):
    rombel_tujuan = _strip(rombel_tujuan)
    if not rombel_tujuan:
        return _err("Pilih kelas tujuan terlebih dahulu.")
    if not isinstance(anggota_ids, (list, tuple)):
        anggota_ids = []
    try:
        with tx(ERAPOR_DSN) as c:
            target = scalar(
                c, "SELECT nm_kelas FROM tabel_kelas WHERE rombongan_belajar_id = %s LIMIT 1",
                (rombel_tujuan,),
            )
            pindah = 0
            for aid in anggota_ids:
                aid = _strip(aid)
                if not aid:
                    continue
                pd = scalar(c, SQL_PINDAH_PESERTA, (aid, semester_id))
                if not pd:
                    continue
                execute(c, SQL_PINDAH_ANGGOTA, (rombel_tujuan, aid, semester_id))
                execute(
                    c,
                    "UPDATE tabel_cat_wali SET rombongan_belajar_id = %s "
                    "WHERE peserta_didik_id = %s AND semester_id = %s",
                    (rombel_tujuan, pd, semester_id),
                )
                execute(
                    c,
                    "UPDATE tabel_nilai_formatif SET rombongan_belajar_id = %s "
                    "WHERE peserta_didik_id = %s AND semester_id = %s",
                    (rombel_tujuan, pd, semester_id),
                )
                execute(
                    c,
                    "UPDATE tabel_sumatif_pas SET rombongan_belajar_id = %s "
                    "WHERE peserta_didik_id = %s AND semester_id = %s",
                    (rombel_tujuan, pd, semester_id),
                )
                execute(
                    c,
                    "UPDATE tabel_deskripsi SET rombongan_belajar_id = %s WHERE anggota_rombel_id = %s",
                    (rombel_tujuan, aid),
                )
                execute(
                    c,
                    "UPDATE tabel_deskripsi_tengah SET rombongan_belajar_id = %s WHERE anggota_rombel_id = %s",
                    (rombel_tujuan, aid),
                )
                execute(
                    c,
                    "UPDATE tabel_ptspas SET rombongan_belajar_id = %s WHERE anggota_rombel_id = %s",
                    (rombel_tujuan, aid),
                )
                pindah += 1
    except Exception as e:
        app_log("ERROR", f"Gagal menyimpan perubahan ke database: {e}")
        return _err(f"Gagal menyimpan perubahan ke database: {e}")
    nama = target or "kelas tujuan"
    app_log("INFO", f"Berhasil memindahkan {pindah} murid ke {nama} (rombel: {rombel_tujuan})")
    return _ok(f"Berhasil memindahkan {pindah} murid ke {nama}.")


# ---------------------------------------------------------------------------
# Dapodik (Tarik data murid)
# ---------------------------------------------------------------------------
SQL_DAPODIK_SISWA = """
	SELECT
		pd."peserta_didik_id"::text,
		COALESCE(pd."nisn", ''),
		COALESCE(pd."alamat_jalan", ''),
		COALESCE(pd."rt"::text, ''),
		COALESCE(pd."rw"::text, ''),
		COALESCE(pd."nama_dusun", ''),
		COALESCE(pd."desa_kelurahan", ''),
		COALESCE(pd."kode_pos", ''),
		COALESCE(d."nama", ''),
		COALESCE(k."nama", ''),
		COALESCE(kb."nama", ''),
		COALESCE(pr."nama", ''),
		COALESCE(pd."nomor_telepon_seluler", ''),
		COALESCE(pd."nomor_telepon_rumah", ''),
		COALESCE(pd."nama_ayah", ''),
		COALESCE(pd."nama_ibu_kandung", ''),
		COALESCE(pd."nama_wali", ''),
		COALESCE(pa."nama", ''),
		COALESCE(pi."nama", ''),
		COALESCE(pw."nama", ''),
		COALESCE(pd."anak_keberapa"::text, ''),
		COALESCE(reg."sekolah_asal", ''),
		reg."tanggal_masuk_sekolah"
	FROM "peserta_didik" pd
	LEFT JOIN "ref"."mst_wilayah" d ON TRIM(pd."kode_wilayah") = TRIM(d."kode_wilayah")
	LEFT JOIN "ref"."mst_wilayah" k ON TRIM(d."mst_kode_wilayah") = TRIM(k."kode_wilayah")
	LEFT JOIN "ref"."mst_wilayah" kb ON TRIM(k."mst_kode_wilayah") = TRIM(kb."kode_wilayah")
	LEFT JOIN "ref"."mst_wilayah" pr ON TRIM(kb."mst_kode_wilayah") = TRIM(pr."kode_wilayah")
	LEFT JOIN "ref"."pekerjaan" pa ON pd."pekerjaan_id_ayah" = pa."pekerjaan_id"
	LEFT JOIN "ref"."pekerjaan" pi ON pd."pekerjaan_id_ibu" = pi."pekerjaan_id"
	LEFT JOIN "ref"."pekerjaan" pw ON pd."pekerjaan_id_wali" = pw."pekerjaan_id"
	LEFT JOIN LATERAL (
		SELECT r."sekolah_asal", r."tanggal_masuk_sekolah"
		FROM "registrasi_peserta_didik" r
		WHERE r."peserta_didik_id" = pd."peserta_didik_id"
		  AND COALESCE(r."soft_delete", 0) = 0
		ORDER BY r."tanggal_masuk_sekolah" ASC NULLS LAST,
		         r."create_date" ASC NULLS LAST
		LIMIT 1
	) reg ON TRUE
	WHERE COALESCE(pd."soft_delete", 0) = 0
"""

# Perbarui hanya kolom yang masih kosong agar koreksi manual di e-Rapor tidak
# tertimpa. Alamat siswa tetap disinkronkan bila Dapodik punya alamat.
SQL_DAPODIK_UPDATE_SISWA = """
	UPDATE "tabel_siswa" SET
		"alamat_siswa" = COALESCE(NULLIF(%s::text, ''), "alamat_siswa"),
		"telepon_siswa" = COALESCE(NULLIF(TRIM("telepon_siswa"), ''), NULLIF(%s::text, '')),
		"diterima_tanggal" = COALESCE("diterima_tanggal", %s::date),
		"nm_ayah" = COALESCE(NULLIF(TRIM("nm_ayah"), ''), NULLIF(%s::text, '')),
		"nm_ibu" = COALESCE(NULLIF(TRIM("nm_ibu"), ''), NULLIF(%s::text, '')),
		"pekerjaan_ayah" = COALESCE(NULLIF(TRIM("pekerjaan_ayah"), ''), NULLIF(%s::text, '')),
		"pekerjaan_ibu" = COALESCE(NULLIF(TRIM("pekerjaan_ibu"), ''), NULLIF(%s::text, '')),
		"nm_wali" = COALESCE(NULLIF(TRIM("nm_wali"), ''), NULLIF(%s::text, '')),
		"pekerjaan_wali" = COALESCE(NULLIF(TRIM("pekerjaan_wali"), ''), NULLIF(%s::text, ''))
	WHERE "peserta_didik_id"::uuid = %s::uuid
"""

SQL_DAPODIK_UPDATE_PELENGKAP = """
	UPDATE "tabel_siswa_pelengkap" SET
		"anak_ke" = COALESCE("anak_ke", %s::numeric),
		"sekolah_asal" = COALESCE(NULLIF(TRIM("sekolah_asal"), ''), NULLIF(%s::text, '')),
		"diterima_kelas" = COALESCE(NULLIF(TRIM("diterima_kelas"), ''), NULLIF(%s::text, '')),
		"alamat_ortu" = COALESCE(NULLIF(TRIM("alamat_ortu"), ''), NULLIF(%s::text, '')),
		"telepon_ortu" = COALESCE(NULLIF(TRIM("telepon_ortu"), ''), NULLIF(%s::text, '')),
		"alamat_wali" = COALESCE(NULLIF(TRIM("alamat_wali"), ''), NULLIF(%s::text, '')),
		"telepon_wali" = COALESCE(NULLIF(TRIM("telepon_wali"), ''), NULLIF(%s::text, ''))
	WHERE "peserta_didik_id"::uuid = %s::uuid
"""

SQL_DAPODIK_INSERT_PELENGKAP = """
	INSERT INTO "tabel_siswa_pelengkap" (
		"pelengkap_siswa_id", "peserta_didik_id", "anak_ke",
		"sekolah_asal", "diterima_kelas", "alamat_ortu", "telepon_ortu",
		"alamat_wali", "telepon_wali"
	)
	SELECT uuid_generate_v4(), %s::uuid, %s::numeric,
	       NULLIF(%s::text, ''), NULLIF(%s::text, ''), NULLIF(%s::text, ''),
	       NULLIF(%s::text, ''), NULLIF(%s::text, ''), NULLIF(%s::text, '')
	WHERE NOT EXISTS (
		SELECT 1 FROM "tabel_siswa_pelengkap" WHERE "peserta_didik_id" = %s::uuid
	)
"""


def _cut(v, n):
    """Potong teks agar tidak melebihi panjang kolom e-Rapor."""
    return _strip(v)[:n]


def _telepon_dapodik(seluler, rumah):
    """Gunakan nomor seluler bila ada, lalu nomor rumah."""
    return _cut(seluler, 20) or _cut(rumah, 20)


def _format_alamat_dapodik(
    jalan, rt, rw, dusun, desa_kelurahan, desa_ref, kecamatan, kabupaten, provinsi, kode_pos
):
    # Wilayah saja (tanpa jalan/dusun/RT/RW) tidak cukup untuk menggantikan
    # alamat siswa yang sudah ada.
    if not any(_strip(v) for v in (jalan, dusun, rt, rw)):
        return ""
    parts = []
    if _strip(jalan):
        parts.append(_strip(jalan))
    if _strip(dusun):
        parts.append("Dusun " + _strip(dusun))
    rt_s, rw_s = _strip(rt), _strip(rw)
    if rt_s or rw_s:
        parts.append(f"RT/RW {rt_s or '0'}/{rw_s or '0'}")
    desa = _strip(desa_ref) or _strip(desa_kelurahan)
    for prefix in ("Desa/Kel. ", "Desa/Kel.", "Desa ", "Kel. ", "Kel."):
        if desa.startswith(prefix):
            desa = desa[len(prefix):].strip()
            break
    if desa:
        parts.append("Desa/Kel. " + desa)
    for wilayah in (kecamatan, kabupaten, provinsi):
        if _strip(wilayah):
            parts.append(_strip(wilayah))
    if _strip(kode_pos):
        parts.append("Kode Pos " + _strip(kode_pos))
    return ", ".join(parts)


def cek_koneksi_dapodik():
    try:
        with tx(DAPODIK_DSN, autocommit=True) as c:
            n = _num(scalar(c, 'SELECT count(*) FROM "peserta_didik" WHERE COALESCE("soft_delete", 0) = 0'))
        if n > 0:
            msg = f"Dapodik aktif! Ditemukan {n} data peserta didik siap disinkronkan."
        else:
            msg = "Dapodik terhubung, tetapi belum ada data peserta didik (database Dapodik masih kosong)."
        return {"terhubung": True, "total_alamat": n, "message": msg}
    except Exception as e:
        app_log("WARN", f"Gagal menghubungkan ke database Dapodik: {e}")
        return {
            "terhubung": False,
            "total_alamat": 0,
            "message": "Dapodik tidak terhubung. Periksa pengaturan koneksi database Dapodik (DAPODIK_DSN).",
        }


def jalankan_tarik_alamat():
    """Tarik data murid dari Dapodik -> tabel_siswa & tabel_siswa_pelengkap.

    Alamat selalu diperbarui (perilaku lama). Kolom lain hanya diisi bila masih
    kosong, supaya koreksi manual di e-Rapor tidak hilang.
    """
    app_log("INFO", "Menghubungkan ke database Dapodik...")
    try:
        dap = psycopg2_connect(DAPODIK_DSN)
    except Exception as e:
        app_log("ERROR", f"Gagal membuka koneksi database Dapodik: {e}")
        return _err("Gagal membuka koneksi database Dapodik.")
    try:
        cur = dap.cursor()
        cur.execute(SQL_DAPODIK_SISWA)
        data = cur.fetchall()
    except Exception as e:
        dap.close()
        app_log("ERROR", f"Gagal membaca query Dapodik: {e}")
        return _err("Gagal membaca query Dapodik.")
    total = len(data)
    if total == 0:
        dap.close()
        return _err("Tidak ada data peserta didik yang dapat ditarik dari Dapodik.")
    app_log("INFO", f"Memulai sinkronisasi {total} murid dari Dapodik ke e-Rapor")
    try:
        er = psycopg2_connect(ERAPOR_DSN)
    except Exception as e:
        dap.close()
        app_log("ERROR", f"Koneksi database e-Rapor belum siap: {e}")
        return _err("Koneksi database e-Rapor belum siap.")

    berhasil = 0
    dilewati = 0
    idx = 0
    try:
        ecur = er.cursor()
        # Peta ID/NISN e-Rapor, untuk cadangan bila UUID Dapodik berbeda.
        ecur.execute(
            'SELECT "peserta_didik_id"::text, UPPER(TRIM(COALESCE("nisn", \'\'))), '
            'COALESCE("alamat_siswa", \'\') FROM "tabel_siswa"'
        )
        er_ids = set()
        nisn_map = {}
        er_alamat = {}
        for pid, nisn, alamat_lama in ecur.fetchall():
            er_ids.add(pid)
            er_alamat[pid] = _strip(alamat_lama)
            if nisn and nisn not in nisn_map:
                nisn_map[nisn] = pid
        for row in data:
            idx += 1
            (
                pdid,
                nisn,
                jalan,
                rt,
                rw,
                dusun,
                desa_kelurahan,
                kode_pos,
                desa_ref,
                kecamatan,
                kabupaten,
                provinsi,
                tel_seluler,
                tel_rumah,
                nm_ayah,
                nm_ibu,
                nm_wali,
                krj_ayah,
                krj_ibu,
                krj_wali,
                anak_ke,
                sekolah_asal,
                tanggal_masuk,
            ) = row
            target = _strip(pdid)
            if target not in er_ids:
                target = nisn_map.get(_strip(nisn).upper(), "")
            if target:
                alamat = _format_alamat_dapodik(
                    jalan, rt, rw, dusun, desa_kelurahan, desa_ref,
                    kecamatan, kabupaten, provinsi, kode_pos,
                )
                telepon = _telepon_dapodik(tel_seluler, tel_rumah)
                wali_ada = bool(_strip(nm_wali))
                # Bila Dapodik tidak punya alamat, pakai alamat e-Rapor yang sudah
                # ada sebagai default alamat orang tua/wali.
                alamat_ortu = alamat or er_alamat.get(target, "")
                try:
                    ecur.execute(
                        SQL_DAPODIK_UPDATE_SISWA,
                        (
                            alamat,
                            telepon,
                            tanggal_masuk,
                            _cut(nm_ayah, 100),
                            _cut(nm_ibu, 100),
                            _cut(krj_ayah, 30),
                            _cut(krj_ibu, 30),
                            _cut(nm_wali, 100),
                            _cut(krj_wali, 30),
                            target,
                        ),
                    )
                    n_siswa = ecur.rowcount
                    ecur.execute(
                        SQL_DAPODIK_UPDATE_PELENGKAP,
                        (
                            _int_or_none(anak_ke),
                            _cut(sekolah_asal, 100),
                            "VII",
                            alamat_ortu,
                            telepon,
                            alamat_ortu if wali_ada else "",
                            telepon if wali_ada else "",
                            target,
                        ),
                    )
                    n_pelengkap = ecur.rowcount
                    if n_siswa and not n_pelengkap:
                        ecur.execute(
                            SQL_DAPODIK_INSERT_PELENGKAP,
                            (
                                target,
                                _int_or_none(anak_ke),
                                _cut(sekolah_asal, 100),
                                "VII",
                                alamat_ortu,
                                telepon,
                                alamat_ortu if wali_ada else "",
                                telepon if wali_ada else "",
                                target,
                            ),
                        )
                        n_pelengkap = ecur.rowcount
                    if n_siswa or n_pelengkap:
                        berhasil += 1
                    else:
                        dilewati += 1
                    er.commit()
                except Exception as e:
                    er.rollback()
                    dilewati += 1
                    app_log("WARN", f"Gagal menyinkronkan murid {pdid}: {e}")
            else:
                dilewati += 1
            persen = int(idx * 100 / total)
            bus.emit(
                "tarik-alamat-progress",
                {
                    "persen": persen,
                    "pesan": f"Memproses {idx} dari {total} murid ({persen}%)...",
                    "total": total,
                    "berhasil": berhasil,
                    "dilewati": dilewati,
                },
            )
            if TARIK_SLEEP > 0:
                time.sleep(TARIK_SLEEP)
    finally:
        try:
            dap.close()
        except Exception:
            pass
        try:
            er.close()
        except Exception:
            pass
    msg = f"Selesai! Data {berhasil} murid berhasil disinkronkan dari Dapodik."
    if dilewati:
        msg += f" {dilewati} murid tidak ditemukan di e-Rapor atau gagal diproses."
    app_log("INFO", f"Sinkronisasi data Dapodik selesai: {berhasil}/{total} (dilewati {dilewati})")
    return _ok(msg, total=total, berhasil=berhasil, dilewati=dilewati)



def psycopg2_connect(dsn):
    import psycopg2

    return psycopg2.connect(dsn, connect_timeout=10)


# ---------------------------------------------------------------------------
# Log frontend & halaman unduhan
# ---------------------------------------------------------------------------
def log_frontend(level, msg):
    app_log(_strip(level) or "INFO", _strip(msg))
    return None


def open_download_page():
    return {"url": DOWNLOAD_URL}


# ---------------------------------------------------------------------------
# Registry: nama binding -> handler
# ---------------------------------------------------------------------------
HANDLERS = {
    "GetAppInfo": lambda: get_app_info(),
    "GetSekolah": lambda: get_sekolah(),
    "GetSemester": lambda: get_semester(),
    "GetSemesterAktif": lambda: get_semester_aktif(),
    "DoLogin": lambda u, p, s, sid, snama: do_login(u, p, s, sid, snama),
    "GetDashboardStats": lambda semester: get_dashboard_stats(semester),
    "GetMuridList": lambda semester: get_murid_list(semester),
    "UpdateDataMurid": lambda obj: update_data_murid(obj),
    "PerbaikiStatusAnak": lambda semester, status, timpa: perbaiki_status_anak(semester, status, timpa),
    "IsiAlamatOrtu": lambda semester, timpa: isi_alamat_ortu(semester, timpa),
    "GetGuruList": lambda semester, include_lokal=False: get_guru_list(semester, bool(include_lokal)),
    "SimpanGuruLokal": lambda nama, nip, jk, ttl, tgl, semester: simpan_guru_lokal(nama, nip, jk, ttl, tgl, semester),
    "ToggleStatusGuru": lambda ptk, target: toggle_status_guru(ptk, target),
    "KelolaSemuaLokal": lambda: kelola_semua_lokal(),
    "HapusGuruLokal": lambda ptk: hapus_guru_lokal(ptk),
    "GetKelasList": lambda semester: get_kelas_list(semester),
    "UpdateWaliKelas": lambda rombel, ptk: update_wali_kelas(rombel, ptk),
    "GetPembelajaranList": lambda semester: get_pembelajaran_list(semester),
    "UpdateGuruMapel": lambda pem, ptk, semester: update_guru_mapel(pem, ptk, semester),
    "GetAnggotaKelas": lambda semester, rombel: get_anggota_kelas(semester, rombel),
    "CariAnggotaSiswa": lambda semester, kata: cari_anggota_siswa(semester, kata),
    "PindahAnggotaKelas": lambda semester, tujuan, ids: pindah_anggota_kelas(semester, tujuan, ids),
    "CekKoneksiDapodik": lambda: cek_koneksi_dapodik(),
    "JalankanTarikAlamat": lambda: jalankan_tarik_alamat(),
    "OpenDownloadPage": lambda: open_download_page(),
    "LogFrontend": lambda level, msg: log_frontend(level, msg),
}

# Metode yang boleh dipanggil tanpa token login
PUBLIC_METHODS = {
    "GetAppInfo",
    "GetSekolah",
    "GetSemester",
    "GetSemesterAktif",
    "DoLogin",
    "LogFrontend",
    "OpenDownloadPage",
}
