// Isolated browser container: a Playwright browser server and nothing else.
//
// - Proxy and Chromium flags are set HERE, from this container's own environment, as the
//   defaults for every launch (the same flags as worker/checkoutlens_runner/launch.py).
//   This is NOT a lock: a client holding the token can still ask for a context with another
//   proxy or open a raw CDP session (review SEC-08). The enforced boundary is the network:
//   this container is on internal networks only, and can reach nothing but the egress proxy
//   and PatternLab (checked by scripts/stack_isolation.sh).
// - The control endpoint's path is the credential (CL_BROWSER_TOKEN). The port is never
//   published to the host; only the worker shares a network with this container.
// - This container has no database, API or sign-in secrets and no route to them.
const { chromium } = require(process.env.PW_PKG);

const token = process.env.CL_BROWSER_TOKEN || "";
const proxy = process.env.CL_PROXY_SERVER || "";
if (token.length < 32) { console.error("CL_BROWSER_TOKEN must be at least 32 characters"); process.exit(2); }
if (!proxy) { console.error("CL_PROXY_SERVER must be set: the browser may only use the egress proxy"); process.exit(2); }

const ARGS = [
  "--disable-quic",
  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
  "--webrtc-ip-handling-policy=disable_non_proxied_udp",
  "--disable-background-networking", "--disable-component-update",
  "--disable-domain-reliability", "--no-pings", "--disable-sync",
];

// Chromium's own sandbox needs user namespaces, which Docker's default seccomp profile denies,
// so it needs the profile in docker/browser/seccomp_profile.json. The Compose stack supplies both.
// When it is requested and cannot start, the launch fails; there is no unsandboxed fallback.
const sandbox = process.env.CL_CHROMIUM_SANDBOX === "1";

(async () => {
  const server = await chromium.launchServer({
    chromiumSandbox: sandbox,
    args: ARGS,
    proxy: { server: proxy, bypass: "<-loopback>" },
    host: "0.0.0.0",
    port: Number(process.env.CL_BROWSER_PORT || 3000),
    wsPath: token,
  });
  console.log(JSON.stringify({ event: "browser_server_ready", chromium_sandbox: sandbox }));   // never the endpoint
  const stop = async () => { try { await server.close(); } finally { process.exit(0); } };
  process.on("SIGTERM", stop);
  process.on("SIGINT", stop);
})().catch((e) => { console.error("browser server failed:", String(e && e.message || e).slice(0, 200)); process.exit(1); });
