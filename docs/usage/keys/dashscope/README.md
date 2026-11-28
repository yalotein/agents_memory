# DashScope (Alibaba Cloud Model Studio) key

This guide is for whoever sets up agents-memory. It shows how to create a DashScope API key,
store it in `secrets.env` and check that it works.

DashScope is Alibaba Cloud's model service, also called Model Studio. It provides the
embedding model that RAGFlow needs before it can parse and search documents. An *embedding
model* turns text into vectors so that similar passages can be found. DashScope also provides
the rerank and vision models.

In this guide, a *workspace* means a Model Studio workspace: the Alibaba Cloud container
that owns your API keys and has its own API host. It is not an agents-memory workspace.

The steps were last checked on 2026-11-19 with `aliyun` CLI 3.5.1, against the default
Model Studio workspace in `cn-beijing`.

## What goes in `secrets.env`

| Variable | Value | Notes |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | The workspace API key | Secret; written by the create step below |
| `DASHSCOPE_BASE_URL` | `"https://<workspace-host>/compatible-mode/v1"` | Keep the quotes; the host comes from `ListWorkspaces` |
| `DASHSCOPE_EMBED_MODEL` | `qwen3.7-text-embedding` | Template default; output dimension 1024 |
| `DASHSCOPE_RERANK_MODEL` | `qwen3.7-text-rerank` | Template default |
| `DASHSCOPE_VISION_MODEL` | `qwen3.8-flash` | Template default |

Keep the default `/compatible-mode/v1` path. For embeddings, RAGFlow switches a
`*.maas.aliyuncs.com` workspace host to the native `/api/v1` path by itself
(`ragflow/rag/llm/embedding_model.py`). Chat and vision use the URL as written.

## Create the key with the `aliyun` CLI

The steps use the `modelstudio` product (API version `2026-02-10`). The older `bailian`
product has no key-management operations.

1. **Sign in.** This command asks questions, so run it yourself. In Claude Code, type it
   with a `!` in front:

   ```bash
   aliyun configure --mode OAuth --oauth-site-type CN
   ```

   If any later call fails with `invalid_grant` or "Refresh token expired", run this
   command again. That error message includes the expired refresh token, so do not paste
   it anywhere.

2. **Find the workspace and its API host.** These are identifiers, not secrets, but mask them
   in anything you share. The command prints each workspace's id, name and host:

   ```bash
   aliyun modelstudio ListWorkspaces --region cn-beijing \
     --cli-query 'workspaces.data[*].{id:workspaceId,name:workspaceName,host:apiHost}'
   ```

3. **Create a dedicated key and write it straight into `secrets.env`.** The script reads the
   key from `apiKey.apiKeyValue` in the response, so the value never reaches the terminal.
   It also sets `DASHSCOPE_BASE_URL` from the workspace host:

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

   Run it from the repository root. It prints
   `DashScope key created and stored (value not shown)`. The script picks the first
   workspace; change the marked line to pick another.

   The new key can use every model in the workspace. To restrict it, see
   `aliyun modelstudio CreateApiKey --help` (`auth.modelAccessScope`).

**Without the CLI:** in the Model Studio console, open API keys and click Create. Paste the
key into `secrets.env` yourself, and copy the workspace endpoint from the same console.

## Verify

The check calls each model once through RAGFlow's own model classes. Run it with the Python
environment that RAGFlow uses, not the platform's `.venv`; the platform's environment fails
with `ModuleNotFoundError: json_repair`. Replace `/path/to/ragflow-env` with that
environment's path.

```bash
bash -c 'source scripts/secrets.sh >/dev/null 2>&1
  /path/to/ragflow-env/bin/python scripts/test_dashscope.py 2>&1 | grep -E "^(host_suffix|EMBED|RERANK|VISION)"'
```

You should see these four lines. Each check makes one small paid call:

```text
host_suffix=cn-beijing.maas.aliyuncs.com
EMBED_OK model=qwen3.7-text-embedding dim=1024 tokens=21
RERANK_OK model=qwen3.7-text-rerank scores=[0.772, 0.058] tokens=40
VISION_OK model=qwen3.8-flash tokens=104 answer=Red
```

A failed check prints `EMBED_FAIL`, `RERANK_FAIL` or `VISION_FAIL` instead. The script
hides keys and URLs in its error output.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `host_suffix=unknown-host` together with `base_url is set but not recognized as a DashScope host` | The value reached the reader with its quotes still attached. Copies of `scripts/test_dashscope.py` and `agents_memory/memory/_dsn.py` older than 2026-11-19 do not strip them | Update your checkout; never remove the quotes from `secrets.env` |
| `RERANK_OK` but `EMBED_FAIL` with `SSLEOFError` against `dashscope.aliyuncs.com` | Embedding fell back to the SDK default host, usually because of the row above | Fix the base URL parsing; the workspace host must be used |
| `no such file or directory: workspace-id` when sourcing | The unquoted `<workspace-id>` placeholder was read as a shell redirect | Quote the value (the template does this) |
| `PLACEHOLDER DASHSCOPE_...` | The variable still holds a template value | Run the create step above |
| `invalid_grant` from `aliyun` | The OAuth session has expired | Run `aliyun configure --mode OAuth --oauth-site-type CN` again |

## Rotate or revoke

```bash
aliyun modelstudio ListApiKeys --region cn-beijing --description agents-memory-local   # find the key id
aliyun modelstudio DeleteApiKey --region cn-beijing --apiKeyId <id>               # or DisableApiKey / ResetApiKey
```

The first command lists the keys this guide created, with their ids. The second deletes one;
`DisableApiKey` and `ResetApiKey` take the same arguments.

After rotating, run the create step and the check again. If you switch to an embedding model
with a different vector size, you need new RAGFlow datasets.
