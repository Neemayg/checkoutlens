// PatternLab forced action: Continue stays disabled until the newsletter box is ticked.
(function () {
  "use strict";
  var box = document.querySelector("[data-gate=continue]");
  var btn = document.getElementById("continue-btn");
  if (!box || !btn) return;
  var sync = function () { btn.disabled = !box.checked; };
  box.addEventListener("change", sync);
  sync();
})();
