# Regulatory sources

Both documents were read on official Government of India sites on 24 Dec 2026, page by page as images,
because the text layer of the 2026 PDF drops digits (including the notification and sub-rule numbers).

| Instrument | Official file | SHA-256 | Size |
|---|---|---|---|
| **Consumer Protection (E-Commerce) (Amendment) Rules, 2026**, G.S.R. 789(E), 9 Sep 2026. Gazette of India, Extraordinary, Part II, Section 3(i), No. 721, CG-DL-E-10092026-276125. In force 1 Jan 2027 | https://egazette.gov.in/WriteReadData/2026/276125.pdf | `78b0b8de1b6c0e9c8b9c639e4b2bc17ec65abcb807b34690529129e2a3014ab3` | 1,428,970 bytes |
| **Guidelines for Prevention and Regulation of Dark Patterns, 2023**, F. No. CCPA-1/1/2023-CCPA-(Reg), 30 Nov 2023. Gazette of India, Extraordinary, Part III, Section 4, CG-DL-E-30112023-250339 | https://ccpa.doca.gov.in/guidelines.php (link "The Guidelines for Prevention and Regulation of Dark Patterns, 2023") | `5961a07f1bc0778ee362165b262cd29cd99291ac76bd8b79bb2fa2bd50aa0472` | 1,504,461 bytes |

The PDFs are not stored here; compare a fresh download with the hash (`shasum -a 256 <file>`).

## What was checked
| Statement in the project | Official text | Result |
|---|---|---|
| Rule 4(11)(c): no manipulating search results | Inserted by rule 3(b) | Confirmed |
| Rule 4(12): sponsored listings identified | Inserted by rule 3(c) | Confirmed |
| Rule 4(13): prior price shown with the reduced price | Inserted by rule 3(c). "Prior price" is the lowest price "thirty days prior to the announcement" | Confirmed. **"In the 30 days before" is our reading**; findings now say so |
| Rule 4(15): follow the 2023 Guidelines, yearly self-audit, certificate displayed | Inserted by rule 3(c) | Confirmed. No audit method is given |
| Rule 5(7): no bundled fees for unrelated services, loyalty programmes excepted | Inserted by rule 4(b) | Confirmed |
| In force from 1 Jan 2027 | Rule 1(2) | Confirmed. Findings now state the date |
| Annexure 1 numbers: false urgency (1), basket sneaking (2), confirm shaming (3), forced action (4), subscription trap (5), drip pricing (8) | Annexure 1 | Confirmed; findings now cite the number |
| "Cancelling is expected to be about as easy as signing up" | Not in the Guidelines, which speak of a complex and lengthy process or a hidden option | **Was wrong; corrected** |

Annexure 1 itself says its practices and illustrations are guidance only, not a binding interpretation. That
supports the wording "pattern observed, needs review".

Rules: only official publications (egazette.gov.in, consumeraffairs.gov.in / .nic.in, doca.gov.in) count as primary
sources. Secondary reproductions are not cited as sources.
