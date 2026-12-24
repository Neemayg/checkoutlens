# Evaluation harness (Phase 8)

Runs PatternLab scenarios through the real runner (guard on, desktop and mobile), runs the detectors (v1 and v2), and scores every (scenario, device, pattern) case against the scenario's ground-truth manifest.

```
PYTHONPATH=worker:patternlab:eval python -m checkoutlens_eval --split dev --out eval/results [--db]
CHECKOUTLENS_ALLOW_HELDOUT=1 PYTHONPATH=worker:patternlab:eval \
  python -m checkoutlens_eval --split heldout --out eval/results [--db]
```

- Results are reported **per pattern and per split** (dev, held-out, real-world). They are never combined into one number.
- Since harness 1.3 a hit must be at the stage, and about the target, that the manifest names. Anything else counts as both a miss and a false alarm. Results also give counts per scenario with a 95% Wilson interval: two devices see the same page, so quote the scenario counts.
- Metrics: TP, FP, FN, TN, precision, recall, F1, false-positive rate and not-evaluated rate. "Uncertain" and "expected not evaluated" cases are counted separately, with a per-family breakdown.
- This package is the only code allowed to load held-out scenarios (`scripts/check_heldout_isolation.py` allowlists `eval/`). The held-out run still needs the environment switch above, set on purpose.
- `--db` stores the summary in `eval_runs`. The dashboard's Evaluation page shows the latest summary per split.

## Recorded results

| Date | Split | File |
|---|---|---|
| 11 Dec 2026 | dev (55 scenarios × 2 devices) | `results/2026-12-11-dev.md` |
| 11 Dec 2026 | held-out (7 × 2), **first run** (v1 patterns only) | `results/2026-12-11-heldout.md` |
| 12 Dec 2026 | dev, detector 2.0.0 (7 patterns) | `results/2026-12-12-dev.md` |
| 12 Dec 2026 | held-out, detector 2.0.0, first run of the four v2 patterns | `results/2026-12-12-heldout.md` |
| 12 Dec 2026 | held-out batch B (12 × 2), detector 2.0.0 | `results/2026-12-12-heldout_b.md` |

A separate test uses shop wording written and labelled by others: `external/README.md`.

The two held-out batches have not been run with detector 2.1.0 or 2.2.0. Their stored results describe 2.0.0, scored by the older rule.

What they don't show:
- PatternLab and its manifests were written by the same author as the detectors (roadmap risk U-R6), so even held-out scores are optimistic.
- The held-out set is small, and none of its scenarios has a timer pattern, so held-out timer recall is unmeasured.
- None of this measures accuracy on real websites.
- The held-out set has no positive case for confirm shaming, discount claim, forced action or subscription trap, so their held-out recall is unmeasured (precision shows only that nothing was falsely flagged). Phase 10 adds harder held-out cases.
- Detector 2.0.0 was developed on the dev split only. The subscription check also needs a cancellation journey, so it runs only for PatternLab scenarios that have a subscription (4 of 55 dev scenarios), and its sign-up baseline is PatternLab's documented one-step sign-up. On any other target it reports "not evaluated".
