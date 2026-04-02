## MCP Integration Test (2026-02-03)

### Summary

- **result**: PASS
- **run id**: `integration_20260203T111439Z`
- **mcp_url**: `http://127.0.0.1:9382/mcp/`
- **web_base_url**: `http://127.0.0.1:9380`
- **dataset_id**: `898f455800f111f19dfaac1f6b488f57`
- **test_files**:
  - `test_files/csv.csv`
  - `test_files/figure.png`
  - `test_files/pdf.pdf`
  - `test_files/word.docx`

### What was validated

- **Dataset**: create + list
- **Document lifecycle (each file)**: upload → list → parse (poll to DONE) → list_chunks → add_chunk → update_chunk → retrieval → update_document → download_document
- **Chat**: create_chat_assistant → list_chat_assistants → create_session → list_sessions → update_session → sessions_ask
- **Annotations (web tools)**: create_kb → upload_documents → create_highlight + create_comment → list_annotations → update_annotation → delete_annotation

### Notes

- This run previously failed on `pdf.pdf` when the backend tried to use a region-blocked `image2text_model` (403). In this run, `pdf.pdf` parsing completed successfully.

### Artifacts

- **log**: `integration_20260203T111439Z.log`
- **report (md)**: `integration_20260203T111439Z.md`
- **raw json**: `integration_20260203T111439Z.json`

