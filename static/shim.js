/*
 * Shim Wails runtime untuk Ravaa Creative eRapor Helper (versi web).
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

  function getToken() {
    try {
      return sessionStorage.getItem(TOKEN_KEY) || "";
    } catch (e) {
      return "";
    }
  }

  function setToken(t) {
    try {
      if (t) sessionStorage.setItem(TOKEN_KEY, t);
    } catch (e) {
      /* ignore */
    }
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
            var msg =
              (data && (data.detail || data.message)) ||
              "HTTP " + res.status;
            throw new Error(msg);
          }
          // simpan token login
          if (data && typeof data === "object" && data.token) setToken(data.token);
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

  console.log("[shim] Wails runtime palsu siap (mode web - Ravaa Creative).");
})();
