/*
 * Shim Wails runtime untuk Ravaa eRapor Helper (versi web).
 *
 * Frontend asli memanggil:
 *   window.go.main.App.<Metode>(...args)   -> binding Go -> diganti fetch ke backend
 *   window.runtime.EventsOnMultiple(n, cb, max) -> SSE ke /api/events
 *
 * File ini harus dimuat SEBELUM bundle index.b45dd23f.js.
 */
(function () {
  "use strict";

  var TOKEN_KEY = "ravaa_erapor_token";
  var EXP_KEY = "ravaa_erapor_exp";
  var ACTIVITY_KEY = "ravaa_erapor_last_activity";
  var TAB_KEY = "ravaa_erapor_tab";
  var IDLE_MS = 30 * 60 * 1000;
  var lastMark = 0;
  var lastBeat = 0;
  var loggingOut = false;

  function store() {
    try {
      return window.localStorage;
    } catch (e) {
      return null;
    }
  }

  function storageGet(key) {
    try {
      var s = store();
      if (s) {
        var v = s.getItem(key);
        if (v !== null) return v;
      }
      return sessionStorage.getItem(key);
    } catch (e) {
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      var s = store();
      if (s) s.setItem(key, value);
    } catch (e) {
      /* ignore */
    }
  }

  function storageRemove(key) {
    try {
      var s = store();
      if (s) s.removeItem(key);
    } catch (e) {
      /* ignore */
    }
    try {
      sessionStorage.removeItem(key);
    } catch (e) {
      /* ignore */
    }
  }

  function num(key) {
    var v = parseInt(storageGet(key) || "0", 10);
    return isFinite(v) ? v : 0;
  }

  function rawToken() {
    return storageGet(TOKEN_KEY) || "";
  }

  function clearToken() {
    storageRemove(TOKEN_KEY);
    storageRemove(EXP_KEY);
    storageRemove(ACTIVITY_KEY);
  }

  function getToken() {
    var t = rawToken();
    if (!t) return "";
    var now = Date.now();
    var exp = num(EXP_KEY);
    var last = num(ACTIVITY_KEY);
    if ((exp && now > exp) || (last && now - last > IDLE_MS)) {
      clearToken();
      return "";
    }
    return t;
  }

  function setToken(t, idleMs) {
    if (!t) return;
    var now = Date.now();
    if (idleMs && idleMs > 0) IDLE_MS = idleMs;
    storageSet(TOKEN_KEY, t);
    storageSet(EXP_KEY, String(now + IDLE_MS));
    storageSet(ACTIVITY_KEY, String(now));
    // bersihkan token lama di sessionStorage (versi sebelumnya)
    try {
      sessionStorage.removeItem(TOKEN_KEY);
    } catch (e) {
      /* ignore */
    }
  }

  // ---------------------------------------------------------------- sesi
  function sessionInfo() {
    var tok = getToken();
    if (!tok) return Promise.resolve(null);
    return fetch("/api/session", {
      method: "GET",
      headers: { "X-Auth-Token": tok },
      credentials: "same-origin",
    })
      .then(function (res) {
        if (!res.ok) {
          clearToken();
          return null;
        }
        return res.json();
      })
      .catch(function () {
        return null;
      });
  }

  function logout(reason) {
    if (loggingOut) return;
    loggingOut = true;
    var tok = rawToken();
    clearToken();
    var done = function () {
      try {
        window.location.reload();
      } catch (e) {
        /* ignore */
      }
    };
    if (!tok || typeof fetch !== "function") {
      done();
      return;
    }
    fetch("/api/logout", {
      method: "POST",
      headers: { "X-Auth-Token": tok },
      credentials: "same-origin",
    })
      .then(done)
      .catch(done);
  }

  function markActivity() {
    var t = rawToken();
    if (!t) return;
    var now = Date.now();
    var exp = num(EXP_KEY);
    var last = num(ACTIVITY_KEY);
    if ((exp && now > exp) || (last && now - last > IDLE_MS)) {
      logout("idle");
      return;
    }
    if (now - lastMark < 3000) return;
    lastMark = now;
    storageSet(ACTIVITY_KEY, String(now));
    storageSet(EXP_KEY, String(now + IDLE_MS));
    // Segarkan last_seen di server minimal sekali per menit.
    if (now - lastBeat > 60000) {
      lastBeat = now;
      sessionInfo();
    }
  }

  function checkIdle() {
    if (!rawToken()) return;
    var now = Date.now();
    var exp = num(EXP_KEY);
    var last = num(ACTIVITY_KEY) || now;
    if ((exp && now > exp) || now - last >= IDLE_MS) logout("idle");
  }

  function startIdleWatch() {
    ["mousemove", "mousedown", "keydown", "scroll", "touchstart", "click"].forEach(
      function (ev) {
        window.addEventListener(ev, markActivity, { passive: true });
      }
    );
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) {
        checkIdle();
        markActivity();
      }
    });
    window.addEventListener("focus", function () {
      checkIdle();
      markActivity();
    });
    setInterval(checkIdle, 20000);
  }

  // Simpan tab terakhir supaya refresh kembali ke halaman yang sama.
  document.addEventListener(
    "click",
    function (e) {
      var el = e.target;
      if (!el || !el.closest) return;
      var btn = el.closest('#v-pills-tab button[data-tab]');
      if (btn) {
        try {
          storageSet(TAB_KEY, btn.getAttribute("data-tab") || "");
        } catch (err) {
          /* ignore */
        }
      }
    },
    true
  );

  // Sinkronkan durasi idle dengan konfigurasi server.
  if (typeof fetch === "function") {
    fetch("/api/version")
      .then(function (r) {
        return r.json();
      })
      .then(function (d) {
        if (d && d.idle_minutes > 0) {
          IDLE_MS = d.idle_minutes * 60 * 1000;
          checkIdle();
        }
      })
      .catch(function () {
        /* pakai default 30 menit */
      });
  }

  // ---------------------------------------------------------------- binding
  function callMethod(name, args) {
    var body = JSON.stringify({ args: args || [] });
    var headers = { "Content-Type": "application/json" };
    var tok = getToken();
    if (tok) headers["X-Auth-Token"] = tok;

    return fetch("/api/method/" + encodeURIComponent(name), {
      method: "POST",
      headers: headers,
      body: body,
      credentials: "same-origin",
    }).then(function (res) {
      return res
        .json()
        .catch(function () {
          return null;
        })
        .then(function (data) {
          if (!res.ok) {
            if (res.status === 401) {
              clearToken();
              if (!loggingOut) {
                loggingOut = true;
                window.location.reload();
              }
            }
            var msg =
              (data && (data.detail || data.message)) ||
              "HTTP " + res.status;
            throw new Error(msg);
          }
          // simpan token login
          if (data && typeof data === "object" && data.token) {
            setToken(data.token, data.idle_minutes);
            markActivity();
          }
          return data;
        });
    });
  }

  var App = new Proxy(
    {},
    {
      get: function (_t, prop) {
        if (typeof prop !== "string") return undefined;
        return function () {
          return callMethod(prop, Array.prototype.slice.call(arguments));
        };
      },
      has: function () {
        return true;
      },
    }
  );

  window.go = { main: { App: App } };

  // ---------------------------------------------------------------- events
  var listeners = {}; // nama event -> [callback]
  var source = null;

  function ensureStream() {
    if (source) return;
    if (typeof EventSource === "undefined") return;
    var tok = getToken();
    var url = "/api/events" + (tok ? "?token=" + encodeURIComponent(tok) : "");
    source = new EventSource(url);
    source.onmessage = function (e) {
      var payload;
      try {
        payload = JSON.parse(e.data);
      } catch (err) {
        return;
      }
      if (!payload || !payload.event) return;
      var fns = listeners[payload.event] || [];
      fns.forEach(function (fn) {
        try {
          fn(payload.data, payload.event);
        } catch (err) {
          console.error("[shim] listener event error:", err);
        }
      });
    };
    source.onerror = function () {
      // EventSource reconnect otomatis; biarkan saja
    };
  }

  window.runtime = {
    EventsOnMultiple: function (name, cb) {
      if (typeof name !== "string" || typeof cb !== "function") return function () {};
      (listeners[name] = listeners[name] || []).push(cb);
      ensureStream();
      return function () {
        var arr = listeners[name] || [];
        var i = arr.indexOf(cb);
        if (i >= 0) arr.splice(i, 1);
      };
    },
    EventsOn: function (name, cb) {
      return window.runtime.EventsOnMultiple(name, cb);
    },
    EventsEmit: function () {
      /* tidak dipakai frontend */
    },
  };

  // API bantu untuk bundle (auto-restore & logout).
  window.__ravaaSession = sessionInfo;
  window.__ravaaGetToken = getToken;
  window.__ravaaRawToken = rawToken;
  window.__ravaaClearToken = clearToken;
  window.__ravaaLogout = logout;
  window.__ravaaMarkActivity = markActivity;
  window.__ravaaGetTab = function () {
    return storageGet(TAB_KEY) || "";
  };
  window.__ravaaSetTab = function (tab) {
    if (tab) storageSet(TAB_KEY, tab);
  };

  startIdleWatch();
  console.log("[shim] Wails runtime palsu siap (mode web - Ravaa Creative).");
})();
