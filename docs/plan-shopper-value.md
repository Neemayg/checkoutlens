# Plan: make CheckoutLens worth opening

Written 25 Dec 2026. **Step 1 was approved from sample screens and is built; steps 2 to 5 are proposed, not approved.** Research first, then the plan it leads to.

## The answer in short
Checking one bill after paying helps little: the money is gone, and the shop already lists its fees.
CheckoutLens helps in three moments:
1. **Before paying**, while you can still change the cart, untick something or use another app.
2. **When something is wrong**: the sum doesn't add up, or there is an item you didn't choose.
3. **Over many bills**, when small fees become a monthly number.

So pasting should be the fallback, not the front door.

## What the research found
"Checked" means the page was opened a second time by a separate checker. The rest was read once, or
seen only as a search summary where noted.

| Finding | Source | Confidence |
|---|---|---|
| Handling charges reported in Nov to Dec 2026: Zepto ₹13, Blinkit ₹13, Instamart ₹13.68 with GST. They vary by place and basket | [1] | Checked; one secondary site |
| Food delivery platform fee, March 2026: Swiggy ₹17.58 with GST, Zomato ₹14.90 before GST | [2] | Checked |
| 60% say fees push quick-commerce bills above what they expected, often or very often | [3] | Checked; self-reported, recruitment not described |
| Choosing a platform: 71% name best price or value, 43% name low or no extra charges (more than one answer allowed) | [3] | Checked |
| Average loss is estimated at ₹78 to ₹87 a month. 81% say they can spot these tricks, 85% were still misled | [4] | Checked; one firm, 2,590 people |
| The consumer authority fined Zepto ₹7 lakh over handling and membership charges added during purchase | [5] | Checked; press report |
| People shown fees only at the end spent about 21% more (US ticket site) | [6] | Search summary only |
| A 15-person study of warnings raised awareness, but was not designed to show changed buying | [7] | Read in part |
| Flipkart's terms bar robots or any "other automatic device" from copying content | [8] | Checked |
| Skippable tutorials are often skipped and don't improve performance; help at the right moment is better | [9] | Read once |

**How the platforms think** (our reading, from press reports): each delivery costs a lot to serve, so
they earn a small fixed fee on every order and nudge people towards bigger baskets with free-delivery
limits, small-cart fees and memberships. The useful question for a shopper is therefore not only
"what was added?" but "is it worth adding ₹60 of things to avoid a ₹30 fee?"

**Against the idea:** many people accept ₹15 to ₹40 for doorstep delivery, order numbers keep growing,
and one fee is small. We found no proof that a tool like this changes what people pay. Never claim
"saves you money" without our own evidence.

**Not found:** how much shopping happens in phone apps compared with websites, for any named shop.
Quick commerce is described as app-first, so a desktop Chrome button probably misses much of it.
The terms of Zepto, Blinkit, Swiggy, Zomato and Amazon.in could not be read and need a person to read them.

## The plan

### Step 1. A new look, shown before it is built
- Sample screens of the landing page, sign-in page and dark theme, to approve first.
- Built: near-black dark theme (the all-red one in the samples was too light), shop-sign headlines, a
  colour for each tab, bills that explain themselves where you point, and controls that all respond.
- Dark theme as first proposed: drop the blue. Proposed: the deep red cloth cover of an Indian account book, cream text,
  yellow marking. Errors then need their own icon and wording, not only red.
- Landing: one live bill you can poke. Hover or tap a charge to see what it is; switch between a
  grocery, food and ticket bill. Shorter opening, page usable at once.
- Sign-in: less on the page, more life; setup help folded away.

### Step 2. Bring a screenshot
- Drop, paste or choose a picture of the bill. It is read on your own computer and never uploaded elsewhere.
- Always show the amounts to confirm: text readers can mistake ₹ for a digit.
- Needs a text reader added to the project, and a test with made-up screenshots.
- Sending from a phone straight to CheckoutLens needs it hosted online. That is a separate decision.

### Step 3. A result that says what to do
- "Cart said ₹239, you pay ₹288. ₹49 added", split into goods, charges and extras you can remove.
- One suggestion at most, such as untick this, or adding ₹X to avoid a ₹Y fee is or isn't worth it.
- Compare two bills for the same basket, both supplied by the shopper. No price scraping.
- A complaint draft to copy, for the shop or the National Consumer Helpline (1915). It says "added
  after the first price", never "illegal", and is never sent for you.

### Step 4. Tabs with a purpose
- **Check a bill:** opens on a worked example, with short tips beside each step in place of a forced tour.
- **Past checks:** what fees cost you this month, by shop. Bills are deleted after 30 days, so a longer
  history needs a privacy decision.
- **Demo shops:** become "Learn the tricks": see one trick, spot it yourself, then watch the check find it.
- **Accuracy:** real shop messages you can try, beside what we got wrong.
- **Admin:** who has access, usage, problems to fix, health. Never people's bills.

### Step 5. Try it with 5 to 10 real shoppers
Do they finish? Do they learn something new? Do they come back with a second bill? This is the only
step that can show whether the idea works.

**Not planned:** warnings that pop up on every shop page, reading anyone's email, a WhatsApp bot, live
price scraping, or affiliate income.

## Sources
1. https://lapaasvoice.com/indias-quick-commerce-price-war-cools-as-delivery-fees-rise (23 Dec 2026)
2. https://www.businesstoday.in/technology/story/swiggy-hikes-platform-fee-to-rs-1758-per-order-follows-zomatos-recent-increase-522031-2026-03-24
3. https://outlookmoney.com/personal-finance/localcircles-study-quick-commerce-fees-can-quietly-stretch-festive-budgets (27 Oct 2026)
4. https://www.businesstoday.in/amp/india/story/dark-patterns-cost-indians-up-to-rs28000-cr-a-year-88-of-online-buyers-affected-report-535812-2026-06-09
5. https://www.outlookbusiness.com/corporate/ccpa-fines-9-digital-platforms-including-zepto-indigo-over-dark-patterns (5 Aug 2026)
6. https://newsroom.haas.berkeley.edu/research/buyer-beware-massive-experiment-shows-why-ticket-sellers-hit-you-with-hidden-fees-drip-pricing/ (2021)
7. https://arxiv.org/html/2310.17846v2 (Dark Pita, CSCW 2024)
8. https://www.flipkart.com/pages/terms (undated)
9. https://www.nngroup.com/articles/onboarding-tutorials/ (2023)
