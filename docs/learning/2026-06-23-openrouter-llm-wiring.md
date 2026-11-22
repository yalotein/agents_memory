# Learnings — wiring an OpenRouter key (2026-06-23)

Activating the (previously dormant) LLM narrative for the memory wedge via
OpenRouter. The key itself was fine; everything below was a wiring/selection trap.

## Where the key goes
`secrets.env` (git-ignored), two consumers:
- **Memory-wedge recall** (`extensions/memory/recall.py:load_llm_config`): reads
  `OPENAI_BASE_URL or RAGFLOW_LLM_BASE_URL`, `OPENAI_API_KEY or RAGFLOW_LLM_API_KEY`,
  `AGENTS_MEMORY_RECALL_MODEL`.
- **RAGFlow's LLM**: `RAGFLOW_LLM_API_KEY` / `RAGFLOW_LLM_BASE_URL` / `RAGFLOW_LLM_FACTORY`
  (rendered into `user_default_llm`).
Then `source scripts/secrets.sh`.

## Gotchas (each produced a distinct error)
- **Base-URL must match the key's provider.** `load_llm_config` prefers the
  `OPENAI_*` pair (both base_url AND key). The repo ships `OPENAI_BASE_URL=https://api.openai.com/v1`.
  Putting an OpenRouter (`sk-or-v1-…`) key in `OPENAI_API_KEY` while that base_url stands
  → **HTTP 401 "Incorrect API key"** *from OpenAI* (the error references `platform.openai.com`,
  a tell that the call hit OpenAI, not OpenRouter). Fix: `OPENAI_BASE_URL=https://openrouter.ai/api/v1`.
- **The `or` selection picks the first truthy *string*, not the first *usable* one.**
  `OPENAI_API_KEY or RAGFLOW_LLM_API_KEY` — a leftover placeholder like `your-openai-api-key-here`
  is truthy, so it *shadows* a real `RAGFLOW_LLM_API_KEY`. Placeholder filtering only happens later
  in `_clean()`/`LLMConfig.usable`. So either fill the `OPENAI_*` slot (with the matching base_url)
  or blank it so the `RAGFLOW_LLM_*` fallback is used.
- **The default model can 404.** `recall.py` defaults to `anthropic/claude-3.5-haiku`, which
  returned **404 "No endpoints found"** here. Always set `AGENTS_MEMORY_RECALL_MODEL` to a slug the
  account can actually route. `openai/gpt-4o-mini` worked (cheap/fast, good for summarization).
- **OpenRouter 404 "No endpoints found" ≠ typo.** It means the account has no routable provider for
  that model — usually the dashboard's **privacy/data-policy** setting (disabling prompt-logging
  providers removes some models), missing credits, or region. On this account *all* `anthropic/*`
  and `google/*` slugs 404'd while `openai/gpt-5.4-mini`, `openai/gpt-4o-mini`, and
  `meta-llama/llama-3.3-70b-instruct` worked. Fix in the OpenRouter dashboard (enable providers /
  adjust data policy / add credits), not in code.
- **GPT-5 family rejects `max_tokens` + non-default `temperature`.** `openai/gpt-5.4-mini` returns a
  **400 "Provider returned error"** if you send `temperature: 0` or `max_tokens` — it requires the
  *default* temperature and `max_completion_tokens`. This is easy to misread as "model not found."
  litellm's `drop_params=True` does **NOT** auto-fix it over a custom/OpenRouter `api_base` (the
  route hides the model identity from litellm's validator). Fixes: **omit `temperature`** (done in
  `extensions/memory/recall.py`'s narrate body) or set `temperature: 1`; use `max_completion_tokens`
  not `max_tokens`. The chosen model is **`openai/gpt-5.4-mini`** (not `gpt-4o-mini`).

## Fast diagnosis recipe
A raw call disambiguates instantly:
```python
httpx.post(
    f"{base}/chat/completions",
    headers={"Authorization": f"Bearer {key}"},
    json={"model": model, "messages": [{"role": "user", "content": "say OK"}], "max_tokens": 5},
)
```
- **401** → wrong endpoint/key pairing (base_url vs key provider).
- **404 "No endpoints found"** → model unavailable to this account (dashboard, not code).
- **200** → good; that model is routable.

## RAGFlow's OpenRouter LLM path (separate from the wedge)
- RAGFlow's `OpenRouter` factory is **LiteLLM-based** (`rag/llm/chat_model.py:LiteLLMBase`),
  not the OpenAI-SDK path. It expects the **key as JSON** (`{"api_key": "sk-or-…"}` — the
  renderer wraps `RAGFLOW_LLM_API_KEY` this way) and prepends the provider prefix **`openai/`**
  to the configured model, then calls `litellm.completion(model="openai/<model>", api_base=<openrouter>, api_key=…)`.
- **So in RAGFlow's UI/config set the model to `gpt-5.4-mini`** (RAGFlow makes it `openai/gpt-5.4-mini`,
  a valid OpenRouter slug) and leave temperature at its **default** (the GPT-5 gotcha above).
  Verified: that exact litellm call returns a completion.
- **Importing `rag.llm.chat_model` requires the FULL provider SDK set** (`zhipuai`, etc. are
  imported at module top) — a full RAGFlow deploy installs them. To *test just the routing*, call
  `litellm.completion(...)` directly with the same args (needs only `litellm` installed) — it
  faithfully exercises the same path without the dep grind.

## Verified outcome
With `OPENAI_BASE_URL=openrouter`, `AGENTS_MEMORY_RECALL_MODEL=openai/gpt-5.4-mini`,
`am recall <id> --narrate` returns real LLM prose in `why` (vs the templated heuristic),
while the deterministic `what_matters_now`/`decided`/`still_open` slice is unchanged.
The narrate path falls back to the heuristic silently on LLM failure, so a 200 from the raw
call above is the real confirmation the LLM (not the fallback) is in use.
