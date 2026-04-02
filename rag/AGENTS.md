# RAG SUBTREE

## OVERVIEW
`rag/` owns chunking, retrieval, LLM adapters, prompt templates, storage connectors, and background task execution.

## WHERE TO LOOK
- Chunking strategies: `rag/app/*.py`
- Task worker: `rag/svr/task_executor.py`
- LLM adapters: `rag/llm/*.py`
- Retrieval/NLP: `rag/nlp/*.py`
- Pipeline graph: `rag/flow/*`
- Prompt templates: `rag/prompts/*.md`

## CONVENTIONS
- Reuse existing chunk function patterns in `rag/app/` before adding new parsers.
- Add provider integrations to existing adapter families in `rag/llm/` (chat/embedding/rerank/cv/tts/asr).
- Keep prompt text in `rag/prompts/*.md`; runtime wiring in Python.
- `task_executor.py` is the ingestion orchestration hotspot; changes here impact queue semantics.

## ANTI-PATTERNS
- Do not inline provider-specific logic into API handlers.
- Do not bypass parser/chunker flow by writing one-off ingestion code.
- Do not change retrieval defaults without checking `rag/nlp/search.py` call sites.

## COMMANDS
```bash
export PYTHONPATH=$(pwd)
python rag/svr/task_executor.py 0
pytest test/testcases/test_http_api/test_chunk_management_within_dataset/ --level=p2 --client-type=http
```
