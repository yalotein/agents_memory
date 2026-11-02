from types import SimpleNamespace

from deepdoc.parser.pdf_parser import RAGFlowPdfParser


def test_native_pdf_table_html_preserves_merged_and_regular_cells():
    rows = [
        SimpleNamespace(cells=[(0, 0, 300, 30), None, None]),
        SimpleNamespace(cells=[(0, 30, 100, 60), (100, 30, 200, 60), (200, 30, 300, 60)]),
        SimpleNamespace(cells=[(0, 60, 100, 90), (100, 60, 200, 90), (200, 60, 300, 90)]),
        SimpleNamespace(cells=[(0, 90, 100, 120), (100, 90, 200, 120), (200, 90, 300, 120)]),
    ]
    table = SimpleNamespace(
        rows=rows,
        extract=lambda: [
            ["Merged heading", None, None],
            ["ID", "PRODUCT", "COUNT"],
            ["001", "ALPHA", "17"],
            ["002", None, "23"],
        ],
    )

    rendered = RAGFlowPdfParser._pdf_table_html_rows(table)

    assert rendered == [
        '<tr><td colspan="3">Merged heading</td></tr>',
        "<tr><td>ID</td><td>PRODUCT</td><td>COUNT</td></tr>",
        "<tr><td>001</td><td>ALPHA</td><td>17</td></tr>",
        "<tr><td>002</td><td></td><td>23</td></tr>",
    ]


def test_native_pdf_table_output_preserves_spans_in_both_output_modes():
    table = SimpleNamespace(
        bbox=(0, 0, 300, 120),
        rows=[
            SimpleNamespace(cells=[(0, 0, 300, 30), None, None]),
            SimpleNamespace(cells=[(0, 30, 100, 60), (100, 30, 200, 60), (200, 30, 300, 60)]),
            SimpleNamespace(cells=[(0, 60, 100, 90), (100, 60, 200, 90), (200, 60, 300, 90)]),
            SimpleNamespace(cells=[(0, 90, 100, 120), (100, 90, 200, 120), (200, 90, 300, 120)]),
        ],
        extract=lambda: [
            ["Merged heading", None, None],
            ["ID", "PRODUCT", "COUNT"],
            ["001", "ALPHA", "17"],
            ["002", None, "23"],
        ],
    )
    page = SimpleNamespace(find_tables=lambda: [table])
    parser = RAGFlowPdfParser.__new__(RAGFlowPdfParser)
    parser.pdf = SimpleNamespace(pages=[page])

    html_output = parser._native_pdf_table_output([(0, 0, 300, 0, 120)], [], return_html=True)
    text_output = parser._native_pdf_table_output([(0, 0, 300, 0, 120)], [], return_html=False)

    assert '<td colspan="3">Merged heading</td>' in html_output
    assert "<td></td>" in html_output
    assert "Merged heading [merged across 3 columns]" in text_output
    assert "002 |  | 23" in text_output
