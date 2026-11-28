#!/usr/bin/env python3
"""Parse a tiny generated PDF through Aliyun Docmind with the keys in secrets.env.

Prints DOCMIND_OK / DOCMIND_FAIL only. Never prints keys or signed URLs. The
PDF holds harmless text made here, so nothing sensitive is uploaded.

    /path/to/envs/ragflow/bin/python scripts/test_docmind.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "ragflow"))


def _load_secrets(path: Path) -> None:
    for line in path.read_text().splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            os.environ[k] = v


def _tiny_pdf() -> bytes:
    stream = b"BT /F1 24 Tf 72 700 Td (Docmind key test. Revenue grew in the third quarter.) Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font "
            b"<< /F1 5 0 R >> >> >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1,
        xref,
    )


def main() -> int:
    _load_secrets(ROOT / "secrets.env")
    from deepdoc.parser.docmind_parser import DocmindParser

    parser = DocmindParser(
        os.environ.get("DOCMIND_ACCESS_KEY_ID", ""),
        os.environ.get("DOCMIND_ACCESS_KEY_SECRET", ""),
        os.environ.get("DOCMIND_ENDPOINT", ""),
        llm_enhancement=os.environ.get("DOCMIND_LLM_ENHANCEMENT", "0").strip().lower()
        in {"1", "true", "yes", "on"},
    )
    try:
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "docmind-key-test.pdf"
            pdf.write_bytes(_tiny_pdf())
            sections, _ = parser.parse_pdf(str(pdf))
        text = " ".join(s[0] for s in sections)
        assert "Revenue" in text, "expected text not found in parsed sections"
    except Exception as exc:
        print(f"DOCMIND_FAIL {type(exc).__name__}: {str(exc)[:160]}")
        return 1
    print(f"DOCMIND_OK sections={len(sections)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
