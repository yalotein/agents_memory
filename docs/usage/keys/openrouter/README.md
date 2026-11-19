# OpenRouter key

OpenRouter provides the chat model behind the assistant (`/agent` in `llm` mode), RAGFlow
chat, and LLM-assisted recall. Verified on 2026-11-19 with model
`deepseek/deepseek-v4.1-flash-1017`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `RAGFLOW_LLM_API_KEY` | The bare OpenRouter key (`sk-or-...`), with no quotes and no JSON | Secret. `scripts/secrets.sh` wraps it for RAGFlow and derives `OPENAI_API_KEY` and `MODERATOR_LLM_API_KEY` from it when those are placeholders |
| `OPENROUTER_CHAT_MODEL` | A model id from https://openrouter.ai/models | Not secret |
| `RAGFLOW_LLM_BASE_URL` | `https://openrouter.ai/api/v1` | Template default |
| `AM_AGENT_MODE` / `AM_AGENT_API_KEY` | `llm` / the same key | Docker platform only. Paid calls are an explicit opt-in, so the platform never reuses `RAGFLOW_LLM_API_KEY` by itself |

## Create the key

OpenRouter has no CLI for creating keys. Create one at https://openrouter.ai/keys, preferably
a dedicated key with a credit limit for testing. Paste the value into `secrets.env` yourself.

## Verify

There are two checks: a free key check and a minimal paid model check. Neither prints the key.

```bash
# 1. Key validity (free, no tokens)
bash -c 'source scripts/secrets.sh >/dev/null 2>&1
  curl -s -o /dev/null -w "OPENROUTER key check: HTTP %{http_code}\n" \
    -H "Authorization: Bearer $RAGFLOW_LLM_API_KEY" https://openrouter.ai/api/v1/key'
# expected: OPENROUTER key check: HTTP 200   (401 = wrong or revoked key)

# 2. Configured model answers (one tiny paid call)
bash -c 'source scripts/secrets.sh >/dev/null 2>&1
  curl -s --max-time 60 https://openrouter.ai/api/v1/chat/completions \
    -H "Authorization: Bearer $RAGFLOW_LLM_API_KEY" -H "Content-Type: application/json" \
    -d "{\"model\":\"$OPENROUTER_CHAT_MODEL\",\"max_tokens\":64,\"messages\":[{\"role\":\"user\",\"content\":\"Reply with: ok\"}]}" |
  python3 -c "import sys,json; d=json.load(sys.stdin); e=d.get(\"error\")
print(\"CHAT_FAIL\", e.get(\"code\"), str(e.get(\"message\"))[:120]) if e else print(\"CHAT_OK model=\"+d.get(\"model\",\"?\"), \"usage=\"+str(d.get(\"usage\",{}).get(\"total_tokens\")))"'
# expected: CHAT_OK model=<your model> usage=<n>
```

Reasoning models spend their first tokens on hidden reasoning. With a very small `max_tokens`
(for example 5) the visible reply can be empty even though the call succeeded. Judge success
by `CHAT_OK` and the token usage, or raise `max_tokens` to 64.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| HTTP 401 on `/api/v1/key` | Wrong, revoked, or placeholder key | Recreate it at https://openrouter.ai/keys |
| `CHAT_FAIL` with a model-not-found error | `OPENROUTER_CHAT_MODEL` is misspelled or the model was retired | Pick an id from https://openrouter.ai/models |
| `CHAT_FAIL` with HTTP 402 | No credit left on the key | Top up or raise the key's limit |
| The Docker assistant still answers from memory only | `AM_AGENT_MODE` is still `memory`, or `AM_AGENT_API_KEY` is empty | Set both (see the table above) |

## Rotate or revoke

Revoke the key at https://openrouter.ai/keys and create a new one. Replace
`RAGFLOW_LLM_API_KEY` (and `AM_AGENT_API_KEY` if set), then rerun both checks.
