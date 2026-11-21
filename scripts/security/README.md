# security

Checks that keep secrets and dangerous tools safe. The secret scanner looks for known
insecure default passwords and keys in the repository and in env files; other checks build
on it.

```bash
python scripts/security/scan_secrets.py --tracked --fail-on-defaults
```

This scans every file git tracks and exits nonzero if it finds a known insecure default.

| Path | What it does |
| --- | --- |
| [scan_secrets.py](scan_secrets.py) | The one secret scanner. It scans tracked files (`--tracked`), one env file (`--env-file`) or past commits (`--refs`). |
| [scan_secrets_rules.py](scan_secrets_rules.py) | The list of known insecure values and the rules for which paths are scanned or skipped |
| [preflight_secrets.py](preflight_secrets.py) | A startup check that refuses to start the app when insecure default secrets are present. It uses the same scanner. |
| [scan_destructive_mcp_tools.py](scan_destructive_mcp_tools.py) | Reads the RAGFlow MCP server source and checks that every destructive tool (one that deletes data) requires both `RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS` and a per-tool `confirm` token. It does not run the server. |
| [fixtures/](fixtures/) | Sample env files the scanner is tested against |
