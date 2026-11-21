# OpenRouter key

This guide is for whoever sets up agents-memory. It shows how to create an OpenRouter key,
store it in `secrets.env` and check that it works.

OpenRouter is a single API that gives access to many chat models. agents-memory uses it for
three things: RAGFlow chat, LLM-assisted memory recall, and the built-in assistant (`/agent`
in `llm` mode).

The steps were last checked on 2026-11-19 with the model
`deepseek/deepseek-v4.1-flash-1017`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `RAGFLOW_LLM_API_KEY` | The bare OpenRouter key (`sk-or-...`), with no quotes and no JSON | Secret. `scripts/secrets.sh` wraps it for RAGFlow and derives `OPENAI_API_KEY` and `MODERATOR_LLM_API_KEY` from it when those are placeholders |
| `OPENROUTER_CHAT_MODEL` | A model id from https://openrouter.ai/models | Not secret |
| `RAGFLOW_LLM_BASE_URL` | `https://openrouter.ai/api/v1` | Template default |
| `AM_AGENT_MODE` / `AM_AGENT_API_KEY` | `llm` / the same key | Docker platform only. Paid calls are an explicit opt-in, so the platform never reuses `RAGFLOW_LLM_API_KEY` by itself |

## Create the key

OpenRouter has no CLI for creating keys. Create one at https://openrouter.ai/keys. For
testing, use a dedicated key with a credit limit. Paste the value into `secrets.env`
yourself, as `RAGFLOW_LLM_API_KEY`.

## Verify

Run these two checks from the repository root. The first is free and checks only the key.
The second makes one tiny paid call to the model in `OPENROUTER_CHAT_MODEL`. Neither prints
the key.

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

The `expected` comments show what you should see. A reasoning model spends its first tokens
on hidden reasoning, so with a very small `max_tokens` (for example 5) the visible reply can
be empty even though the call worked. Judge success by `CHAT_OK` and the token count, or
keep `max_tokens` at 64.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| HTTP 401 on `/api/v1/key` | Wrong, revoked, or placeholder key | Recreate it at https://openrouter.ai/keys |
| `CHAT_FAIL` with a model-not-found error | `OPENROUTER_CHAT_MODEL` is misspelled or the model was retired | Pick an id from https://openrouter.ai/models |
| `CHAT_FAIL` with HTTP 402 | No credit left on the key | Top up or raise the key's limit |
| The Docker assistant still answers from memory only | `AM_AGENT_MODE` is still `memory`, or `AM_AGENT_API_KEY` is empty | Set both (see the table above) |

## Rotate or revoke

Revoke the key at https://openrouter.ai/keys and create a new one. Replace
`RAGFLOW_LLM_API_KEY` (and `AM_AGENT_API_KEY` if you set it), then run both checks again.
