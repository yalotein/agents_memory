#!/usr/bin/env python3
"""Let two running demo agents talk: alpha opens, beta replies, N turns. Prints the transcript.

Every line travels agent-to-agent: alpha asks beta (alpha's own client and key), beta asks alpha.
Start the fleet first, with A2A_AGENT_LLM=1 for model replies:  A2A_AGENT_LLM=1 scripts/start_a2a_demo.sh
Usage: python scripts/a2a_converse.py [--turns 3] ["topic"]     (stdlib only, no secrets needed)
"""

import argparse
import json
import os
import re
import urllib.request

ENV = os.path.join(
    os.path.dirname(__file__), "..", "secrets.env"
)  # /a2a/ask needs the asking agent's own key
with open(ENV) as env_file:
    KEYS = {
        m[1]: m[2].strip("'\"")
        for line in env_file
        if (m := re.match(r"\s*(A2A_[A-Z]+_KEY)=(.*?)\s*$", line))
    }

PORT = {"alpha": 8010, "beta": 8011}


def ask(src, target, message, session):
    body = {
        "target": f"agent_{target}",
        "action": "chat",
        "params": {"message": message, "session_id": session},
    }
    r = urllib.request.Request(
        f"http://127.0.0.1:{PORT[src]}/a2a/ask",
        json.dumps(body).encode(),
        {
            "Content-Type": "application/json",
            "X-Trace-ID": session,
            "X-Agent-API-Key": KEYS[f"A2A_{src.upper()}_KEY"],
        },
    )
    return json.load(urllib.request.urlopen(r, timeout=60))["data"]["reply"]


a = argparse.ArgumentParser()
a.add_argument(
    "topic", nargs="?", default="Should two agents talk directly (A2A) or through an orchestrator?"
)
a.add_argument("--turns", type=int, default=3)
a = a.parse_args()
session = "convo-" + str(abs(hash(a.topic)) % 10**6)
line = ask(
    "beta", "alpha", f"Open a discussion with Beta on this topic: {a.topic}", session
)  # beta asks alpha to open
for turn in range(1, a.turns + 1):
    print(f"## Turn {turn}\nAlpha: {line}")
    line = ask("alpha", "beta", line, session)
    print(f"Beta: {line}")
    if turn < a.turns:
        line = ask("beta", "alpha", line, session)
