# GRAPHRAG SUBTREE

## OVERVIEW
`graphrag/` builds and queries graph-enriched retrieval data (entity extraction, relation/community workflows, graph retrieval).

## WHERE TO LOOK
- Full pipeline: `graphrag/general/`
- Lightweight mode: `graphrag/light/`
- Shared utilities/concurrency: `graphrag/utils.py`
- Retrieval entrypoints: `graphrag/search.py`

## CONVENTIONS
- Keep graph extraction prompts/parsers aligned with current tuple/entity formats.
- Use shared throttling/capacity controls from `graphrag/utils.py`.
- Keep `general` vs `light` behavior intentionally separated.

## ANTI-PATTERNS
- Do not duplicate graph utility helpers across `general/` and `light/`.
- Do not change graph field delimiters/serialization without migration handling.

## COMMANDS
```bash
export PYTHONPATH=$(pwd)
python graphrag/general/smoke.py
python graphrag/light/smoke.py
```

## NOTES
- Validate both `general/` and `light/` paths when changing shared utilities.
- Graph extraction prompt/tuple format changes should be mirrored in retrieval-side parsing.
