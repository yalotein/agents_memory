"""Run deterministic RAGFlow parser chunk smokes across eleven templates.

Requires the locked RAGFlow Python runtime and NLTK WordNet data discoverable
through NLTK_DATA. Uses in-memory fixtures and local parser implementations;
does not call model/provider services or persist chunks.
"""

from __future__ import annotations

import json
import sys
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ragflow"))

from rag.app import book, email, laws, manual, naive, one, paper, presentation, qa, table, tag


def _noop_callback(*_args, **_kwargs):
    pass


def _tag_fixture() -> dict[str, object]:
    chunks = tag.chunk(
        "facts.csv",
        b"How to reset password\taccount,security\nUse MFA\taccount.security\n",
        lang="English",
        callback=_noop_callback,
    )
    expected_labels = [["account", "security"], ["account_security"]]
    if len(chunks) != 2 or [chunk["tag_kwd"] for chunk in chunks] != expected_labels:
        raise AssertionError(f"Tag parser mismatch: {chunks!r}")
    if chunks[0]["content_with_weight"].strip() != "How to reset password":
        raise AssertionError(f"Tag parser question text mismatch: {chunks[0]!r}")
    return {"chunks": len(chunks), "labels": expected_labels}


def _email_fixture() -> dict[str, object]:
    message = EmailMessage()
    message["Subject"] = "QA status"
    message["From"] = "sender@example.invalid"
    message["To"] = "reader@example.invalid"
    message.set_content("The isolated parser smoke is ready.")
    chunks = email.chunk(
        "status.eml",
        message.as_bytes(),
        lang="English",
        callback=_noop_callback,
        parser_config={"chunk_token_num": 128, "delimiter": "\n"},
    )
    content = [chunk.get("content_with_weight", "") for chunk in chunks]
    if not any("QA status" in item for item in content):
        raise AssertionError(f"Email parser omitted its subject: {content!r}")
    if not any("isolated parser smoke is ready" in item for item in content):
        raise AssertionError(f"Email parser omitted its body: {content!r}")
    return {"chunks": len(chunks), "subject_and_body_present": True}


def _table_fixture() -> dict[str, object]:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["city", "population"])
    sheet.append(["Sampletown", 12345])
    stream = BytesIO()
    workbook.save(stream)
    chunks = table.chunk(
        "cities.xlsx",
        stream.getvalue(),
        lang="English",
        callback=_noop_callback,
        parser_config={
            "table_column_mode": "manual",
            "table_column_roles": {"city": "indexing", "population": "metadata"},
        },
    )
    if len(chunks) != 1:
        raise AssertionError(f"Table parser expected one row chunk, got {len(chunks)}")
    chunk = chunks[0]
    if chunk.get("content_with_weight") != "- city: Sampletown":
        raise AssertionError(f"Table indexing role mismatch: {chunk!r}")
    if chunk.get("population_long") != 12345:
        raise AssertionError(f"Table metadata role mismatch: {chunk!r}")
    return {
        "chunks": len(chunks),
        "indexed_text": chunk["content_with_weight"],
        "metadata_population": chunk["population_long"],
    }


def _naive_text_fixture() -> dict[str, object]:
    chunks = naive.chunk(
        "notes.txt",
        b"First paragraph.\nSecond paragraph mentions parser smoke.\n",
        lang="English",
        callback=_noop_callback,
        parser_config={
            "chunk_token_num": 128,
            "delimiter": "\n",
            "analyze_hyperlink": False,
        },
    )
    content = [chunk.get("content_with_weight", "") for chunk in chunks]
    if not any("First paragraph." in item for item in content):
        raise AssertionError(f"Naive TXT parser omitted the first paragraph: {content!r}")
    if not any("Second paragraph mentions parser smoke." in item for item in content):
        raise AssertionError(f"Naive TXT parser omitted the second paragraph: {content!r}")
    return {"chunks": len(chunks), "both_paragraphs_present": True}


def _additional_template_fixtures() -> dict[str, dict[str, object]]:
    marker = "QA_ONLY_PARSER_MARKER_2026-10-14"
    fixtures = {
        "Book": (
            book,
            "book.txt",
            f"Chapter One\n{marker} book passage about safe installation.",
            "English",
        ),
        "Laws": (
            laws,
            "laws.txt",
            f"Article 1\n{marker} shall preserve the original source.",
            "English",
        ),
        "One": (
            one,
            "one.txt",
            f"First line {marker}\nSecond line remains in order.",
            "English",
        ),
        "QA": (
            qa,
            "qa.txt",
            f"Question about {marker}?\tAnswer preserves the requested details.",
            "English",
        ),
    }
    results: dict[str, dict[str, object]] = {}
    for name, (module, filename, text, language) in fixtures.items():
        chunks = module.chunk(
            filename,
            text.encode(),
            lang=language,
            callback=_noop_callback,
            parser_config={
                "chunk_token_num": 256,
                "delimiter": "\n",
                "layout_recognize": "DeepDOC",
            },
        )
        serialized = "\n".join(str(chunk.get("content_with_weight", chunk)) for chunk in chunks)
        if not chunks or marker not in serialized:
            raise AssertionError(f"{name} parser lost the unique fixture marker: {chunks!r}")
        results[name] = {"chunks": len(chunks), "marker_preserved": True}

    document = Document()
    document.add_heading("Deployment Steps", level=1)
    document.add_paragraph(f"{marker} manual must retain numbered instructions.")
    stream = BytesIO()
    document.save(stream)
    manual_chunks = manual.chunk(
        "manual.docx", stream.getvalue(), lang="English", callback=_noop_callback
    )
    serialized = "\n".join(str(chunk.get("content_with_weight", chunk)) for chunk in manual_chunks)
    if not manual_chunks or marker not in serialized:
        raise AssertionError(f"Manual parser lost the unique DOCX marker: {manual_chunks!r}")
    results["Manual"] = {"chunks": len(manual_chunks), "marker_preserved": True}

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    title = slide.shapes.title
    if title is not None:
        title.text = "Parser Acceptance Fixture"
    textbox = slide.shapes.add_textbox(0, 0, 6_000_000, 1_000_000)
    textbox.text_frame.text = f"{marker} presentation page must retain this text."
    pptx_stream = BytesIO()
    deck.save(pptx_stream)
    presentation_chunks = presentation.chunk(
        "acceptance.pptx",
        pptx_stream.getvalue(),
        lang="English",
        callback=_noop_callback,
        parser_config={"layout_recognize": "DeepDOC"},
    )
    serialized = "\n".join(
        str(chunk.get("content_with_weight", chunk)) for chunk in presentation_chunks
    )
    if not presentation_chunks or marker not in serialized:
        raise AssertionError(
            f"Presentation parser lost the unique PPTX marker: {presentation_chunks!r}"
        )
    results["Presentation"] = {
        "chunks": len(presentation_chunks),
        "marker_preserved": True,
    }

    pdf_stream = BytesIO()
    pdf_canvas = canvas.Canvas(pdf_stream)
    pdf_canvas.drawString(72, 750, "Paper parser fixture")
    pdf_canvas.drawString(72, 720, f"{marker} plain text section survives.")
    pdf_canvas.save()
    paper_chunks = paper.chunk(
        "acceptance-paper.pdf",
        pdf_stream.getvalue(),
        lang="English",
        callback=_noop_callback,
        parser_config={"layout_recognize": "Plain Text", "chunk_token_num": 128},
    )
    serialized = "\n".join(str(chunk.get("content_with_weight", chunk)) for chunk in paper_chunks)
    if not paper_chunks or marker not in serialized:
        raise AssertionError(f"Paper parser lost the unique PDF marker: {paper_chunks!r}")
    results["Paper"] = {"chunks": len(paper_chunks), "marker_preserved": True}
    return results


def main() -> None:
    print(
        json.dumps(
            {
                "status": "PASS",
                "Tag": _tag_fixture(),
                "Email": _email_fixture(),
                "Table": _table_fixture(),
                "NaiveTXT": _naive_text_fixture(),
                "AdditionalTemplates": _additional_template_fixtures(),
                "provider_calls": 0,
                "persistence": "none",
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
