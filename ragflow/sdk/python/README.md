# RAGFlow Python SDK

This directory packages the Python SDK vendored with this repository's RAGFlow
snapshot. Install it from the repository root with Python 3.13:

```bash
python -m pip install ./ragflow/sdk/python
```

The SDK talks to a RAGFlow server over its HTTP API. Set the server root URL
(without `/api/v1`) and a RAGFlow API key in the environment; do not commit the
key or print it in logs.

```python
import os

from ragflow_sdk import RAGFlow

rag = RAGFlow(
    api_key=os.environ["RAGFLOW_API_KEY"],
    base_url=os.environ["RAGFLOW_BASE_URL"],
)

datasets = rag.list_datasets(page=1, page_size=20)
for dataset in datasets:
    print(dataset.id, dataset.name)

if datasets:
    documents = datasets[0].list_documents(page=1, page_size=20)
    print(f"Found {len(documents)} documents")
```

The SDK also exposes dataset, document, chunk, chat, session, agent, and memory
operations through `RAGFlow` and its returned resource objects. Read-only list
calls do not create content. Uploading or parsing documents, retrieval with
embedding, and model-backed chat depend on the configured
RAGFlow services; check the provider's billing and your test budget before
calling those operations. Use an isolated tenant and uniquely named test
resources for writes, and delete only resources created by the test.

The pinned package version is declared in this directory's `pyproject.toml`.
