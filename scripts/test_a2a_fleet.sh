#!/bin/bash
# Real curl calls between the three A2A demo agents (ports 8010-8012). Prints PASS/FAIL, never a key.
# Start the fleet first: scripts/start_a2a_demo.sh   Usage: scripts/test_a2a_fleet.sh
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
set -a; source secrets.env >/dev/null 2>&1; set +a
fail=0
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
check "alpha session memory (2nd turn)" 200 '"reply"' "$(call gamma alpha chat '{"message":"what did I say?","session_id":"cli-test"}')"
[ $fail = 0 ] && echo "A2A_FLEET_OK" || echo "A2A_FLEET_FAIL"; exit $fail
