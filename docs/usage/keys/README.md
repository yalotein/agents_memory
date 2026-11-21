# Provider keys

agents-memory uses outside services for embeddings, chat and email. Each one needs an API
key. These guides show how to get each key, store it safely, check that it works and
rotate it. Every method here has been tried end to end.

All keys live in one file, `secrets.env`, which git ignores. The annotated template
[`config/secrets.env.example`](../../../config/secrets.env.example) says which key each feature needs.

| Provider | What it is used for | Guide |
| --- | --- | --- |
| DashScope / Alibaba Cloud Model Studio | Embeddings, which RAGFlow needs to parse and search documents; also rerank and vision | [dashscope/](dashscope/README.md) |
| OpenRouter | The chat model for the built-in assistant, RAGFlow chat, and LLM-assisted memory recall | [openrouter/](openrouter/README.md) |
| Resend | Email: team invites, password-reset links and sign-in links (`MAIL_BACKEND=resend`) | [resend/](resend/README.md) |

## Rules for every key

- **Never print a key.** Write keys to `secrets.env` directly from the command that creates
  them. Read them only through `source scripts/secrets.sh` in a subshell. Report only
  "set" or "unset", or a pass or fail result.
- **Mask provider identifiers** (workspace ids, workspace hostnames) in anything you paste
  into a chat, an issue, or a document.
- **Check whether a value is set** without revealing it. Run this from the repository
  root, with the names you want to check after `for v in`:

  ```bash
  bash -c 'set -a; . ./secrets.env; for v in DASHSCOPE_API_KEY RAGFLOW_LLM_API_KEY; do
    x="${!v}"; case "$x" in ""|*CHANGEME*|*your-*|*"<"*|*example*|*placeholder*) s=UNSET;; *) s=set;; esac
    echo "$v: $s"; done'
  ```

  It prints one line per name, such as `DASHSCOPE_API_KEY: set`. A name shows `UNSET`
  when it is empty or still holds a template value.

- **Quote values that contain shell characters** (`<`, `>`, `|`, `&`, `;`, `$`).
  `secrets.sh` loads the file as a shell script, so an unquoted `<` breaks it. The
  repository's own readers strip the surrounding quotes. See
  [the learning note](../../learning/2026-11-19-env-templates-are-shell-source.md).
- **Rotate keys** with the provider steps in each guide and the general steps in
  [`../operations.md`](../operations.md).
