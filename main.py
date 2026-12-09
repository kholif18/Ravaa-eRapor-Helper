"""Ravaa eRapor Helper — versi web (FastAPI).

Menyajikan frontend Wails asli (static/) + endpoint JSON yang menggantikan
binding Go window.go.main.App.* dan SSE pengganti runtime.EventsOnMultiple.
"""
import asyncio
import inspect
import json
import os
import queue as _queue
import threading

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import db
import ops
from config import HOST, PORT, SESSION_IDLE_MINUTES, STATIC_DIR, VERSION, APP_TITLE

app = FastAPI(title=APP_TITLE, version=VERSION, docs_url=None, redoc_url=None)


# --------------------------------------------------------------------------- respons error
def _http_error(status: int, detail: str):
    return JSONResponse(status_code=status, content={"detail": detail})


# --------------------------------------------------------------------------- pemanggilan metode
def _call(name: str, args: list):
    fn = ops.HANDLERS[name]
    sig = inspect.signature(fn)
    params = list(sig.parameters.values())
    args = list(args or [])

    # Handler tanpa parameter mengabaikan argumen berlebih; selainnya dipetakan
    # posisional sesuai binding Wails (Go: func(a, b, c)).
    if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
        return fn(*args)
    if len(args) > len(params):
        args = args[: len(params)]
    while len(args) < len(params):
        p = params[len(args)]
        if p.default is inspect.Parameter.empty:
            raise TypeError(f"{name}: argumen kurang ({p.name})")
        args.append(p.default)
    return fn(*args)


@app.post("/api/method/{name}")
async def api_method(name: str, request: Request):
    if name not in ops.HANDLERS:
        return _http_error(404, f"Metode tidak dikenal: {name}")

    # token login untuk metode non-publik
    if name not in ops.PUBLIC_METHODS:
        token = request.headers.get("X-Auth-Token", "")
        if not token:
            qs = request.query_params
            token = qs.get("token", "")
        if not ops.check_session(token):
            return _http_error(401, "Sesi berakhir. Silakan login ulang.")

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    args = payload.get("args") if isinstance(payload, dict) else None
    if not isinstance(args, list):
        args = []

    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(None, _call, name, args)
    except TypeError as e:
        db.app_log("ERROR", f"{name}: {e}")
        return _http_error(400, str(e))
    except Exception as e:
        db.app_log("ERROR", f"{name} gagal: {e!r}")
        return _http_error(500, f"Terjadi kesalahan sistem: {e}")

    return JSONResponse(content=_jsonable(result))


def _jsonable(v):
    if isinstance(v, (dict, list)):
        return db.srows(v) if isinstance(v, list) else {k: _jsonable(x) for k, x in v.items()}
    return db.san(v) if not isinstance(v, (str, int, float, bool, type(None))) else v


# --------------------------------------------------------------------------- bus event (SSE)
@app.get("/api/events")
async def api_events(request: Request):
    loop = asyncio.get_event_loop()
    q = await loop.run_in_executor(None, db.bus.subscribe)
    aq: asyncio.Queue = asyncio.Queue(maxsize=500)
    stop = threading.Event()

    def pump():
        """Jembatan queue.Queue (thread) -> asyncio.Queue (loop utama)."""
        while not stop.is_set():
            try:
                item = q.get(timeout=10.0)
            except _queue.Empty:
                try:
                    loop.call_soon_threadsafe(aq.put_nowait, None)
                except Exception:
                    break
                continue
            try:
                loop.call_soon_threadsafe(aq.put_nowait, item)
            except Exception:
                break
        db.bus.unsubscribe(q)

    threading.Thread(target=pump, daemon=True).start()

    async def gen():
        ended = "selesai normal"
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    ended = "klien terdeteksi putus (is_disconnected)"
                    break
                try:
                    item = await asyncio.wait_for(aq.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    yield ": ping\n\n"
                    continue
                event, data = item
                payload = json.dumps(
                    {"event": event, "data": json.loads(data)}, ensure_ascii=False
                )
                db.app_log("DEBUG", f"SSE kirim event {event} ({len(payload)} bytes)")
                yield f"data: {payload}\n\n"
        except asyncio.CancelledError:
            ended = "dibatalkan (client gone)"
            raise
        except Exception as e:  # pragma: no cover - diagnostik
            ended = f"exception: {e!r}"
            raise
        finally:
            stop.set()
            db.app_log("DEBUG", f"SSE stream ditutup: {ended}")

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# --------------------------------------------------------------------------- statis
@app.middleware("http")
async def no_stale_cache(request: Request, call_next):
    """Aset statis selalu divalidasi ulang (ETag -> 304) supaya perubahan
    seperti gambar QRIS langsung terlihat tanpa refresh keras."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/api/version")
async def api_version():
    return {
        "version": VERSION,
        "title": APP_TITLE,
        "idle_minutes": SESSION_IDLE_MINUTES,
    }


def _request_token(request: Request) -> str:
    token = request.headers.get("X-Auth-Token", "")
    if not token:
        token = request.query_params.get("token", "")
    return token


@app.get("/api/session")
async def api_session(request: Request):
    """Dipakai frontend untuk memulihkan sesi setelah refresh."""
    s = ops.session_info(_request_token(request))
    if not s:
        return _http_error(401, "Sesi berakhir. Silakan login ulang.")
    return {
        "type": "success",
        "user": s.get("user", ""),
        "level": s.get("level", ""),
        "semester_id": s.get("semester_id", ""),
        "semester_nama": s.get("semester_nama", ""),
        "sekolah_id": s.get("sekolah_id", ""),
        "sekolah_nama": s.get("sekolah_nama", ""),
        "idle_minutes": SESSION_IDLE_MINUTES,
    }


@app.post("/api/logout")
async def api_logout(request: Request):
    ops.remove_session(_request_token(request))
    return {"status": "success"}


@app.get("/")
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


# Cache singkat agar perubahan hasil edit tetap terlihat saat pengembangan
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return _http_error(404, "Tidak ditemukan")
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


if __name__ == "__main__":
    db.app_log("INFO", f"{APP_TITLE} {VERSION} berjalan di http://{HOST}:{PORT}/")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
