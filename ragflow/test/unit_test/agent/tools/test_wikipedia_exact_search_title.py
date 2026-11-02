"""Regression tests for preserving titles returned by Wikipedia search."""

from types import SimpleNamespace

import agent.tools.wikipedia as wikipedia_module
from agent.tools.wikipedia import Wikipedia


def _make_tool():
    tool = Wikipedia.__new__(Wikipedia)
    tool._param = SimpleNamespace(language="en", top_n=2, max_retries=0, delay_after_error=0)
    tool.check_if_canceled = lambda *_args, **_kwargs: False
    outputs = {}
    tool.set_output = lambda key, value: outputs.__setitem__(key, value)
    tool.output = lambda key=None: outputs.get(key) if key else outputs
    chunks = []
    def retrieve_chunks(pages, **_kwargs):
        chunks.extend(pages)
        outputs["formalized_content"] = "formalized-content"

    tool._retrieve_chunks = retrieve_chunks
    return tool, outputs, chunks


def test_wikipedia_uses_exact_title_returned_by_search(monkeypatch):
    page = SimpleNamespace(title="Turing machine", url="https://en.wikipedia.org/wiki/Turing_machine", summary="A mathematical model.")
    calls = []
    monkeypatch.setattr(wikipedia_module.wikipedia, "search", lambda _query, results: ["Turing machine"])

    def get_page(title, auto_suggest=True):
        calls.append((title, auto_suggest))
        if auto_suggest:
            raise wikipedia_module.wikipedia.exceptions.PageError(title)
        return page

    monkeypatch.setattr(wikipedia_module.wikipedia, "page", get_page)
    tool, outputs, chunks = _make_tool()

    result = tool._invoke(query="Turing machine")

    assert calls == [("Turing machine", False)]
    assert result == "formalized-content"
    assert outputs["formalized_content"] == "formalized-content"
    assert chunks == [page]
