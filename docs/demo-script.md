# Demo script (about 5 minutes)

Use PatternLab only. Say at the start that it is a fictional store built for testing, and that no real website is audited.

1. **Start the stack** with `bash scripts/demo.sh`. Open `http://127.0.0.1:8080/`, skip or play the opening, and sign in with the setup key (`bash scripts/demo.sh token`).
2. **Check a shop.** Keep "A fee that shows up late" selected and press "Check this shop". The page follows the real run: product page, cart, address, final bill, on a computer and then a phone screen.
3. **The result.** Read the headline aloud. Point at the bill: the late fee is marked, and "First shown" says where it first appeared. Say that the lines were added up and match the total.
4. **The proof.** Open the last page picture. The fee is marked on the page itself, and the name and address are blacked out.
5. **An honest shop.** Check "A countdown that really runs out". The result says nothing unexpected turned up. Not raising a false alarm matters as much as finding the trick.
6. **Technical record and review.** Open it from the bottom of a result. Show the finding's wording, "observed — needs review", its evidence with the SHA-256, and record a review. Say what the finding does *not* claim: it is not a legal conclusion.
7. **No address box.** Say why: only demo shops can be checked today, by design.
8. **How accurate is it?** Lead with the wording from real shops, which nobody here had read. Say plainly that the demo-shop result only shows that nothing is broken, and that accuracy on real shops has not been measured.
9. **Safety close.** Mention the egress proxy allow-list, the blocked order and payment requests, and that third-party targets are disabled.

Keep the "Limitations" section of the README open on a second screen for questions.
