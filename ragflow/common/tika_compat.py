"""Compatibility wrapper for tika-python responses across Tika 3.x and 4.x."""

from tika import parser as _tika_parser


def from_buffer(data, *args, **kwargs):
    """Return the legacy ``content`` key for application code using tika-python."""
    result = _tika_parser.from_buffer(data, *args, **kwargs)
    if result.get("content") is None:
        metadata = result.get("metadata")
        if isinstance(metadata, dict):
            content = metadata.get("tk:content")
            if content is not None:
                result = dict(result)
                result["content"] = content
    return result


class _ParserCompat:
    from_buffer = staticmethod(from_buffer)


parser = _ParserCompat()
