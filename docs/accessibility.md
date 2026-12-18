# Accessibility

Scope: the no-build dashboard served by the API. Status: automated checks pass in CI; **a manual
screen-reader pass has not been done**, so this is not a claim of conformance with any standard.

## Automated (`api/tests/test_p13_a11y.py`, runs in CI)
- Every page has a language, a title, one `main` landmark, labelled form controls and named buttons.
- A "Skip to main content" link is the first focusable element.
- Text and control contrast meet the 4.5:1 ratio in the rendered styles.
- Every interactive element is reachable by keyboard in a sensible order and shows a visible focus ring.
- The evidence drawer takes focus when opened, closes on Escape and on its Close button, and returns
  focus to the control that opened it (this test found a real defect, now fixed).
- Status changes are announced through an `aria-live` region; animations respect `prefers-reduced-motion`.
- Layout does not overflow at 390 px (`test_p7_ui.py`).

## Manual, still open
- Screen-reader pass (NVDA or VoiceOver) through sign-in, audit list, report, drawer, review form.
- Zoom to 200% and 400% on a real device; high-contrast mode; touch target sizes.
- Plain-language review of finding wording by someone who did not write it.
