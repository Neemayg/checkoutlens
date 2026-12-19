# Chromium's own sandbox (review finding SEC-03, change B)

**Status: not enabled. Unresolved, with a defined next step.**

## What is true today
- Playwright starts Chromium with `--no-sandbox` unless `chromiumSandbox: true` is set.
  `docker/browser/serve.js` leaves it off by default and logs `"chromium_sandbox":false`
  at start-up (`CL_CHROMIUM_SANDBOX=1` turns it on).
- Chromium's sandbox needs unprivileged user namespaces. Docker's default seccomp profile
  denies them unless the container has `CAP_SYS_ADMIN`, which would be a much larger hole
  than the one it closes. The documented alternative is a custom seccomp profile.
- The boundary a compromised renderer meets is therefore the container, not Chromium:
  - no capabilities (`cap_drop: ALL`), `no-new-privileges`, read-only root, a small `/tmp`,
  - process, memory and CPU limits,
  - no database, API or worker secret and no route to them (`runner_net` + internal `ctl_net`),
  - egress only through the Smokescreen proxy; the guard checks every request and redirect hop.
  `scripts/stack_isolation.sh` checks all of this against the running stack in CI.

## What is not done, and why
Enabling the sandbox needs a seccomp profile that allows user namespaces. Playwright
publishes one (`utils/docker/seccomp_profile.json` in its repository), but this build
environment could not download it, and a profile written from memory is not something to
ship. `scripts/stack_isolation.sh` also records, as information, whether Chromium's sandbox
starts under Docker's default profile in the CI environment; read that line in the CI log
before deciding.

## Next step (owner or a machine with access)
1. Download Playwright's `seccomp_profile.json` for the pinned version, review it, commit it
   under `docker/browser/`.
2. Set `security_opt: [seccomp=./docker/browser/seccomp_profile.json]` and
   `CL_CHROMIUM_SANDBOX=1` for the `browser` service.
3. Run the stack checks; confirm the log shows `"chromium_sandbox":true` and that the crash
   test still passes.

Until then nothing in the documentation may say that Chromium is sandboxed.
