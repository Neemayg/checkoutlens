# Chromium's own sandbox (review finding SEC-03, change B)

**Status: on in the Compose stack, verified in CI on `f22881e` (docker-stack job).**

## How it works
- `CL_CHROMIUM_SANDBOX=1` makes `docker/browser/serve.js` start Chromium with its sandbox. If the
  sandbox cannot start, the browser server does not start. There is no unsandboxed fallback.
- The sandbox needs user namespaces, which Docker's default seccomp profile denies. The `browser`
  service uses `docker/browser/seccomp_profile.json` instead.
- That profile is Playwright's published one for our pinned version (tag `v1.64.1`, kept unmodified
  as `seccomp_playwright_v1.64.1.json`), with two changes made by `scripts/make_browser_seccomp.py`:
  - `chroot` is allowed. The published rule needs a container capability that ours drops. Chromium
    calls it inside its own user namespace; the kernel still refuses it to a process without the
    capability there.
  - `io_uring_*` is removed, as in Docker's current default profile.
  A test rebuilds the file and fails on any other difference.
- The container keeps every other limit: no capabilities, `no-new-privileges`, read-only root,
  process, memory and CPU limits, internal networks only, and egress only through the proxy.

## What the check looks at
`scripts/stack_isolation.sh` inspects the running processes, not only the setting: no process may
carry `--no-sandbox`, and the process that renders a page must be in its own process-ID namespace with
more seccomp filters than the container gave it.

## Trade-off and limits
- Allowing user namespaces exposes more of the host kernel to code inside the container. It is the
  price of putting Chromium's sandbox between a hostile page and the container.
- A host that forbids unprivileged user namespaces cannot run the browser service as configured.
- Checked on GitHub's Linux runners (amd64) and on the owner's Apple silicon Mac (arm64, Docker 29.5.2 with an
  Ubuntu 6.8 kernel). Docker Desktop's own kernel is not confirmed. To test a machine:
  `bash scripts/check_browser_sandbox.sh`.
- PatternLab-only test runs outside the stack (local tests, docker-g3) start Chromium their own way
  and do not use this profile.
