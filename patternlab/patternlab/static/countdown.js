// PatternLab countdown. A restarting timer (data-restart) silently starts a new
// cycle at zero; a fixed timer (no data-restart) ends and says so.
(function () {
  "use strict";
  function fmt(ms) {
    var s = Math.max(0, Math.floor(ms / 1000));
    var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600);
    var m = Math.floor(s % 3600 / 60), r = s % 60;
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return (d ? d + "d " : "") + (d || h ? pad(h) + ":" : "") + pad(m) + ":" + pad(r);
  }
  document.querySelectorAll("[data-deadline]").forEach(function (el) {
    var end = Date.parse(el.dataset.deadline);
    var restart = parseInt(el.dataset.restart || "0", 10) * 1000;
    function tick() {
      var left = end - Date.now();
      if (left <= 0 && restart) { end += restart * Math.ceil((1 - left) / restart); left = end - Date.now(); }
      el.textContent = left <= 0 ? (el.dataset.ended || "00:00") : fmt(left);
    }
    tick();
    setInterval(tick, 1000);
  });
})();
