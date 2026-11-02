from deepdoc.parser.pdf_parser import RAGFlowPdfParser


def test_final_reading_order_groups_two_columns_top_to_bottom():
    parser = RAGFlowPdfParser.__new__(RAGFlowPdfParser)
    parser.boxes = [
        {"page_number": 1, "x0": 40, "x1": 540, "top": 0, "text": "TITLE"},
        {"page_number": 1, "x0": 40, "x1": 250, "top": 10, "text": "LEFT_1"},
        {"page_number": 1, "x0": 300, "x1": 510, "top": 10, "text": "RIGHT_1"},
        {"page_number": 1, "x0": 40, "x1": 250, "top": 20, "text": "LEFT_2"},
        {"page_number": 1, "x0": 300, "x1": 510, "top": 20, "text": "RIGHT_2"},
    ]

    parser._final_reading_order_merge()

    assert [box["text"] for box in parser.boxes] == ["TITLE", "LEFT_1", "LEFT_2", "RIGHT_1", "RIGHT_2"]
