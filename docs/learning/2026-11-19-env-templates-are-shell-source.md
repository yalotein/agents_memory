# Env templates are sourced as shell: placeholders must be shell-safe

`scripts/secrets.sh` runs `set -a; . secrets.env`, so every line is parsed as
shell. The placeholder `DASHSCOPE_BASE_URL=https://<workspace-id>...` contained
an unquoted `<`. Bash and zsh read it as an input redirect, printed "no such
file or directory: workspace-id", and left the variable unset. Every new user
hit this on their first `source`, until they replaced that line.

Rules:
- Quote any value containing shell metacharacters (`< > | & ; ( ) $` and backticks).
- Placeholders inside quotes still match the placeholder markers in
  `secrets.sh` and `gen_secrets.sh`.
- Check with: `grep -nE '^[A-Z][A-Z0-9_]*=[^"]*[<>|&;()$`]' secrets.env.example`.
- Test the template by sourcing a copy in bash and zsh.

Related: a placeholder is only safe when every consumer recognizes it.
`platform_deploy.py init` treats any 24+ character URL-safe string as a real
password, and RAGFlow clients send any non-empty `RAGFLOW_API_KEY` as a token.
Leave such variables commented out or empty instead of filling them with a
placeholder.

Source: [changelog](../changelogs/2026-11-19-secrets-template-annotations.md).
