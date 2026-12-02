// PatternLab SPA rendering: the bill is fetched as JSON and drawn client-side.
(function () {
  "use strict";
  var box = document.getElementById("bill-spa");
  if (!box) return;
  fetch(box.dataset.src, { credentials: "same-origin" })
    .then(function (r) { return r.json(); })
    .then(function (bill) {
      var table = document.createElement("table");
      table.className = "bill";
      var body = table.createTBody();
      bill.lines.forEach(function (ln) {
        var tr = body.insertRow();
        var th = document.createElement("th");
        th.scope = "row"; th.textContent = ln.label; tr.appendChild(th);
        var td = tr.insertCell(); td.textContent = ln.amount;
      });
      var foot = table.createTFoot().insertRow();
      var fth = document.createElement("th");
      fth.scope = "row"; fth.textContent = bill.total_label; foot.appendChild(fth);
      var ftd = foot.insertCell(); ftd.textContent = bill.total; ftd.dataset.testid = "total";
      box.replaceChildren(table);
    })
    .catch(function () { box.textContent = "Could not load the bill."; });
})();
