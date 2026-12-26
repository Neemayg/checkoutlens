// On CheckoutLens's own page only (see the manifest): passes its questions to the button.
addEventListener("message", (e) => {
  if (e.source !== window || e.origin !== location.origin || !e.data) return;
  const ask = e.data.checkoutlens;
  if (!["hello", "pages", "saved"].includes(ask)) return;
  chrome.runtime.sendMessage(ask).then((answer) => window.postMessage({ button: ask, answer }, location.origin)).catch(() => {});
});
