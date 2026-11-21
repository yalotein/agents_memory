# Provider keys

Runbooks for obtaining, storing, and verifying third-party provider keys. Each runbook
records a method that has already been verified, so you do not have to work it out again.
All keys live in the git-ignored `secrets.env`. The annotated template
[`secrets.env.example`](../../../secrets.env.example) says which goal needs which key.

| Provider | What it powers | Runbook |
| --- | --- | --- |
| DashScope / Alibaba Cloud Model Studio | Embeddings (document parse and search), rerank, vision | [dashscope/](dashscope/README.md) |
| OpenRouter | Chat model for the assistant, RAGFlow chat, and LLM recall | [openrouter/](openrouter/README.md) |
| Resend | Mail: team invites, password-reset and magic sign-in links (`MAIL_BACKEND=resend`) | [resend/](resend/README.md) |

Rules shared by every runbook:

- **Never print a key.** Write keys to `secrets.env` directly from the command that creates
  them. Read them only through `source scripts/secrets.sh` in a subshell. Report only
  "set" or "unset", or a pass or fail result.
- **Mask provider identifiers** (workspace ids, workspace hostnames) in anything you paste
  into a chat, an issue, or a document.
- **Check whether a value is set** without revealing it:

  ```bash
  bash -c 'set -a; . ./secrets.env; for v in DASHSCOPE_API_KEY RAGFLOW_LLM_API_KEY; do
    x="${!v}"; case "$x" in ""|*CHANGEME*|*your-*|*"<"*|*example*|*placeholder*) s=UNSET;; *) s=set;; esac
    echo "$v: $s"; done'
  ```

- **Quote values with shell metacharacters** (`<`, `>`, `|`, `&`, `;`, `$`). `secrets.sh`
  sources the file as shell. The repository's own readers strip surrounding quotes. See
  [the learning note](../../learning/2026-11-19-env-templates-are-shell-source.md).
- **Rotate keys** with the provider steps in each runbook and the general runbook in
  [`../operations.md`](../operations.md).
