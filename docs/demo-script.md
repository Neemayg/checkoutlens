# Demo script (about 5 minutes)

Use PatternLab only. Say at the start that it is a fictional store built for testing, and that no real website is audited.

1. **Start the stack** (`docker compose ... up`, see the README) and run `python3 scripts/seed_demo.py`. Open `/ui/` and sign in.
2. **Audit list.** Show the finished audits. Point out that each row says how many findings were *observed* and how many guard events occurred.
3. **A drip-pricing report.** Open it. Show the stage track for desktop and mobile, with the marker where the run stopped (the order summary: nothing is ever submitted). Show the finding's wording: "pattern observed — needs review".
4. **Evidence drawer.** Open a finding's evidence: the crop, the page it came from, its SHA-256. Say what the finding does *not* claim: it is not a legal conclusion.
5. **A not-evaluated result.** Open the timer or subscription case where the evidence was thin. Show that the tool says "not evaluated" with a reason rather than guessing.
6. **Review.** Click "agree observed" on one finding and "needs more evidence" on another. Say that reviews never change findings.
7. **Start a new audit** from the form (scenario list only; there is no URL field, by design).
8. **Evaluation page.** Show dev, held-out batch A and batch B as separate tables. Say plainly that there is no combined score, that held-out recall is unmeasured for some patterns, and that real-world accuracy has not been measured.
9. **Safety close.** Mention the egress proxy allow-list, the blocked order and payment requests, and that third-party targets are disabled.

Keep the "Limitations" section of the README open on a second screen for questions.
