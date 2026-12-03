// Clock-limit fixture: a countdown computed inside a Web Worker. A page-level
// fake clock does not reach the worker, so tests can't move this timer.
var deadline = 0;
onmessage = function (e) { deadline = e.data; tick(); setInterval(tick, 1000); };
function tick() { postMessage(Math.max(0, Math.floor((deadline - Date.now()) / 1000))); }
