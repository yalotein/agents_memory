#!/bin/bash
# Run the real-user gate: scripts/run_gate.sh [heuristic|llm|either] [scenario-subset]
# Needs secrets.env, applied migrations and a tenant with an embedding model (scripts/check_tenant_models.py).
# Prints the gate output (86/86 expected); never prints a key.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
mode=${1:-either}; only=${2:-}
source scripts/secrets.sh >/dev/null 2>&1
PY=.venv/bin/python; [ -x "$PY" ] || PY=$(command -v python3)
RAGFLOW_API_KEY=$("$PY" - <<'P'
import os
try:
    import psycopg2 as pg
except ImportError:
    import psycopg as pg
c = pg.connect(host=os.environ["RAGFLOW_PG_HOST"], port=os.environ["RAGFLOW_PG_PORT"], user=os.environ["RAGFLOW_PG_USER"],
               password=os.environ["RAGFLOW_PG_PASSWORD"], dbname=os.environ["RAGFLOW_PG_DATABASE"])
cur = c.cursor()
cur.execute("select a.token from api_token a join tenant t on t.id=a.tenant_id "
            "where coalesce(t.tenant_embd_id,'')<>'' order by a.create_time desc limit 1")
print(cur.fetchone()[0])
P
) || { echo "no tenant with an embedding model: run scripts/check_tenant_models.py --fix --provision"; exit 1; }
export RAGFLOW_API_KEY PYTHONPATH="$PWD:${PYTHONPATH:-}" AM_GATE_NARRATIVE=$mode
[ -n "$only" ] && export AM_GATE_ONLY=$only
if [ "$mode" = llm ]; then # blank the placeholder pair so RAGFLOW_LLM_* wins
  export OPENAI_API_KEY=$RAGFLOW_LLM_API_KEY OPENAI_BASE_URL=$RAGFLOW_LLM_BASE_URL
  export AGENTS_MEMORY_RECALL_MODEL=${AGENTS_MEMORY_RECALL_MODEL:-openai/gpt-4o-mini}
fi
"$PY" scripts/ci/gate_real_user_scenarios.py 2>&1 | sed -E 's/sk[-_][A-Za-z0-9_-]{12,}/<key>/g'
exit "${PIPESTATUS[0]}"
