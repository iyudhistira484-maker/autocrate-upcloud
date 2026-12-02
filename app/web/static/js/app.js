/* Dashboard: perbaikan UX kecil tanpa framework.
 * Prinsip: form tetap berfungsi tanpa JS. Skrip ini hanya menambah
 * tema, salin, dialog konfirmasi, anti klik ganda, dan poll progres.
 */
(function () {
  "use strict";

  // --- Tema -----------------------------------------------------------------
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("theme", theme);
    } catch (e) {
      /* abaikan: localStorage bisa diblokir */
    }
  }

  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-theme-toggle]");
    if (!toggle) return;
    var current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
    var next = document.documentElement.getAttribute("data-theme");
    toggle.setAttribute("aria-label", next === "dark" ? "Pakai tema terang" : "Pakai tema gelap");
  });

  // --- Tampilkan / sembunyikan nilai rahasia --------------------------------
  // Progresif: tanpa JS, kolom tetap `type=password` dan tombol tidak muncul.
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-reveal]");
    if (!button) return;
    var input = document.getElementById(button.getAttribute("data-reveal"));
    if (!input) return;
    var tampil = input.getAttribute("type") === "password";
    input.setAttribute("type", tampil ? "text" : "password");
    button.setAttribute("aria-pressed", tampil ? "true" : "false");
    button.textContent = tampil ? "Sembunyikan" : "Tampilkan";
  });

  // --- Toast ----------------------------------------------------------------
  var toastTimer = null;
  function toast(message) {
    var node = document.getElementById("toast");
    if (!node) return;
    node.textContent = message;
    if (toastTimer) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      node.textContent = "";
    }, 4000);
  }

  // --- Salin nilai ----------------------------------------------------------
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) return;
    var value = button.getAttribute("data-copy") || "";
    function done(ok) {
      button.setAttribute("data-copied", ok ? "true" : "false");
      toast(ok ? "Tersalin" : "Gagal menyalin. Salin manual dari kotak nilai.");
      window.setTimeout(function () {
        button.removeAttribute("data-copied");
      }, 2000);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(value).then(function () {
        done(true);
      }).catch(function () {
        done(false);
      });
      return;
    }
    try {
      var area = document.createElement("textarea");
      area.value = value;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(area);
      done(ok);
    } catch (e) {
      done(false);
    }
  });

  // --- Anti klik ganda pada semua form -------------------------------------
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.hasAttribute("data-no-lock")) return;
    var button = form.querySelector("[data-submit-btn]") || form.querySelector("button[type=submit]");
    if (!button || button.disabled) return;
    var original = button.textContent;
    window.setTimeout(function () {
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      if (button.hasAttribute("data-progress-label")) {
        button.textContent = button.getAttribute("data-progress-label");
      } else {
        button.textContent = "Memproses…";
      }
    }, 0);
    window.setTimeout(function () {
      // Jaga-jaga: bila navigasi gagal, kembalikan tombol.
      button.disabled = false;
      button.removeAttribute("aria-busy");
      button.textContent = original;
    }, 15000);
  });

  // --- Dialog konfirmasi ----------------------------------------------------
  function bindDialog(dialog) {
    var trigger = document.querySelector('[data-dialog-open="' + dialog.id + '"]');
    if (trigger) {
      trigger.addEventListener("click", function () {
        dialog.showModal();
        var cancel = dialog.querySelector("[data-dialog-close]");
        if (cancel) cancel.focus();
      });
    }
    dialog.addEventListener("click", function (event) {
      if (event.target.closest("[data-dialog-close]")) {
        dialog.close();
      }
    });
    dialog.addEventListener("close", function () {
      if (trigger) trigger.focus();
    });
    // Input konfirmasi: tombol submit aktif hanya bila teks sama persis.
    var input = dialog.querySelector("[data-confirm-text]");
    var submit = dialog.querySelector("[data-submit-btn]");
    if (input && submit) {
      var expected = input.getAttribute("data-confirm-text");
      var sync = function () {
        submit.disabled = input.value !== expected;
      };
      input.addEventListener("input", sync);
      sync();
    }
  }

  document.querySelectorAll("dialog.dialog").forEach(bindDialog);

  // --- Filter: kirim otomatis saat select berubah -------------------------
  document.addEventListener("change", function (event) {
    var select = event.target.closest("[data-auto-submit]");
    if (!select) return;
    var form = select.closest("form");
    if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
  });

  // --- Poll status job (halaman progres) -----------------------------------
  var progress = document.querySelector("[data-progress-key]");
  if (progress) {
    var key = progress.getAttribute("data-progress-key");
    var url = progress.getAttribute("data-progress-url");
    var interval = 1000;
    var failures = 0;
    var tick = function () {
      fetch(url, { headers: { "HX-Request": "true" }, credentials: "same-origin" })
        .then(function (response) {
          if (response.status === 401 || response.redirected) {
            window.location.href = "/login";
            return null;
          }
          if (!response.ok) throw new Error("status " + response.status);
          return response.text();
        })
        .then(function (html) {
          if (html === null) return;
          failures = 0;
          progress.innerHTML = html;
          var state = progress.querySelector("[data-job-state]");
          if (state && (state.getAttribute("data-job-state") === "done" || state.getAttribute("data-job-state") === "failed" || state.getAttribute("data-job-state") === "cancelled")) {
            window.clearInterval(timer);
          } else {
            window.setTimeout(tick, interval);
          }
        })
        .catch(function () {
          failures += 1;
          if (failures >= 3) {
            toast("Koneksi ke server terputus. Muat ulang halaman untuk melihat status.");
            return;
          }
          window.setTimeout(tick, interval * 2);
        });
    };
    var timer = window.setTimeout(tick, interval);
  }

  // --- Ringkasan biaya: perbarui saat isian form berubah --------------------
  var estimateForm = document.querySelector("[data-estimate-form]");
  if (estimateForm) {
    var costTarget = estimateForm.querySelector("[data-cost-target]");
    var estimateTimer = null;
    var lastPayload = null;
    var askEstimate = function () {
      if (!costTarget) return;
      var data = new FormData(estimateForm);
      var payload = new URLSearchParams();
      data.forEach(function (value, key) {
        if (typeof value === "string") payload.append(key, value);
      });
      var body = payload.toString();
      if (body === lastPayload) return; // isian tidak berubah, jangan minta ulang
      lastPayload = body;
      costTarget.setAttribute("aria-busy", "true");
      fetch("/servers/estimate", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded", "HX-Request": "true" },
        body: body,
        credentials: "same-origin",
      })
        .then(function (response) {
          if (response.status === 401 || response.redirected) {
            window.location.href = "/login";
            return null;
          }
          if (!response.ok) throw new Error("status " + response.status);
          return response.text();
        })
        .then(function (html) {
          if (html === null) return;
          costTarget.innerHTML = html;
          var fresh = estimateForm.querySelector("[data-cost-target]");
          if (fresh) fresh.setAttribute("aria-busy", "false");
        })
        .catch(function () {
          // Biarkan angka terakhir tetap tampil; jangan mengarang nilai baru.
          if (costTarget) costTarget.setAttribute("aria-busy", "false");
        });
    };
    var scheduleEstimate = function () {
      if (estimateTimer) window.clearTimeout(estimateTimer);
      estimateTimer = window.setTimeout(askEstimate, 350);
    };
    estimateForm.addEventListener("change", scheduleEstimate);
    estimateForm.addEventListener("input", function (event) {
      var field = event.target;
      if (field && (field.name === "storage_size_gb" || field.name === "hostname")) scheduleEstimate();
    });
  }

  // --- Salin semua [data-copy] dapat fokus keyboard ------------------------
  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.setAttribute("type", "button");
  });
})();

/* Pemilih akun: pindah ke URL akun yang dipilih (server-side, tanpa state
   di klien selain navigasi). */
(function () {
  var select = document.querySelector("[data-account-select]");
  if (!select) return;
  select.addEventListener("change", function () {
    if (select.value) window.location.assign(select.value);
  });
})();
