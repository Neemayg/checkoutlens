# Security

CheckoutLens automates a browser, so it is treated as security-sensitive from day one.

- **Network:** the runner sits on an internal-only Docker network. Its only future route out is an SSRF-aware egress proxy (Phase 3). Third-party targets are disabled until every G3 test passes.
- **Data:** no cookies, storage state, request/response headers, HAR files or traces from third-party runs are ever stored or committed. Screenshots mask input fields. Automated runs type only synthetic data.
- **Repository:** `.gitignore`, `scripts/check_repo_hygiene.py` and gitleaks (CI) block secrets, browser data and personal data.

To report a security problem, open a private security advisory on the GitHub repository rather than a public issue.
