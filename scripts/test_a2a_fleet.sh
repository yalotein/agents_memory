#!/bin/bash
# Real curl calls between the three A2A demo agents (ports 8010-8012). Prints PASS/FAIL, never a key.
# Start the fleet first: scripts/start_a2a_demo.sh   Usage: scripts/test_a2a_fleet.sh
# The ACL case starts a second, throwaway fleet on 8030-8032 with the same interpreter as the running fleet.
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$here/.." || exit 1
set -a; source secrets.env >/dev/null 2>&1; set +a
fail=0
fleet_pid=$(lsof -tiTCP:8010 -sTCP:LISTEN 2>/dev/null | head -1)
fleet_py=$(readlink "/proc/$fleet_pid/exe" 2>/dev/null) # Linux
[ -z "$fleet_py" ] && fleet_py=$(lsof -p "$fleet_pid" -a -d txt -Fn 2>/dev/null | sed -n 's/^n//p' | grep -m1 python) # macOS
[ -n "$fleet_py" ] && PATH="$(dirname "$fleet_py"):$PATH"
port() { case $1 in alpha) echo 8010;; beta) echo 8011;; gamma) echo 8012;; esac; }
key() { case $1 in alpha) echo "$A2A_ALPHA_KEY";; beta) echo "$A2A_BETA_KEY";; gamma) echo "$A2A_GAMMA_KEY";; esac; }
call() { # caller target action params_json [key_override] -> "HTTP_CODE BODY"
  local key="${5:-$(key $1)}" rid="t-$RANDOM"
  curl -s -m 20 -w ' %{http_code}' -X POST "http://127.0.0.1:$(port $2)/a2a/call" \
    -H "X-Agent-API-Key: $key" -H "X-Request-ID: $rid" -H "X-Caller-Agent: agent_$1" -H 'Content-Type: application/json' \
    -d "{\"agent_type\":\"agent_$2\",\"action\":\"$3\",\"params\":$4}"
}
check() { # name expected_code needle result
  local code="${4##* }" body="${4% *}"
  if [ "$code" = "$2" ] && [[ "$body" == *"$3"* ]]; then echo "PASS  $1 (HTTP $code)"; else echo "FAIL  $1 (HTTP $code) $(echo "$body" | cut -c1-100)"; fail=1; fi
}
for a in alpha beta gamma; do
  r=$(curl -s -m 10 -w ' %{http_code}' "http://127.0.0.1:$(port $a)/health"); check "health $a" 200 "" "$r"
done
for from in alpha beta gamma; do for to in alpha beta gamma; do [ $from = $to ] && continue
  check "$from -> $to ask_opinion" 200 '"status":"success"' "$(call $from $to ask_opinion '{"question":"A2A or orchestrator?"}')"
  check "$from -> $to chat" 200 '"reply"' "$(call $from $to chat '{"message":"hello","session_id":"cli-test"}')"
done; done
check "beta -> alpha get_capabilities" 200 '"capabilities"' "$(call beta alpha get_capabilities '{}')"
check "wrong key rejected" 401 "Invalid" "$(call alpha beta chat '{"message":"x"}' invalid-test-key)"
check "alpha's key used as beta rejected" 401 "Invalid" "$(call beta gamma chat '{"message":"x"}' "$(key alpha)")"
check "unknown action rejected" 400 "Unknown action" "$(call alpha beta delete_everything '{}')"
# Plain /chat needs the agent's own key too (like /a2a/ask).
chat() { # agent key -> "HTTP_CODE BODY"
  curl -s -m 20 -w ' %{http_code}' -X POST "http://127.0.0.1:$(port $1)/chat" \
    -H "X-Agent-API-Key: $2" -H 'Content-Type: application/json' \
    -d '{"message":"hello","session_id":"cli-test"}'
}
check "plain /chat without the agent's own key" 401 'Invalid' "$(chat alpha invalid-test-key)"
check "plain /chat with the agent's own key" 200 '"reply"' "$(chat alpha "$(key alpha)")"
check "alpha session memory (2nd turn)" 200 '"reply"' "$(call gamma alpha chat '{"message":"what did I say?","session_id":"cli-test"}')"
# Agent-initiated: the AGENT calls the peer through its own client (own per-agent key), trace id rides along.
ask() { # source_port target action params_json trace -> "BODY HTTP_CODE"
  local who; case $(($1 % 10)) in 0) who=alpha;; 1) who=beta;; 2) who=gamma;; esac
  curl -s -m 30 -w ' %{http_code}' -X POST "http://127.0.0.1:$1/a2a/ask" -H "X-Trace-ID: $5" -H "X-Agent-API-Key: ${ASK_KEY:-$(key $who)}" -H 'Content-Type: application/json' \
    -d "{\"target\":\"agent_$2\",\"action\":\"$3\",\"params\":$4}"
}
traces() { echo "$1" | grep -o "$2" | wc -l | tr -d ' '; } # how often the trace id appears in a reply
check "/a2a/ask without the agent's own key" 401 'Invalid' "$(ASK_KEY=wrong ask 8010 beta ask_opinion '{}' tr-nokey-$$)"
r=$(ask 8010 beta ask_opinion '{}' tr-direct-$$); check "alpha asks beta itself (own key)" 200 '"opinion"' "$r"
check "trace id returned (alpha -> beta)" 200 "tr-direct-$$" "$r"
r=$(ask 8010 beta ask_peer '{"target":"agent_gamma","action":"ask_opinion","params":{}}' tr-chain-$$)
check "chain alpha -> beta -> gamma" 200 'Gamma' "$r"
[ "$(traces "$r" tr-chain-$$)" -ge 2 ] && echo "PASS  trace id on both hops of alpha -> beta -> gamma" || { echo "FAIL  trace id lost on a hop: $(echo "$r" | cut -c1-160)"; fail=1; }
r=$(ask 8012 alpha ask_peer '{"target":"agent_beta","action":"ask_opinion","params":{}}' tr-rev-$$)
check "chain gamma -> alpha -> beta" 200 'Beta' "$r"
# ACL 403: start an isolated three-process fleet with a private config and
# unique temporary keys. Track and stop only the PIDs created below; never use
# process-name matching on a shared test host.
acl_dir=$(mktemp -d /tmp/am-a2a-acl.XXXXXX)
chmod 700 "$acl_dir"
acl_pids=()
cleanup_acl() {
  for pid in "${acl_pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${acl_pids[@]}"; do wait "$pid" 2>/dev/null || true; done
  rm -rf "$acl_dir"
}
trap cleanup_acl EXIT
acl_alpha=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
acl_beta=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
acl_gamma=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
cat >"$acl_dir/agents.yaml" <<EOF
agents:
  agent_alpha: {name: Alpha, host: 127.0.0.1, port: 8030}
  agent_beta: {name: Beta, host: 127.0.0.1, port: 8031}
  agent_gamma: {name: Gamma, host: 127.0.0.1, port: 8032}
acl:
  agent_alpha: {can_be_called_by: [agent_beta, agent_gamma]}
  agent_beta: {can_be_called_by: [agent_alpha, agent_gamma]}
  agent_gamma: {can_be_called_by: [agent_beta]}
EOF
python_bin="$here/../.venv/bin/python"
[ -x "$python_bin" ] || python_bin=$(command -v python)
start_acl_agent() {
  local agent="$1" port="$2" own_key="$3"
  AGENT_ID="agent_$agent" AGENT_NAME="$agent" A2A_API_KEY="$own_key" \
    A2A_CONFIG_PATH="$acl_dir/agents.yaml" \
    A2A_ALPHA_KEY="$acl_alpha" A2A_BETA_KEY="$acl_beta" A2A_GAMMA_KEY="$acl_gamma" \
    "$python_bin" -m uvicorn agents_memory.testing.demo_agent.main:app \
      --host 127.0.0.1 --port "$port" --log-level warning \
      >"$acl_dir/$agent.log" 2>&1 &
  acl_pids+=("$!")
}
start_acl_agent alpha 8030 "$acl_alpha"
start_acl_agent beta 8031 "$acl_beta"
start_acl_agent gamma 8032 "$acl_gamma"
ready=0
for _ in $(seq 60); do
  ready=1
  for port in 8030 8031 8032; do
    curl -fsS -m 1 "http://127.0.0.1:$port/health" >/dev/null 2>&1 || ready=0
  done
  [ "$ready" = 1 ] && break
  sleep 1
done
if [ "$ready" != 1 ]; then
  echo "FAIL  isolated ACL fleet failed to become healthy"
  fail=1
else
  check "ACL: alpha -> beta still allowed" 200 '"opinion"' "$(ASK_KEY="$acl_alpha" ask 8030 beta ask_opinion '{}' tr-acl-$$)"
  check "ACL: alpha -> gamma denied (403)" 502 '403 Forbidden' "$(ASK_KEY="$acl_alpha" ask 8030 gamma ask_opinion '{}' tr-acl-$$)"
fi
[ $fail = 0 ] && echo "A2A_FLEET_OK" || echo "A2A_FLEET_FAIL"; exit $fail
