from io import BytesIO

from pptx import Presentation

from deepdoc.parser.ppt_parser import RAGFlowPptParser


def _presentation_fixture() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    text_box = slide.shapes.add_textbox(0, 0, 5_000_000, 1_000_000)
    text_box.text = "Quarterly results\nRevenue increased 12 percent"
    table = slide.shapes.add_table(2, 2, 0, 1_200_000, 5_000_000, 1_000_000).table
    table.cell(0, 0).text = "Region"
    table.cell(0, 1).text = "Revenue"
    table.cell(1, 0).text = "North"
    table.cell(1, 1).text = "120"

    second = presentation.slides.add_slide(presentation.slide_layouts[6])
    second.shapes.add_textbox(0, 0, 5_000_000, 1_000_000).text = "Risk notes"

    stream = BytesIO()
    presentation.save(stream)
    return stream.getvalue()


def test_presentation_parser_extracts_slide_text_and_table_rows():
    parser = RAGFlowPptParser()

    result = parser(_presentation_fixture(), from_page=0, to_page=2)

    assert len(result) == 2
    assert "Quarterly results" in result[0]
    assert "Revenue increased 12 percent" in result[0]
    assert "Region: North; Revenue: 120" in result[0]
    assert result[1].strip() == "Risk notes"


def test_presentation_parser_respects_half_open_slide_range():
    parser = RAGFlowPptParser()

    result = parser(_presentation_fixture(), from_page=1, to_page=2)

    assert result == ["Risk notes"]
