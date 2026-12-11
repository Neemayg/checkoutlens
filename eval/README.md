# Evaluation harness (Phase 8)

Runs PatternLab scenarios through the real runner (guard on, desktop and mobile), runs the v1 detectors, and scores every (scenario, device, pattern) case against the scenario's ground-truth manifest.

```
PYTHONPATH=worker:patternlab:eval python -m checkoutlens_eval --split dev --out eval/results [--db]
CHECKOUTLENS_ALLOW_HELDOUT=1 PYTHONPATH=worker:patternlab:eval \
  python -m checkoutlens_eval --split heldout --out eval/results [--db]
```

- Results are reported **per pattern and per split** (dev, held-out, real-world). They are never combined into one number.
- Metrics: TP, FP, FN, TN, precision, recall, F1, false-positive rate and not-evaluated rate. "Uncertain" and "expected not evaluated" cases are counted separately, with a per-family breakdown.
- This package is the only code allowed to load held-out scenarios (`scripts/check_heldout_isolation.py` allowlists `eval/`). The held-out run still needs the environment switch above, set on purpose.
- `--db` stores the summary in `eval_runs`. The dashboard's Evaluation page shows the latest summary per split.

## Recorded results

| Date | Split | File |
|---|---|---|
| 11 Dec 2026 | dev (55 scenarios × 2 devices) | `results/2026-12-11-dev.md` |
| 11 Dec 2026 | held-out (7 × 2), **first run** | `results/2026-12-11-heldout.md` |

What they don't show:
- PatternLab and its manifests were written by the same author as the detectors (roadmap risk U-R6), so even held-out scores are optimistic.
- The held-out set is small, and none of its scenarios has a timer pattern, so held-out timer recall is unmeasured.
- None of this measures accuracy on real websites.
