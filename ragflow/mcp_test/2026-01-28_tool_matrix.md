## MCP Tool Matrix Test

- **mcp_url**: `http://127.0.0.1:9382/mcp/`
- **dataset_id**: `14bca154fc9a11f09b5aac1f6b488f57`
- **document_id**: `23d44da4fc9a11f0934eac1f6b488f57`
- **chunk_id**: ``

### Results

- **ragflow_list_datasets**: PASS (18ms)
  - text: `{"code": 0, "data": [{"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:38:35 GMT", "create_time": 1769639915156, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp `
- **ragflow_create_dataset**: PASS (22ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:39:00 GMT", "create_time": 1769639940394, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp t`
- **ragflow_update_dataset**: PASS (20ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:38:35 GMT", "create_time": 1769639915156, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "updated by mcp m`
- **ragflow_list_documents**: PASS (20ms)
  - text: `{"code": 0, "data": {"docs": [], "total": 0}}`
- **ragflow_upload_documents**: PASS (42ms)
  - text: `{"code": 0, "data": [{"chunk_method": "naive", "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "14bca154fc9a11f09b5aac1f6b488f57", "id": "23d44da4fc9a11f0934eac1f6b488f57", "location": "ragflow-mcp-matrix-519p33lb.txt", "nam`
- **ragflow_download_document**: PASS (27ms)
  - text: `{"filename": "ragflow-mcp-matrix-519p33lb.txt", "bytes": 40}`
  - embedded_blob: yes
- **ragflow_parse_documents**: PASS (35ms)
  - text: `{"code": 0}`
- **ragflow_stop_parsing_documents**: PASS (25ms)
  - text: `{"code": 0}`
- **ragflow_list_chunks**: PASS (23ms)
  - text: `{"code": 0, "data": {"chunks": [], "doc": {"chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 06:39:00 GMT", "create_time": 1769639940476, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "14bca154fc9`
- **ragflow_add_chunk**: FAIL (973ms)
  - isError: true
  - text: `ragflow add_chunk failed: TypeError("'NoneType' object is not iterable")`
- **ragflow_delete_chunks**: FAIL (8ms)
  - isError: true
  - text: `Deleting all chunks requires confirm='DELETE_CHUNKS'`
- **ragflow_retrieval**: FAIL (911ms)
  - isError: true
  - text: `[TextContent(type='text', text='TypeError("\'NoneType\' object is not subscriptable")', annotations=None, meta=None)]`
- **ragflow_delete_documents**: FAIL (7ms)
  - isError: true
  - text: `ragflow_delete_documents is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`
- **ragflow_delete_datasets**: FAIL (5ms)
  - isError: true
  - text: `ragflow_delete_datasets is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`

### Raw JSON output

- `/home/xiaozhou/Projects/ragflow/mcp_test/2026-01-28_tool_matrix.json`
