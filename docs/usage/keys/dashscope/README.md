# DashScope (Alibaba Cloud Model Studio) key

DashScope provides the embedding model that RAGFlow needs before it can parse and search
documents, plus the rerank and vision models. Verified on 2026-11-19 with
`aliyun` CLI 3.5.1 against the default Model Studio workspace in `cn-beijing`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | The workspace API key | Secret; written by the create step below |
| `DASHSCOPE_BASE_URL` | `"https://<workspace-host>/compatible-mode/v1"` | Keep the quotes; the host comes from `ListWorkspaces` |
| `DASHSCOPE_EMBED_MODEL` | `qwen3.7-text-embedding` | Template default; output dimension 1024 |
| `DASHSCOPE_RERANK_MODEL` | `qwen3.7-text-rerank` | Template default |
| `DASHSCOPE_VISION_MODEL` | `qwen3.8-flash` | Template default |

Keep the default `/compatible-mode/v1` path. RAGFlow maps a `*.maas.aliyuncs.com` workspace
host to the native `/api/v1` path for embeddings by itself
(`ragflow/rag/llm/embedding_model.py`), and chat and vision use the URL as written.

## Create the key with the `aliyun` CLI

The steps use the `modelstudio` product (API version `2026-02-10`). The older `bailian`
product has no key-management operations.

1. **Authenticate.** This is interactive, so run it yourself; in Claude Code, prefix it with `!`:

   ```bash
   aliyun configure --mode OAuth --oauth-site-type CN
   ```

   An `invalid_grant` / "Refresh token expired" error from any call means you need to run
   this again. That error response echoes the expired refresh token, so do not paste it
   anywhere.

2. **Find the workspace and its API host.** These are identifiers, not secrets, but mask them
   in anything you share:

   ```bash
   aliyun modelstudio ListWorkspaces --region cn-beijing \
     --cli-query 'workspaces.data[*].{id:workspaceId,name:workspaceName,host:apiHost}'
   ```

3. **Create a dedicated key and write it straight into `secrets.env`.** The value never reaches
   the terminal. The key is returned in `apiKey.apiKeyValue`:

   ```bash
   python3 - <<'EOF'
   import json, os, re, subprocess, tempfile
   ws = json.loads(subprocess.run(["aliyun", "modelstudio", "ListWorkspaces", "--region", "cn-beijing"],
                                  capture_output=True, text=True).stdout)
   ws = next(w for w in ws["workspaces"]["data"])            # pick your workspace here
   out = json.loads(subprocess.run(
       ["aliyun", "modelstudio", "CreateApiKey", "--region", "cn-beijing",
        "--workspaceId", ws["workspaceId"], "--description", "agents-memory-local"],
       capture_output=True, text=True).stdout)
   key = out["apiKey"]["apiKeyValue"]
   want = {"DASHSCOPE_API_KEY": key,
           "DASHSCOPE_BASE_URL": f'"https://{ws["apiHost"]}/compatible-mode/v1"'}
   lines = open("secrets.env").read().splitlines(keepends=True)
   seen = set()
   for i, line in enumerate(lines):
       m = re.match(r"^(DASHSCOPE_API_KEY|DASHSCOPE_BASE_URL)=", line)
       if m:
           lines[i] = f"{m[1]}={want[m[1]]}\n"; seen.add(m[1])
   lines += [f"{k}={v}\n" for k, v in want.items() if k not in seen]
   fd, tmp = tempfile.mkstemp(dir=".", prefix=".secrets.")
   with os.fdopen(fd, "w") as f: f.writelines(lines)
   os.chmod(tmp, 0o600); os.replace(tmp, "secrets.env")
   print("DashScope key created and stored (value not shown)")
   EOF
   ```

   Run it from the repository root. With no `auth` body, the key can use every model in the
   workspace. To restrict it, see `aliyun modelstudio CreateApiKey --help` (`auth.modelAccessScope`).

**Console alternative:** Model Studio console > API keys > Create, then paste the key into
`secrets.env` yourself. Copy the workspace endpoint from the same console.

## Verify

The check imports RAGFlow's own model classes, so run it with the RAGFlow Python
environment, not the platform venv. The platform venv fails with
`ModuleNotFoundError: json_repair`.

```bash
bash -c 'source scripts/secrets.sh >/dev/null 2>&1
  /path/to/ragflow-env/bin/python scripts/test_dashscope.py 2>&1 | grep -E "^(host_suffix|EMBED|RERANK|VISION)"'
```

Expected output (each test makes one small paid call):

```text
host_suffix=cn-beijing.maas.aliyuncs.com
EMBED_OK model=qwen3.7-text-embedding dim=1024 tokens=21
RERANK_OK model=qwen3.7-text-rerank scores=[0.772, 0.058] tokens=40
VISION_OK model=qwen3.8-flash tokens=104 answer=Red
```

The script redacts keys and URLs in its error output.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `host_suffix=unknown-host` together with `base_url is set but not recognized as a DashScope host` | The value reached the reader with its quotes still attached (fixed 2026-11-19 in `scripts/test_dashscope.py` and `extensions/memory/_dsn.py`) | Update to a version that strips quotes; never remove the quotes from `secrets.env` |
| `RERANK_OK` but `EMBED_FAIL` with `SSLEOFError` against `dashscope.aliyuncs.com` | Embedding fell back to the SDK default host, usually because of the row above | Fix the base URL parsing; the workspace host must be used |
| `no such file or directory: workspace-id` when sourcing | The unquoted `<workspace-id>` placeholder was read as a shell redirect | Quote the value (the template does this) |
| `PLACEHOLDER DASHSCOPE_...` | The variable still holds a template value | Run the create step above |
| `invalid_grant` from `aliyun` | The OAuth session has expired | Run `aliyun configure --mode OAuth --oauth-site-type CN` again |

## Rotate or revoke

```bash
aliyun modelstudio ListApiKeys --region cn-beijing --description agents-memory-local   # find the key id
aliyun modelstudio DeleteApiKey --region cn-beijing --apiKeyId <id>               # or DisableApiKey / ResetApiKey
```

After rotating, rerun the create step and the verification. A new embedding model with a
different vector size requires new RAGFlow datasets.
