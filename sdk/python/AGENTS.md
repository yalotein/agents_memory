# PYTHON SDK SUBTREE

## OVERVIEW
`sdk/python/` is the publishable `ragflow-sdk` client package. Keep API ergonomics and dependency footprint stable.

## WHERE TO LOOK
- Package code: `sdk/python/ragflow_sdk/`
- Packaging metadata: `sdk/python/pyproject.toml`
- SDK tests: `sdk/python/test/`

## CONVENTIONS
- Preserve backward-compatible method signatures.
- Keep dependency list minimal and client-focused.
- Keep tests aligned with API contract behavior, not internal server internals.

## ANTI-PATTERNS
- Do not import server-only modules into SDK package code.
- Do not add heavyweight backend dependencies to SDK.
- Do not break semantic expectations around auth/base_url/version options.

## COMMANDS
```bash
cd sdk/python
uv sync --python 3.10
pytest test/ -q
python -m build
```

## NOTES
- Keep SDK docs/examples in sync when changing user-facing methods.
- Prefer additive API changes; avoid breaking defaults used by existing client code.
