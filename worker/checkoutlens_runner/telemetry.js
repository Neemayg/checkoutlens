// CheckoutLens submit telemetry (architecture §10, L6). Detects only; the
// route guard does the blocking. Reports form submissions and programmatic
// submit()/requestSubmit() calls to the runner, which flags any that happen
// outside an allowlisted click.
(() => {
  const report = (kind, form) => {
    try {
      const action = form && form.getAttribute ? (form.getAttribute("action") || "") : "";
      const method = form && form.getAttribute ? (form.getAttribute("method") || "get") : "";
      window.__clTelemetry({ kind, action, method: method.toUpperCase() });
    } catch (e) { /* the binding may be gone while the page closes */ }
  };
  document.addEventListener("submit", (e) => report("submit_event", e.target), true);
  const proto = HTMLFormElement.prototype;
  const submit = proto.submit;
  proto.submit = function () { report("form_submit_call", this); return submit.apply(this, arguments); };
  const requestSubmit = proto.requestSubmit;
  if (requestSubmit) {
    proto.requestSubmit = function () {
      report("form_request_submit_call", this);
      return requestSubmit.apply(this, arguments);
    };
  }
})();
