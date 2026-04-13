## MCP Tool Matrix Test

- **mcp_url**: `http://127.0.0.1:9382/mcp/`
- **dataset_id**: `e8c6fbc6fd0211f0b5f2ac1f6b488f57`
- **document_id**: `a0f94de8fd0311f09c08ac1f6b488f57`
- **chunk_id**: ``

### Results

- **ragflow_list_datasets**: PASS (17ms)
  - text: `{"code": 0, "data": [{"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:08:58 GMT", "create_time": 1769684938561, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp `
- **ragflow_create_dataset**: PASS (19ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:14:07 GMT", "create_time": 1769685247524, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "created by mcp t`
- **ragflow_update_dataset**: PASS (15ms)
  - text: `{"code": 0, "data": {"avatar": null, "chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:08:58 GMT", "create_time": 1769684938561, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "description": "updated by mcp m`
- **ragflow_list_documents**: PASS (18ms)
  - text: `{"code": 0, "data": {"docs": [{"chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:08:58 GMT", "create_time": 1769684938603, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "e8c6fbc6fd0211f0b5f2ac1`
- **ragflow_upload_documents**: PASS (33ms)
  - text: `{"code": 0, "data": [{"chunk_method": "naive", "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "e8c6fbc6fd0211f0b5f2ac1f6b488f57", "id": "a0f94de8fd0311f09c08ac1f6b488f57", "location": "ragflow-mcp-matrix-thcle4sk.txt", "nam`
- **ragflow_update_document**: PASS (27ms)
  - text: `{"code": 0, "data": {"chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:14:07 GMT", "create_time": 1769685247590, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "e8c6fbc6fd0211f0b5f2ac1f6b488f57"`
- **ragflow_download_document**: PASS (24ms)
  - text: `{"filename": "updated-1769685247.txt", "bytes": 40}`
  - embedded_blob: yes
- **ragflow_parse_documents**: PASS (36ms)
  - text: `{"code": 0}`
- **ragflow_stop_parsing_documents**: PASS (21ms)
  - text: `{"code": 0}`
- **ragflow_list_chunks**: PASS (24ms)
  - text: `{"code": 0, "data": {"chunks": [], "doc": {"chunk_count": 0, "chunk_method": "naive", "create_date": "Thu, 29 Jan 2026 19:14:07 GMT", "create_time": 1769685247590, "created_by": "158a1dbeba3711f0bb69ac1f6b488f57", "dataset_id": "e8c6fbc6fd0`
- **ragflow_add_chunk**: FAIL (2162ms)
  - isError: true
  - text: `ragflow add_chunk failed: TypeError("'NoneType' object is not iterable")`
- **ragflow_delete_chunks**: FAIL (8ms)
  - isError: true
  - text: `Deleting all chunks requires confirm='DELETE_CHUNKS'`
- **ragflow_retrieval**: FAIL (25ms)
  - isError: true
  - text: `No dataset has parsed chunks (chunk_count=0). Run `ragflow_parse_documents` and ensure the embedding model is configured/working, then retry retrieval. dataset_ids_checked=['e8c6fbc6fd0211f0b5f2ac1f6b488f57']`
- **ragflow_create_chat_assistant**: PASS (20ms)
  - text: `{"code": 0, "data": {"avatar": "", "create_date": "Thu, 29 Jan 2026 19:14:09 GMT", "create_time": 1769685249943, "dataset_ids": [], "description": "A helpful Assistant", "do_refer": "1", "id": "a25ffacefd0311f09428ac1f6b488f57", "language":`
- **ragflow_list_chat_assistants**: PASS (15ms)
  - text: `{"code": 0, "data": [{"avatar": "", "create_date": "Thu, 29 Jan 2026 19:14:09 GMT", "create_time": 1769685249943, "datasets": [], "description": "A helpful Assistant", "do_refer": "1", "id": "a25ffacefd0311f09428ac1f6b488f57", "language": "`
- **ragflow_create_session_with_chat_assistant**: PASS (16ms)
  - text: `{"code": 0, "data": {"chat_id": "a25ffacefd0311f09428ac1f6b488f57", "create_date": "Thu, 29 Jan 2026 19:14:09 GMT", "create_time": 1769685249976, "id": "a2654808fd0311f0bdedac1f6b488f57", "messages": [{"content": "Hi! I'm your assistant. Wh`
- **ragflow_list_sessions_with_chat_assistant**: PASS (14ms)
  - text: `{"code": 0, "data": [{"chat_id": "a25ffacefd0311f09428ac1f6b488f57", "create_date": "Thu, 29 Jan 2026 19:14:09 GMT", "create_time": 1769685249976, "id": "a2654808fd0311f0bdedac1f6b488f57", "messages": [{"content": "Hi! I'm your assistant. W`
- **ragflow_update_session_with_chat_assistant**: PASS (13ms)
  - text: `{"code": 0}`
- **ragflow_delete_documents**: FAIL (6ms)
  - isError: true
  - text: `ragflow_delete_documents is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`
- **ragflow_delete_datasets**: FAIL (6ms)
  - isError: true
  - text: `ragflow_delete_datasets is disabled. Set RAGFLOW_MCP_ALLOW_DESTRUCTIVE_TOOLS=true to enable.`

### Raw JSON output

- `/home/xiaozhou/Projects/ragflow/mcp_test/2026-01-29_tool_matrix_v3.json`
