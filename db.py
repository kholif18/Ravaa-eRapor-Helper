"""Koneksi database, sanitisasi nilai, bus event (SSE), dan log aplikasi."""
import datetime
import decimal
import queue
import threading
from contextlib import contextmanager

import psycopg2
import psycopg2.extras

from config import ERAPOR_DSN, LOG_FILE


# ---------------------------------------------------------------- koneksi
@contextmanager
def tx(dsn: str = ERAPOR_DSN, autocommit: bool = False):
    """Transaksi ke database. Commit di akhir, rollback bila error."""
    conn = psycopg2.connect(dsn, connect_timeout=10)
    try:
        if autocommit:
            conn.autocommit = True
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()


def rows(conn, sql: str, args=()):
    """SELECT -> list[dict] (key = alias kolom)."""
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, args)
        if cur.description is None:
            return []
        return [dict(r) for r in cur.fetchall()]


def row(conn, sql: str, args=()):
    r = rows(conn, sql, args)
    return r[0] if r else None


def scalar(conn, sql: str, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        v = cur.fetchone()
        return v[0] if v else None


def vals(conn, sql: str, args=()):
    """SELECT -> tuple baris pertama (akses per indeks, seperti scanning Go)."""
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone()


def execute(conn, sql: str, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.rowcount


# ---------------------------------------------------------------- sanitasi
def san(v):
    """Nilai psycopg2 -> tipe ramah JSON (Decimal -> int/float, date -> iso)."""
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    if isinstance(v, memoryview):
        return v.tobytes().decode("utf-8", "replace")
    if isinstance(v, (list, tuple)):
        return [san(x) for x in v]
    if isinstance(v, dict):
        return {k: san(x) for k, x in v.items()}
    return v


def srows(rs):
    return [san(r) for r in rs]


# ---------------------------------------------------------------- event bus
class EventBus:
    """Bus event ala Wails EventsEmit -> listener runtime.EventsOnMultiple."""

    def __init__(self):
        self._subs = []
        self._lock = threading.Lock()

    def subscribe(self, maxsize=500):
        q = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def emit(self, event: str, payload: dict):
        import json

        data = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait((event, data))
                except Exception:
                    pass


bus = EventBus()


# ---------------------------------------------------------------- log
_log_lock = threading.Lock()


def app_log(level: str, msg: str):
    """Tulis log persis format aplikasi asli: [%s] [%s] %s\\n"""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _log_lock:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{stamp}] [{level}] {msg}\n")
        except OSError:
            pass
