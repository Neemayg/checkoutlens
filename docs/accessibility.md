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
- The landing, sign-in, bill, result, accuracy and admin pages pass the same checks in light and dark, at 1280 and
  390 px, and the opening film can be skipped and is not played for people who ask for less motion (`test_people_ui.py`).

## Manual, still open
- Screen-reader pass (NVDA or VoiceOver) through the landing page, sign-in, a pasted bill, a running check, a result, the page picture, the technical record and the review form.
- Zoom to 200% and 400% on a real device; high-contrast mode; touch target sizes.
- Plain-language review of finding wording by someone who did not write it.

## Manual screen-reader test procedure (owner task; needs a person and a real screen reader)
Setup: start the local stack (`bash scripts/demo.sh`). Open `http://127.0.0.1:8080`. Use NVDA + Firefox/Chrome on Windows,
or VoiceOver + Safari on macOS. Do not use a mouse. Note each step as Pass / Problem + what was announced.

| # | Task | Expected |
|---|---|---|
| 1 | Load the page | Page title read; first Tab stops on "Skip to main content"; Enter moves to main |
| 2 | Sign in with the setup key (`bash scripts/demo.sh token`) | Field announced as "Setup key"; a wrong key gives an announced error, not silence |
| 3 | Navigate landmarks (header, nav, main) | Each is announced; headings go h1 then h2 without gaps |
| 4 | "Watch it shop" and past checks | Each shop and each check's outcome is readable as text, not colour alone |
| 5 | Open a result, then "Technical record and review", then a finding | Finding wording is announced with its confidence and the "needs review" disclaimer |
| 6 | Open the evidence drawer | Focus moves into it; its title is announced; Tab stays reasonable |
| 7 | Close with Escape | Focus returns to the control that opened it |
| 8 | Submit a review | Form fields have names; the result is announced via the live region |
| 9 | Check a shop | Progress and completion are announced without moving focus |
| 10 | "How accurate is it?" page | Tables have headers; numbers read with their labels |
| 11 | Paste a bill, fix a line, check it, then delete it | Each field has a name; the headline and the marked charge are read out; deleting is announced |
| 12 | Zoom to 200% and 400% | No lost content or horizontal scroll at 400% |

Record the screen reader, browser and versions with the results. Any Problem becomes an item in
`claude/status-log.md`.

## Known gaps found so far
None from manual testing, because none has been done. Automated checks cannot judge whether
announcements make sense; that is what this procedure is for.
