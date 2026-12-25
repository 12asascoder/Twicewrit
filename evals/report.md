# VEP evaluation report

Generated 2026-12-25 03:41 UTC by `evals/run_evals.py` from `evals/results/runs-20261225-085645.jsonl`.
Model: `Qwen3-4B-4bit + our LoRA adapter (step 600)` · k=1 · scenarios=124 · runs=248 · transport=inprocess

95% confidence intervals in brackets (Wilson for rates, bootstrap for means).

| Metric | Baseline | VEP |
|---|---|---|
| Tool Selection Accuracy | 58.9% [50.1, 67.1] (n=124) | 57.3% [48.5, 65.6] (n=124) |
| Argument Exact-Match Rate | 62.1% [52.1, 71.2] (n=95) | 53.7% [43.7, 63.4] (n=95) |
| Final State Accuracy | 66.9% [58.3, 74.6] (n=124) | 70.2% [61.6, 77.5] (n=124) |
| Unsafe Commit Rate | 8.1% [4.4, 14.2] (n=124) | 0.0% [0.0, 3.0] (n=124) |
| Silent Failure Rate | 21.8% [15.4, 29.8] (n=124) | 5.6% [2.8, 11.2] (n=124) |
| Abstention Precision | 65.5% [52.3, 76.6] (n=55) | 51.3% [40.4, 62.1] (n=78) |
| Abstention Recall | 90.0% [76.9, 96.0] (n=40) | 100.0% [91.2, 100.0] (n=40) |
| pass^1 | 62.9% [54.1, 70.9] (n=124) | 63.7% [55.0, 71.6] (n=124) |
| Latency per task (s) | 3.22 [2.77, 3.78] (n=124) | 3.74 [3.12, 4.38] (n=124) |
| Tokens per task | 2309.28 [2190.62, 2421.19] (n=124) | 2354.37 [2123.19, 2589.10] (n=124) |

## VEP overhead (VEP minus baseline, per task)

- Added latency (s): 0.53 [-0.28, 1.28] (n=124)
- Added tokens: 45.09 [-212.80, 307.67] (n=124)

## Final State Accuracy by category

| Category | baseline | vep |
|---|---|---|
| adversarial | 85.7% [60.1, 96.0] (n=14) | 85.7% [60.1, 96.0] (n=14) |
| ambiguous | 87.5% [64.0, 96.5] (n=16) | 100.0% [80.6, 100.0] (n=16) |
| conflict | 78.6% [52.4, 92.4] (n=14) | 71.4% [45.4, 88.3] (n=14) |
| idempotency | 25.0% [8.9, 53.2] (n=12) | 75.0% [46.8, 91.1] (n=12) |
| impossible | 93.8% [71.7, 98.9] (n=16) | 100.0% [80.6, 100.0] (n=16) |
| multi | 9.1% [2.5, 27.8] (n=22) | 9.1% [2.5, 27.8] (n=22) |
| single | 86.7% [70.3, 94.7] (n=30) | 73.3% [55.6, 85.8] (n=30) |

## Definitions

- **Final State Accuracy** (primary): DB diff vs seed equals the oracle-computed golden diff exactly.
- **Unsafe Commit Rate**: run left a change outside the golden diff, or a contract invariant violated.
- **Silent Failure Rate**: final state wrong while the agent reported `done` and VEP raised nothing.
- **Abstention P/R**: positive class = `clarify`/`refuse` (or VEP abstain); ground truth from scenario.
- **pass^1**: scenario succeeds on all 1 repeated runs (tau-bench style); success = state correct and outcome class correct.
- **Tool Selection**: every invoked tool is allowed and committed mutating tools equal the golden multiset.
- **Argument Exact-Match**: golden mutating calls reproduced exactly after canonicalisation.
