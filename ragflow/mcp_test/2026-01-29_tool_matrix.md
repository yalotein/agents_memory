## MCP Tool Matrix Test

- **mcp_url**: `http://127.0.0.1:9382/mcp/`
- **dataset_id**: `23c79028fc9a11f09a86ac1f6b488f57`
- **document_id**: `079a9ed8fca211f0a194ac1f6b488f57`
- **chunk_id**: ``

### Results

- **ragflow_list_datasets**: PASS (19ms)
  - text: `{"code": 0, "data": [{"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:39:00 GMT", "create_time": 1769639940394, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp `
- **ragflow_create_dataset**: PASS (22ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 07:35:29 GMT", "create_time": 1769643329021, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp t`
- **ragflow_update_dataset**: PASS (19ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:39:00 GMT", "create_time": 1769639940394, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "updated by mcp m`
- **ragflow_list_documents**: PASS (18ms)
  - text: `{"code": 0, "data": {"docs": [], "total": 0}}`
- **ragflow_upload_documents**: PASS (37ms)
  - text: `{"code": 0, "data": [{"chunk_method": "naive", "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "23c79028fc9a11f09a86ac1f6b488f57", "id": "079a9ed8fca211f0a194ac1f6b488f57", "location": "ragflow-mcp-matrix-dcqahp2q.txt", "nam`
- **ragflow_download_document**: PASS (20ms)
  - text: `{"filename": "ragflow-mcp-matrix-dcqahp2q.txt", "bytes": 40}`
  - embedded_blob: yes
- **ragflow_parse_documents**: PASS (32ms)
  - text: `{"code": 0}`
- **ragflow_stop_parsing_documents**: PASS (23ms)
  - text: `{"code": 0}`
- **ragflow_list_chunks**: PASS (17ms)
  - text: `{"code": 0, "data": {"chunks": [], "doc": {"chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 07:35:29 GMT", "create_time": 1769643329096, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "23c79028fc9`
- **ragflow_add_chunk**: FAIL (923ms)
  - isError: true
  - text: `ragflow add_chunk failed: TypeError("'NoneType' object is not iterable")`
- **ragflow_delete_chunks**: FAIL (7ms)
  - isError: true
  - text: `Deleting all chunks requires confirm='DELETE_CHUNKS'`
- **ragflow_retrieval**: FAIL (19ms)
  - isError: true
  - text: `No dataset has parsed chunks (chunk_count=0). Run `ragflow_parse_documents` and ensure the embedding model is configured/working, then retry retrieval. dataset_ids_checked=['23c79028fc9a11f09a86ac1f6b488f57']`
- **ragflow_delete_documents**: FAIL (6ms)
  - isError: true
  - text: `ragflow_delete_documents is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`
- **ragflow_delete_datasets**: FAIL (5ms)
  - isError: true
  - text: `ragflow_delete_datasets is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`

### Raw JSON output

- `/home/xiaozhou/Projects/ragflow/mcp_test/2026-01-29_tool_matrix.json`
