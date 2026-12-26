// Hands the pages that were read to CheckoutLens's own page, and forgets them when it says so.
// They are held in Chrome's session storage: in memory, gone when Chrome closes.
const HOME = "http://127.0.0.1:8080";
const KEEP_MS = 3 * 60 * 60 * 1000;

chrome.runtime.onMessage.addListener((ask, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.origin !== HOME) return false;
  if (ask === "hello") { reply({ version: chrome.runtime.getManifest().version }); return false; }
  if (ask === "saved") { chrome.storage.session.remove("trail").then(() => reply({})); return true; }
  if (ask !== "pages") return false;
  chrome.storage.session.get("trail").then(({ trail }) => {
    const fresh = trail && Date.now() - trail.at < KEEP_MS;
    reply(fresh ? { host: trail.host, pages: trail.pages } : { host: "", pages: [] });
  });
  return true;
});
