/*
 * Ravaa eRapor Helper — UI-only enhancements.
 *
 * This file never touches business logic. It only adds small conveniences on
 * top of the prebuilt application bundle:
 *   - dashboard quick actions
 *   - "Reset Filter" for the Pembelajaran tab
 *   - accessible tab state / keyboard support
 *
 * Loaded after the DOM so every element already exists.
 */
(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  function clickTab(tab) {
    var btn = document.querySelector('#v-pills-tab button[data-tab="' + tab + '"]');
    if (btn) btn.click();
  }

  // ---------------------------------------------------------------- quick actions
  document.querySelectorAll("[data-go-tab]").forEach(function (el) {
    el.addEventListener("click", function () {
      var tab = el.getAttribute("data-go-tab");
      if (!tab) return;

      var status = el.getAttribute("data-filter-status");
      if (status) {
        var kelas = $("filterKelasMurid");
        var search = $("searchMurid");
        var filter = $("filterStatusMurid");
        if (kelas) kelas.value = "";
        if (search) search.value = "";
        if (filter) filter.value = status;
      }

      clickTab(tab);
      var target = document.getElementById("pane-" + tab);
      if (target) {
        window.setTimeout(function () {
          target.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 40);
      }
    });
  });

  // ---------------------------------------------------------------- pembelajaran reset
  var resetPem = $("btnResetFilterPem");
  if (resetPem) {
    resetPem.addEventListener("click", function () {
      var mapel = $("filterMapel");
      var kelas = $("filterKelas");
      var search = $("searchPem");

      if (mapel) mapel.value = "";
      if (kelas) kelas.value = "";
      if (search) search.value = "";

      // The bundle listens to `change` on filterMapel and re-renders the table.
      if (mapel) {
        mapel.dispatchEvent(new Event("change", { bubbles: true }));
      } else if (kelas) {
        kelas.dispatchEvent(new Event("change", { bubbles: true }));
      }

      if (search) search.focus();
    });
  }

  // ---------------------------------------------------------------- tab accessibility
  var tablist = $("v-pills-tab");
  if (tablist) {
    var syncTabState = function () {
      tablist.querySelectorAll("button[data-tab]").forEach(function (btn) {
        var active = btn.classList.contains("active");
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.setAttribute("tabindex", active ? "0" : "-1");
        if (active && btn.scrollIntoView) {
          btn.scrollIntoView({ block: "nearest", inline: "nearest" });
        }
      });
    };

    tablist.addEventListener("click", function () {
      window.setTimeout(syncTabState, 0);
    });

    tablist.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "ArrowRight" && e.key !== "ArrowLeft") {
        return;
      }
      var items = Array.prototype.slice.call(tablist.querySelectorAll("button[data-tab]"));
      var current = items.indexOf(document.activeElement);
      if (current < 0) return;
      e.preventDefault();
      var forward = e.key === "ArrowDown" || e.key === "ArrowRight";
      var next = forward ? (current + 1) % items.length : (current - 1 + items.length) % items.length;
      items[next].focus();
      items[next].click();
    });

    syncTabState();
  }

  // ---------------------------------------------------------------- password toggle keyboard
  var toggle = $("togglePassword");
  if (toggle) {
    toggle.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle.click();
      }
    });
  }
})();
