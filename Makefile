# Graftcode VEP agent. All targets run from the repo root.
PY   ?= .venv/bin/python
TASK ?=
ARGS ?=

.PHONY: setup seed serve gateway serve-model train-data train agent test lint typecheck unit eval fuzz mutmut verify-ledger replay check-secrets demo demo-bug dataset

setup:            ## create .venv, install dependencies, create .env from the template
	python3 -m venv .venv
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -r requirements.txt
	@test -f .env || cp .env.example .env

seed:             ## (re)create data/helpdesk.db with deterministic seed data
	$(PY) -m scripts.seed_data

BASE ?= Qwen/Qwen3-4B

serve:            ## our MCP server -> http://127.0.0.1:8090/mcp
	$(PY) -m backend.server

train-data:       ## verified training examples -> training/data/
	$(PY) -m training.build_data $(ARGS)

train:            ## LoRA on Apple Silicon (pip install -r requirements-train.txt; downloads BASE)
	$(PY) -m mlx_lm lora --model $(BASE) --train --data training/data --adapter-path training/adapters

serve-model:      ## serve the trained model on 127.0.0.1:8095
	$(PY) -m mlx_lm server --model $(BASE) --adapter-path training/adapters --port 8095

gateway:          ## BACKUP: run Graftcode Gateway (gg) -> MCP at http://localhost:$${GG_PORT:-8080}/mcp
	./gateway/run_gateway.sh

agent:            ## interactive agent (VEP mode). One-shot: make agent ARGS='--task "Close T-0009"'
	$(PY) -m agent.main $(ARGS)

lint:
	$(PY) -m ruff check .

typecheck:
	$(PY) -m mypy vep

unit:
	$(PY) -m pytest

test: lint typecheck unit   ## offline: ruff + mypy --strict vep/ + all offline tests

fuzz:             ## heavy hypothesis profile (1500 examples per property)
	HYPOTHESIS_PROFILE=fuzz $(PY) -m pytest tests/test_property_based.py

mutmut:           ## mutation testing of vep/ (target >= 70% killed)
	$(PY) -m mutmut run; $(PY) -m mutmut results

eval:             ## A/B eval, baseline vs VEP. Needs OPENAI_API_KEY, else writes a placeholder
	$(PY) -m evals.run_evals $(ARGS)

dataset:          ## regenerate evals/dataset/*.yaml from evals/build_dataset.py
	$(PY) -m evals.build_dataset

verify-ledger:    ## validate the SHA-256 chain of logs/ledger.jsonl
	$(PY) -m vep.ledger verify

replay:           ## make replay TASK=<task_id> : replay on a fresh DB, compare final state
	@test -n "$(TASK)" || (echo "usage: make replay TASK=<task_id>"; exit 2)
	$(PY) -m vep.ledger replay $(TASK)

check-secrets:
	$(PY) scripts/check_secrets.py

demo:             ## deterministic VEP walkthrough (no LLM): dry-run diff, oracle verdict, ledger
	$(PY) -m scripts.demo

demo-bug:         ## inject a backend bug; the shadow oracle catches it and VEP rolls back
	$(PY) -m scripts.demo --bug
