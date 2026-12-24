# VEP evaluation report

**Status: not yet run.** No numbers are published until the harness has actually been run.

To produce this report:

```bash
make serve-model            # in another shell; set VEP_MODEL_URL in .env
make seed && make eval      # in-process transport; or start `make serve` and set VEP_MCP_URL
```

The harness runs every scenario in `evals/dataset/` (124 scenarios, 7 categories) k=5 times
for both the baseline agent and the VEP agent, then regenerates this file with 95% confidence
intervals (Wilson for rates, bootstrap for means).
