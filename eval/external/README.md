# External wording test (review finding DET-04)

Shop wording collected and labelled by other researchers. Nobody on this project wrote, chose or
edited it. It is separate from PatternLab's scenarios and from both held-out batches.

| Source | Commit | Licence | Used for |
|---|---|---|---|
| Mathur et al. 2019, `aruneshmathur/dark-patterns`, `data/final-dark-patterns/dark-patterns.csv` | `f458f19c` | GPL-3.0 | "Confirmshaming" and "Countdown Timer" texts |
| Yada et al. 2022, `yamanalab/ec-darkpattern`, `dataset/dataset.tsv` | `85ea9df3` | Apache-2.0 | 1,178 texts labelled as not a dark pattern, from the same shops |

The texts are **not** copied into this repository (their licences differ from ours). `fetch.sh` downloads
them at the pinned commits, and the runner refuses files whose SHA-256 differs. Results hold counts and
short row hashes only.

## Rules, fixed before any text was read
- Texts are de-duplicated after collapsing white space. The first byte of each text's SHA-256 splits them:
  even is the **open** half (its misses may be read and learned from), odd is the **closed** half
  (counts only; the runner will not print its texts, and nobody tunes on it).
- *Confirm shaming:* each text becomes the decline link of an offer whose accept button says "Yes, add
  it". The page is loaded in a real browser and read by the normal page script and extractor.
  A hit is an observation about that exact text.
- *Countdown:* each text is put in a paragraph and read the same way. A hit is a remaining time read
  from it. Whether the timer really resets cannot be tested from text.
- *False alarms:* the 1,178 other texts go through both checks. As declines this is a worst case, since
  most would never be a decline option.

## What it does not cover
- Hidden costs, basket sneaking, forced action, discounts and subscriptions: the source describes
  these in notes, not in page wording a detector could read.
- English only, desktop pages, collected in 2018–2019. No Indian shops were selected for.
- The labels are the researchers' judgement of whole texts, some of which contain more than the decline.
