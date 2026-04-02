# DEEPDOC SUBTREE

## OVERVIEW
`deepdoc/` handles document parsing and vision/OCR/layout recognition.

## WHERE TO LOOK
- Format parsers: `deepdoc/parser/*.py`
- OCR/layout/table models: `deepdoc/vision/*.py`
- Resume-specific parser logic: `deepdoc/parser/resume/`

## CONVENTIONS
- Keep parser output contracts consistent with existing parser modules.
- Reuse shared utility/model loading patterns instead of parser-local copies.
- Separate parsing logic (`parser/`) from recognition/inference logic (`vision/`).

## ANTI-PATTERNS
- Do not couple parsers directly to API route semantics.
- Do not add provider keys/secrets into parser code.
- Do not bypass existing model path/config resolution utilities.

## COMMANDS
```bash
export PYTHONPATH=$(pwd)
python deepdoc/vision/t_ocr.py --help
python deepdoc/vision/t_recognizer.py --help
```

## NOTES
- `deepdoc/parser/pdf_parser.py` is a high-impact hotspot; prefer small targeted edits.
- Keep parser output shape stable to avoid downstream chunk/retrieval regressions.
