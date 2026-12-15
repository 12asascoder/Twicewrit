#!/usr/bin/env bash
# Launch Graftcode Gateway (gg) against the helpdesk backend module directory.
#
# Every flag below is taken from the Graftcode docs (Gateway CLI reference / Python
# quick start). Nothing else is configured: gg derives MCP tools from the public static
# methods of backend/helpdesk_service.py.
#
#   MCP endpoint: http://localhost:${GG_PORT}/mcp   (Streamable HTTP, POST /mcp)
#   Vision UI:    http://localhost:${GG_PORT}/GV    TODO(verify): docs show Vision on --port
#                 in the Python quick start but on --httpPort in the CLI reference.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then set -a; . ./.env; set +a; fi

if ! command -v gg >/dev/null 2>&1; then
  echo "gg (Graftcode Gateway) not found on PATH."
  echo "Install (from github.com/grft-dev/graftcode-gateway):  curl -fsSL https://grft.dev/get | sh"
  exit 1
fi

# Script-local names (not gg variables). gg defaults are 80/81; unprivileged ports here.
GG_PORT="${GG_PORT:-8080}"
GG_HTTP_PORT="${GG_HTTP_PORT:-8081}"

export HELPDESK_DB_PATH="${HELPDESK_DB_PATH:-$PWD/data/helpdesk.db}"
[ -f "$HELPDESK_DB_PATH" ] || "${PYTHON:-.venv/bin/python}" -m scripts.seed_data

# gg hosts CPython in-process; the backend needs pydantic from our venv.
# TODO(verify): that the embedded interpreter honours PYTHONPATH. If gg cannot find the
# Python shared library, set HYPERTUBE_PYTHON_VERSION (e.g. 3.13) or
# HYPERTUBE_PYTHON_RUNTIME_PATH in .env (documented gg env vars).
if [ -d .venv ]; then
  SITE="$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
  export PYTHONPATH="${SITE}${PYTHONPATH:+:$PYTHONPATH}"
fi

# GC_PROJECT_KEY, if present in .env, is read by gg from the environment (documented;
# it overrides --projectKey). Never put the key on the command line: `ps` would show it.
# Without it gg runs standalone (versioning disabled) - fine for local development.
echo "Starting gg: MCP at http://localhost:${GG_PORT}/mcp  (do NOT expose publicly without auth)"
exec gg --modules ./backend/ --runtime python --port "$GG_PORT" --httpPort "$GG_HTTP_PORT"
