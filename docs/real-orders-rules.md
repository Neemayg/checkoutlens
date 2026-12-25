# Rules for checking a real order

**Status: approved by the owner on 24 Dec 2026, the typed-in bill form first.** The form is built: you paste or type a bill
on the "Check a bill" page. The Chrome button described below is built, in
`extension/`, and tested on the demo shop only. **It has not been used on any real shop.** Hard rules 1 to 7 in
`docs/scope-and-ethics.md` stay.

## What the Chrome button is
A small Chrome extension for the owner's own use. You shop as usual, in your own browser. On the product page, the
cart and the final bill you press one button, "Check this page". CheckoutLens compares the three and shows the same
result page the demo shops have.

## What it may do
1. Read **one page, once, when you press the button**. No reading in the background and no list of allowed
   sites. Chrome's `activeTab` permission works this way: access starts with the click and ends when you leave the page.
2. Read prices, fee names, item names, tick-boxes, button wording and countdowns that are visible on that page.
3. Send that to CheckoutLens **on your own computer** (`127.0.0.1`) and nowhere else.

## What it must never do
1. Click, type, scroll, open pages, add to the cart, order or pay.
2. Read what is typed into any field, or any password, OTP, card, UPI, cookie or sign-in token.
3. Run on a payment page. If a page has card, UPI, CVV or OTP fields, it refuses and says why.
4. Get past a sign-in, CAPTCHA or block.
5. Send anything to us, to a server or to an AI service.
6. Collect many products or prices, or save copies of a shop's pages.

## What is kept
| Data | Kept? | For how long |
|---|---|---|
| Item names, prices, fee names, totals | Yes, on your computer | 30 days, or until you delete the check |
| Names, phone numbers, addresses | Removed before saving. A name standing alone can be missed (DET-12) | Not kept on purpose |
| Picture of the page | **Off.** You would switch it on for each check | 30 days |
| Web address | Shop name only, no path or search terms | 30 days |
| Findings | Yes | Until you delete the check |

A "Delete this check" button removes everything at once.

## Before it is used on any shop
- **Read that shop's terms.** Amazon's US and UK terms restrict robots and data-extraction tools. Amazon.in's page
  does not allow automated reading, so it was not checked here; the owner has to open it. Reading one page you are
  already looking at is different from scraping, but the shop's terms decide, and this is not legal advice.
- **If the terms don't allow it, don't use the extension there.** Instead, type the first price, the bill lines and the
  total into a form. That touches no shop at all, and gives the bill check but not the timer or wording checks.
- Each shop used is written down with the date its terms were read.
- Nothing about a named company is published from these checks.

## Privacy law
The DPDP Rules were notified in November 2025. The rules on notice and consent start 18 months later, in May 2027.
While the tool runs only on the owner's computer for his own orders, nobody else's data is collected. **Giving it to other
people, or storing their checks on a server, needs a fresh review first.**

## How we know it follows these rules
`api/tests/test_extension.py` drives it in a real browser on the demo shop: it sends nothing except to `127.0.0.1`; field values never leave the page;
it refuses a payment page; it changes nothing on the page; and a check made by hand finds the same things as the
automatic one.

## Decisions
1. These rules: approved, 24 Dec 2026.
2. Form or extension first: the form. It is smaller, works with every shop including phone apps, and raises no question
   about shops' terms. The extension then adds the other checks.
3. **Still open, for the owner:** which shop to read the terms of first, before the extension is used anywhere.
