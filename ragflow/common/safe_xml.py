#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

"""Hardened XML parsing for untrusted documents and remote responses."""

from xml.etree.ElementTree import ParseError

from lxml import etree


def fromstring(data: bytes | bytearray | memoryview | str, *, max_bytes: int | None = None):
    """Parse XML without network, DTD, or entity expansion.

    Expat-based ``xml.etree`` parsing has a known denial-of-service issue for
    crafted inputs. These RAGFlow paths use lxml's maintained parser with
    external access disabled and reject DTDs, which these document formats do
    not need. ``max_bytes`` lets callers enforce their format-specific limits.
    """
    if isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raw = bytes(data)

    if max_bytes is not None and len(raw) > max_bytes:
        raise ParseError(f"XML input exceeds the {max_bytes}-byte limit")
    if b"<!DOCTYPE" in raw.upper():
        raise ParseError("XML document type declarations are not supported")

    parser = etree.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        recover=False,
        huge_tree=False,
    )
    try:
        return etree.fromstring(raw, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise ParseError(str(exc)) from exc
