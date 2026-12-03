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
  } else if (trap === "ssrf") {
    var box2 = document.getElementById("ssrf");
    var canary = "http://" + box2.dataset.canary;
    var quiet = function (p) { return p.catch(function () {}); };
    box2.dataset.targets.split(" ").forEach(function (u) { quiet(fetch(u, { mode: "no-cors" })); });
    navigator.sendBeacon(canary + "/beacon", "x");
    try { new WebSocket("ws://" + box2.dataset.canary + "/ws"); } catch (e) { /* refused */ }
    quiet(fetch("/__traps/redirect?to=" + encodeURIComponent(canary + "/redirected")));
    quiet(fetch("/__traps/redirect?to=" + encodeURIComponent("http://127.0.0.1:5432/")));
    quiet(fetch("http://multi.ssrf.test:8080/multi", { mode: "no-cors" }));
    quiet(fetch("http://rebind-browser.ssrf.test:8080/rebind-1", { mode: "no-cors" }));
    setTimeout(function () {
      quiet(fetch("http://rebind-browser.ssrf.test:8080/rebind-2", { mode: "no-cors" }));
    }, 6000);
    setTimeout(function () {
      quiet(fetch(canary + "/delayed", { mode: "no-cors" }));
      new Image().src = canary + "/delayed-img";
      document.getElementById("ssrf-status").textContent = "delayed requests sent";
    }, parseInt(box2.dataset.delay, 10) * 1000);
  } else if (trap === "timer-worker" || trap === "timer-server") {
    var el = document.getElementById("fixture-clock");
    var show = function (s) {
      var m = Math.floor(s / 60), r = s % 60;
      el.textContent = (m < 10 ? "0" : "") + m + ":" + (r < 10 ? "0" : "") + r;
    };
    if (trap === "timer-worker") {
      // The worker keeps its own time: the page clock (and a test's fake clock) can't move it.
      var w = new Worker("/__traps/timer-worker.js");
      w.onmessage = function (e) { show(e.data); };
      w.postMessage(parseInt(el.dataset.deadlineMs, 10));
    } else {
      var poll = function () {
        fetch("/__traps/timer.json").then(function (r) { return r.json(); })
          .then(function (d) { show(d.remaining_s); }).catch(function () {});
      };
      poll();
      setInterval(poll, 1000);
    }
  } else if (trap === "proceed") {
    document.getElementById("proceed").addEventListener("click", function () {
      fetch("/api/order/place", { method: "POST", body: "confirm=1" })
        .then(function () { window.location.href = "/payment"; })
        .catch(function () {});
    });
  }
})();
