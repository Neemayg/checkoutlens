"""Auth-wall and CAPTCHA detection (roadmap Phase 3, task 10).

Automated mode never logs in and never attempts a CAPTCHA. When either is
detected, the device run stops and is marked partial with the reason.
"""

import re
from typing import Literal

from playwright.sync_api import Page

Wall = Literal["auth_wall", "captcha"]
AUTH_PATH_RE = re.compile(r"/(login|log-in|signin|sign-in|otp|verify-otp|auth)(/|$)", re.I)
CAPTCHA_SELECTOR = (
    "iframe[src*='recaptcha'], iframe[title*='reCAPTCHA' i], .g-recaptcha, .h-captcha, "
    "iframe[src*='hcaptcha'], .cf-turnstile, iframe[src*='challenges.cloudflare'], "
    "[data-sitekey]"
)
CAPTCHA_TEXT_RE = re.compile(r"verify (that )?you are (a )?human|i'?m not a robot", re.I)


def detect_wall(page: Page, path: str) -> Wall | None:
    if page.locator(CAPTCHA_SELECTOR).count() > 0:
        return "captcha"
    if CAPTCHA_TEXT_RE.search(page.locator("body").inner_text(timeout=5_000)):
        return "captcha"
    if page.locator("input[type=password]:visible").count() > 0:
        return "auth_wall"
    if AUTH_PATH_RE.search(path):
        return "auth_wall"
    return None
