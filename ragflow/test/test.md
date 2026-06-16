# Interface Test Report

- Generated: 2025-12-10 14:55:14 UTC
- Total calls: 28

## Annotation - Create

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -X POST http://127.0.0.1:9380/v1/document/annotations -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "a8ee7b16d5d711f0bc53ac1f6b488f57", "type": "comment", "text": "Auto note for csv.csv", "page": 1, "content": "interface-test", "positions": [{"x": 0, "y": 0, "width": 10, "height": 10}]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.023 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"id":"b1096414d5d711f0865bac1f6b488f57"},"message":"success"} | `20251210145121_462064_csv.csv_annotation_create.log` |
| figure.png | `curl -sS -X POST http://127.0.0.1:9380/v1/document/annotations -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "dacf4cdcd5d711f0a2aeac1f6b488f57", "type": "comment", "text": "Auto note for figure.png", "page": 1, "content": "interface-test", "positions": [{"x": 0, "y": 0, "width": 10, "height": 10}]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.032 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"id":"e2fad6c4d5d711f0bcd9ac1f6b488f57"},"message":"success"} | `20251210145245_282408_figure.png_annotation_create.log` |
| pdf.pdf | `curl -sS -X POST http://127.0.0.1:9380/v1/document/annotations -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "f6211704d5d711f0bf07ac1f6b488f57", "type": "comment", "text": "Auto note for pdf.pdf", "page": 1, "content": "interface-test", "positions": [{"x": 0, "y": 0, "width": 10, "height": 10}]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.036 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"id":"164721f4d5d811f08cd7ac1f6b488f57"},"message":"success"} | `20251210145411_326130_pdf.pdf_annotation_create.log` |
| word.docx | `curl -sS -X POST http://127.0.0.1:9380/v1/document/annotations -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "2eb78d00d5d811f095e8ac1f6b488f57", "type": "comment", "text": "Auto note for word.docx", "page": 1, "content": "interface-test", "positions": [{"x": 0, "y": 0, "width": 10, "height": 10}]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.030 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"id":"33db7b5cd5d811f0974aac1f6b488f57"},"message":"success"} | `20251210145500_966935_word.docx_annotation_create.log` |

## Annotation - Delete

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -X DELETE http://127.0.0.1:9380/v1/document/annotations/b1096414d5d711f0865bac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "a8ee7b16d5d711f0bc53ac1f6b488f57"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.032 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145122_374334_csv.csv_annotation_delete.log` |
| figure.png | `curl -sS -X DELETE http://127.0.0.1:9380/v1/document/annotations/e2fad6c4d5d711f0bcd9ac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "dacf4cdcd5d711f0a2aeac1f6b488f57"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.034 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145246_114220_figure.png_annotation_delete.log` |
| pdf.pdf | `curl -sS -X DELETE http://127.0.0.1:9380/v1/document/annotations/164721f4d5d811f08cd7ac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "f6211704d5d711f0bf07ac1f6b488f57"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.037 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145412_252696_pdf.pdf_annotation_delete.log` |
| word.docx | `curl -sS -X DELETE http://127.0.0.1:9380/v1/document/annotations/33db7b5cd5d811f0974aac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "2eb78d00d5d811f095e8ac1f6b488f57"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.032 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145501_864686_word.docx_annotation_delete.log` |

## Annotation - List

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS 'http://127.0.0.1:9380/v1/document/annotations?doc_id=a8ee7b16d5d711f0bc53ac1f6b488f57' -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.032 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"annotations":[],"total":0},"message":"success"} | `20251210145121_759124_csv.csv_annotation_list.log` |
| figure.png | `curl -sS 'http://127.0.0.1:9380/v1/document/annotations?doc_id=dacf4cdcd5d711f0a2aeac1f6b488f57' -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.031 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"annotations":[],"total":0},"message":"success"} | `20251210145245_561217_figure.png_annotation_list.log` |
| pdf.pdf | `curl -sS 'http://127.0.0.1:9380/v1/document/annotations?doc_id=f6211704d5d711f0bf07ac1f6b488f57' -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.030 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"annotations":[],"total":0},"message":"success"} | `20251210145411_611486_pdf.pdf_annotation_list.log` |
| word.docx | `curl -sS 'http://127.0.0.1:9380/v1/document/annotations?doc_id=2eb78d00d5d811f095e8ac1f6b488f57' -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.031 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":{"annotations":[],"total":0},"message":"success"} | `20251210145501_291196_word.docx_annotation_list.log` |

## Annotation - Update

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -X PUT http://127.0.0.1:9380/v1/document/annotations/b1096414d5d711f0865bac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "a8ee7b16d5d711f0bc53ac1f6b488f57", "text": "Updated note for csv.csv", "page": 2}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.027 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145122_084356_csv.csv_annotation_update.log` |
| figure.png | `curl -sS -X PUT http://127.0.0.1:9380/v1/document/annotations/e2fad6c4d5d711f0bcd9ac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "dacf4cdcd5d711f0a2aeac1f6b488f57", "text": "Updated note for figure.png", "page": 2}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.028 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145245_830732_figure.png_annotation_update.log` |
| pdf.pdf | `curl -sS -X PUT http://127.0.0.1:9380/v1/document/annotations/164721f4d5d811f08cd7ac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "f6211704d5d711f0bf07ac1f6b488f57", "text": "Updated note for pdf.pdf", "page": 2}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.026 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145411_954714_pdf.pdf_annotation_update.log` |
| word.docx | `curl -sS -X PUT http://127.0.0.1:9380/v1/document/annotations/33db7b5cd5d811f0974aac1f6b488f57 -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_id": "2eb78d00d5d811f095e8ac1f6b488f57", "text": "Updated note for word.docx", "page": 2}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.026 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":false,"message":"success"} | `20251210145501_573657_word.docx_annotation_update.log` |

## Conversation - Ask

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -N --no-keepalive -X POST --no-buffer --max-time 120 http://127.0.0.1:9380/v1/conversation/ask -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Cookie: session=yuk_hfo4OAm_8U1kH0QpNi36uz_v5jmfZG_MqMW2Ca8' -H 'Content-Type: application/json' -d '{"question": "Summarize the document just uploaded (csv.csv).", "kb_ids": ["a8d491d8d5d711f083b5ac1f6b488f57"]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 68.546 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | data:{"code": 0, "message": "", "data": {"answer": "以下", "reference": {}}} data:{"code": 0, "message": "", "data": {"answer": "以下是", "reference": {}}} data:{"co… | `20251210145231_194590_csv.csv_conversation_ask.log` |
| figure.png | `curl -sS -N --no-keepalive -X POST --no-buffer --max-time 120 http://127.0.0.1:9380/v1/conversation/ask -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Cookie: session=yuk_hfo4OAm_8U1kH0QpNi36uz_v5jmfZG_MqMW2Ca8' -H 'Content-Type: application/json' -d '{"question": "Summarize the document just uploaded (figure.png).", "kb_ids": ["a8d491d8d5d711f083b5ac1f6b488f57"]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 30.603 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | data:{"code": 0, "message": "", "data": {"answer": "-", "reference": {}}} data:{"code": 0, "message": "", "data": {"answer": "- What", "reference": {}}} data:{"… | `20251210145316_973136_figure.png_conversation_ask.log` |
| pdf.pdf | `curl -sS -N --no-keepalive -X POST --no-buffer --max-time 120 http://127.0.0.1:9380/v1/conversation/ask -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Cookie: session=yuk_hfo4OAm_8U1kH0QpNi36uz_v5jmfZG_MqMW2Ca8' -H 'Content-Type: application/json' -d '{"question": "Summarize the document just uploaded (pdf.pdf).", "kb_ids": ["a8d491d8d5d711f083b5ac1f6b488f57"]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 39.419 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | data:{"code": 0, "message": "", "data": {"answer": "Summary", "reference": {}}} data:{"code": 0, "message": "", "data": {"answer": "Summary of", "reference": {}… | `20251210145451_938003_pdf.pdf_conversation_ask.log` |
| word.docx | `curl -sS -N --no-keepalive -X POST --no-buffer --max-time 120 http://127.0.0.1:9380/v1/conversation/ask -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Cookie: session=yuk_hfo4OAm_8U1kH0QpNi36uz_v5jmfZG_MqMW2Ca8' -H 'Content-Type: application/json' -d '{"question": "Summarize the document just uploaded (word.docx).", "kb_ids": ["a8d491d8d5d711f083b5ac1f6b488f57"]}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 12.002 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | data:{"code": 0, "message": "", "data": {"answer": "Sorry", "reference": {}}} data:{"code": 0, "message": "", "data": {"answer": "Sorry,", "reference": {}}} dat… | `20251210145514_126270_word.docx_conversation_ask.log` |

## Document Upload

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -X POST http://127.0.0.1:9380/v1/document/upload -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -F kb_id=a8d491d8d5d711f083b5ac1f6b488f57 -F file=@/home/xiaozhou/Projects/test_files/csv.csv -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.057 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 1, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 1, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":[{"created_by":"a8c1da3ed5d711f0ad44ac1f6b488f57","id":"a8ee7b16d5d711f0bc53ac1f6b488f57","kb_id":"a8d491d8d5d711f083b5ac1f6b488f57","location"… | `20251210145107_886822_csv.csv_upload.log` |
| figure.png | `curl -sS -X POST http://127.0.0.1:9380/v1/document/upload -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -F kb_id=a8d491d8d5d711f083b5ac1f6b488f57 -F file=@/home/xiaozhou/Projects/test_files/figure.png -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.128 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":[{"created_by":"a8c1da3ed5d711f0ad44ac1f6b488f57","id":"dacf4cdcd5d711f0a2aeac1f6b488f57","kb_id":"a8d491d8d5d711f083b5ac1f6b488f57","location"… | `20251210145231_640647_figure.png_upload.log` |
| pdf.pdf | `curl -sS -X POST http://127.0.0.1:9380/v1/document/upload -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -F kb_id=a8d491d8d5d711f083b5ac1f6b488f57 -F file=@/home/xiaozhou/Projects/test_files/pdf.pdf -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.310 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":[{"created_by":"a8c1da3ed5d711f0ad44ac1f6b488f57","id":"f6211704d5d711f0bf07ac1f6b488f57","kb_id":"a8d491d8d5d711f083b5ac1f6b488f57","location"… | `20251210145317_546759_pdf.pdf_upload.log` |
| word.docx | `curl -sS -X POST http://127.0.0.1:9380/v1/document/upload -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -F kb_id=a8d491d8d5d711f083b5ac1f6b488f57 -F file=@/home/xiaozhou/Projects/test_files/word.docx -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.085 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":[{"created_by":"a8c1da3ed5d711f0ad44ac1f6b488f57","id":"2eb78d00d5d811f095e8ac1f6b488f57","kb_id":"a8d491d8d5d711f083b5ac1f6b488f57","location"… | `20251210145452_359190_word.docx_upload.log` |

## OCR / Parse

| File | Command | Status | Duration (s) | CPU (s) | Memory (MB) | GPU Snapshot | Output | Log |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| csv.csv | `curl -sS -X POST http://127.0.0.1:9380/v1/document/run -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_ids": ["a8ee7b16d5d711f0bc53ac1f6b488f57"], "run": "running"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.024 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":true,"message":"success"} | `20251210145108_155210_csv.csv_parse.log` |
| figure.png | `curl -sS -X POST http://127.0.0.1:9380/v1/document/run -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_ids": ["dacf4cdcd5d711f0a2aeac1f6b488f57"], "run": "running"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.028 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":true,"message":"success"} | `20251210145231_921497_figure.png_parse.log` |
| pdf.pdf | `curl -sS -X POST http://127.0.0.1:9380/v1/document/run -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_ids": ["f6211704d5d711f0bf07ac1f6b488f57"], "run": "running"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.027 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":true,"message":"success"} | `20251210145317_851124_pdf.pdf_parse.log` |
| word.docx | `curl -sS -X POST http://127.0.0.1:9380/v1/document/run -H 'Authorization: ImE4YmFjYWYwZDVkNzExZjBhZDQ0YWMxZjZiNDg4ZjU3Ig.aTmI2w.JUDspEW9siCPa7d283j0x62LpHY' -H 'Content-Type: application/json' -d '{"doc_ids": ["2eb78d00d5d811f095e8ac1f6b488f57"], "run": "running"}' -w '
__CURL_HTTP_STATUS__%{http_code}'` | 200 | 0.029 | 0.000 | 0.000 | before:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] after:[0, 0, 887
1, 0, 677
2, 0, 679
3, 0, 677
4, 0, 677
5, 0, 677
6, 0, 679] | {"code":0,"data":true,"message":"success"} | `20251210145452_644012_word.docx_parse.log` |
