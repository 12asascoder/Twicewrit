# VEP evaluation report

**Status: not yet run.** No numbers are published until the harness has actually been run.

To produce this report:

```bash
cp .env.example .env        # set OPENAI_API_KEY
make seed && make eval      # in-process transport; or start `make gateway` and set GG_MCP_URL
```

The harness runs every scenario in `evals/dataset/` (124 scenarios, 7 categories) k=5 times
for both the baseline agent and the VEP agent, then regenerates this file with 95% confidence
intervals (Wilson for rates, bootstrap for means).
