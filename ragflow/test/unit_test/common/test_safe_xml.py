import pytest
from xml.etree.ElementTree import ParseError

from common.safe_xml import fromstring


def test_fromstring_parses_normal_xml_and_namespaces():
    root = fromstring(b'<root xmlns="urn:test"><item>value</item></root>')

    assert root.find("{urn:test}item").text == "value"


def test_fromstring_rejects_dtd_and_entity_expansion():
    document = b'<!DOCTYPE root [<!ENTITY payload "expanded">]><root>&payload;</root>'

    with pytest.raises(ParseError, match="document type declarations"):
        fromstring(document)


def test_fromstring_enforces_format_specific_size_limit():
    with pytest.raises(ParseError, match="exceeds the 4-byte limit"):
        fromstring(b"<root/>", max_bytes=4)


def test_fromstring_maps_syntax_errors_to_elementtree_parse_error():
    with pytest.raises(ParseError):
        fromstring(b"<root>")
