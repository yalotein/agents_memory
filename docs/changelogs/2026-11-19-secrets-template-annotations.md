# 2026-11-19 secrets.env.example annotated by goal

**What:** Rewrote [`secrets.env.example`](../../config/secrets.env.example) so a new user can tell what to fill:
- a "What do I need?" table by goal (tests, memory only, team workspaces with documents, LLM assistant, sign-in, A2A fleet);
- tags on every variable: GENERATED, YOU PROVIDE, INIT WRITES, DEFAULT OK, OPTIONAL, SECRET, NOT SECRET;
- for each variable: the source, the format, and the behavior when it is empty.

It adds 17 variables that the code and compose read but the template omitted, including `RAGFLOW_API_KEY` and the `AM_PLATFORM_*`, `AM_GATEWAY_*` and `AM_AGENT_*` settings. This closes review finding FULL-05 in
[`2026-11-19-release-candidate-review`](../review/2026-11-19-release-candidate-review/README.md).

**Fixed:** The `DASHSCOPE_BASE_URL` placeholder held an unquoted `<`, so
`source scripts/secrets.sh` failed with a redirect error and left the variable unset. It is now quoted.

**Kept on purpose:**
- Every pre-existing key and value is unchanged, apart from that quoting fix.
- `AM_*_PASSWORD` stays commented out: `platform_deploy.py init` accepts any 24+ character URL-safe string as a real password.
- `RAGFLOW_API_KEY` is empty by default: any non-empty value is sent as a token.

**Evidence:**
- `gen_secrets.sh` runs end to end on a scratch copy.
- Sourcing works in both bash and zsh.
- `scripts/security/scan_secrets.py --env-file` reports clean.
- `tests/test_secrets_derivation.py`, `test_render_native_conf.py` and `test_platform_deploy.py`: 22 passed.

**Follow-up (same day):**
- Quoting broke two quote-blind readers, `scripts/test_dashscope.py` and `extensions/memory/_dsn.py::read_secrets_env`. Both now strip surrounding quotes, and the change has a regression test (`extensions/memory/test_dsn_secrets.py`).
- Added provider key runbooks in [`docs/usage/keys/`](../usage/keys/README.md), with DashScope created through the `aliyun modelstudio` CLI. Live checks passed: embedding (dim 1024), rerank, vision, OpenRouter key and chat.

**Not done:** `SECRETS.md` still describes the old section layout. The change is not committed.
