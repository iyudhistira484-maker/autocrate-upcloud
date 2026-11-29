/* Setel tema sebelum halaman dirender agar tidak ada kedipan (FOUC).
 * Dimuat sebagai berkas terpisah karena CSP memakai `script-src 'self'`
 * tanpa 'unsafe-inline': skrip inline akan diblokir browser.
 * Diletakkan di <head> sebelum stylesheet, tanpa defer.
 */
(function () {
  "use strict";
  try {
    var stored = localStorage.getItem("theme");
    var prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    var theme = stored === "dark" || stored === "light" ? stored : (prefersDark ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {
    /* localStorage bisa diblokir (mode privat); pakai tema terang default */
  }
})();
