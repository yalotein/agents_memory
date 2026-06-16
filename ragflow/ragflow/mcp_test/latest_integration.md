## MCP Integration Test

- **mcp_url**: `http://127.0.0.1:9382/mcp/`
- **web_base_url**: `http://127.0.0.1:9380`
- **dataset_id**: `9b2bcba4fd5b11f0bf3cac1f6b488f57`
- **document_id**: `9b376996fd5b11f08be0ac1f6b488f57`
- **ok**: `False`

### Steps

- **web_get_or_create_authorization**: PASS (506ms)
- **mcp_list_tools**: PASS (10ms)
- **ragflow_create_dataset**: PASS (32ms)
- **ragflow_upload_documents**: PASS (83ms)
- **ragflow_list_documents**: PASS (39ms)
- **ragflow_parse_documents**: PASS (184ms)
- **ragflow_list_chunks**: PASS (753ms)
- **ragflow_add_chunk**: PASS (1844ms)
- **ragflow_update_chunk**: PASS (2185ms)
- **ragflow_retrieval**: PASS (2288ms)
- **exception**: FAIL (Nonems)
  - error: `ExceptionGroup('unhandled errors in a TaskGroup', [ExceptionGroup('unhandled errors in a TaskGroup', [TypeError("object of type 'NoneType' has no len()")])])`

### Raw JSON output

- `ragflow/mcp_test/latest_integration.json`
