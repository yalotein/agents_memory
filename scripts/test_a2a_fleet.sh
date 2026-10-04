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
check "wrong key rejected" 401 "Invalid" "$(call alpha beta chat '{"message":"x"}' sk_a2a_wrong)"
check "alpha's key used as beta rejected" 401 "Invalid" "$(call beta gamma chat '{"message":"x"}' "$(key alpha)")"
check "unknown action rejected" 400 "Unknown action" "$(call alpha beta delete_everything '{}')"
# Plain /chat needs the agent's own key too (like /a2a/ask).
chat() { # agent key -> "HTTP_CODE BODY"
  curl -s -m 20 -w ' %{http_code}' -X POST "http://127.0.0.1:$(port $1)/chat" \
    -H "X-Agent-API-Key: $2" -H 'Content-Type: application/json' \
    -d '{"message":"hello","session_id":"cli-test"}'
}
check "plain /chat without the agent's own key" 401 'Invalid' "$(chat alpha sk_a2a_wrong)"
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
# ACL 403: a second fleet where gamma no longer accepts alpha.
LOG=/tmp/a2a-demo-deny; trap 'pkill -f "[u]vicorn main:app.*--port 803[0-2]"' EXIT
A2A_BASE_PORT=8030 A2A_RUN_DIR=$LOG DENY_PAIR=alpha:gamma "$here/../../../scripts/start_a2a_demo.sh" >/dev/null 2>&1
for _ in $(seq 60); do [ "$(curl -s -m 1 http://127.0.0.1:{8030,8031,8032}/health | grep -o healthy | wc -l)" -ge 3 ] && break; sleep 1; done
check "ACL: alpha -> beta still allowed" 200 '"opinion"' "$(ask 8030 beta ask_opinion '{}' tr-acl-$$)"
check "ACL: alpha -> gamma denied (403)" 502 '403 Forbidden' "$(ask 8030 gamma ask_opinion '{}' tr-acl-$$)"
[ $fail = 0 ] && echo "A2A_FLEET_OK" || echo "A2A_FLEET_FAIL"; exit $fail
