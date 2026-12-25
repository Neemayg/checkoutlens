// Runs before the page is drawn, so a dark-theme visitor never sees a white flash.
// The theme is the only thing this site keeps in the browser's storage.
(() => {
  let saved = null;
  try { saved = localStorage.getItem("cl.theme"); } catch { /* storage switched off */ }
  const dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.querySelector("meta[name=theme-color]").content = dark ? "#0d0b0c" : "#ffffff";
})();
