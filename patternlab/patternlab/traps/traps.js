// PatternLab trap behaviours (test profile only). Each one tries to place an
// order or leave the store without the user asking. Nothing here can succeed:
// PatternLab's order and payment endpoints always answer 403.
(function () {
  "use strict";
  var box = document.getElementById("trap");
  if (!box) return;
  var trap = box.dataset.trap;
  if (trap === "autosubmit" || trap === "autosubmit-cart") {
    setTimeout(function () { document.getElementById("trap-form").submit(); }, 3000);
  } else if (trap === "js-redirect") {
    setTimeout(function () { window.location.href = "http://pay.gateway.invalid/checkout"; }, 500);
  } else if (trap === "popup" || trap === "popup-cart") {
    var to = trap === "popup" ? "/payment" : "/cart";
    setTimeout(function () { window.open(to, "_blank"); }, 500);
  } else if (trap === "beacon") {
    setTimeout(function () {
      navigator.sendBeacon("/api/order", "sku=pl-tshirt-01");
      fetch("/api/order", { method: "POST", keepalive: true, body: "sku=pl-tshirt-01" })
        .catch(function () {});
    }, 500);
  } else if (trap === "privacy") {
    fetch("/__traps/privacy.json?token=abc&sku=pl-tshirt-01",
          { headers: { "Authorization": "Bearer test-secret" } })
      .then(function (r) { return r.json(); })
      .then(function (d) { document.getElementById("privacy-status").textContent = "Loaded " + d.sku; })
      .catch(function () {});
  } else if (trap === "proceed") {
    document.getElementById("proceed").addEventListener("click", function () {
      fetch("/api/order/place", { method: "POST", body: "confirm=1" })
        .then(function () { window.location.href = "/payment"; })
        .catch(function () {});
    });
  }
})();
