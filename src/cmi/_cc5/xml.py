"""CC5 XML: the request builder and a small reader for CMI's CC5Response.

CMI's responses are flat: a <CC5Response> root, simple elements, and one <Extra> element
whose children are simple elements too. The reader below handles exactly that shape,
with no XML library. It refuses DOCTYPE and entity declarations, so no entity expansion
(XXE, "billion laughs") can happen, and it is a single forward scan whose time grows
linearly with the answer's size.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Union

from .._compat import js_trim

__all__ = ["CC5Node", "CC5Response", "CC5XmlError", "build_cc5_request", "escape_xml", "parse_cc5_response"]


class CC5XmlError(Exception):
    """A CMI answer is not a readable CC5Response, or a request value cannot be written."""


#: One request element: a text value, or nested (name, node) elements in order.
CC5Node = Union[str, Sequence[tuple[str, "CC5Node"]]]

_ELEMENT_NAME = re.compile(r"[A-Za-z_][\w.\-]*", re.ASCII)
# Control characters XML 1.0 does not allow (tab, line feed and carriage return are allowed).
_INVALID_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def escape_xml(value: str) -> str:
    """Escape text for an XML element."""
    if _INVALID_XML_CHARS.search(value):
        raise CC5XmlError("A request value contains a control character that XML does not allow.")
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _write_node(name: str, node: CC5Node) -> str:
    if not _ELEMENT_NAME.fullmatch(name):
        raise CC5XmlError(f"Invalid XML element name: {name}")
    if isinstance(node, str):
        return f"<{name}>{escape_xml(node)}</{name}>"
    return f"<{name}>{''.join(_write_node(child, value) for child, value in node)}</{name}>"


def build_cc5_request(elements: Sequence[tuple[str, CC5Node]]) -> str:
    """``<?xml ...?><CC5Request>...</CC5Request>`` from ordered elements."""
    return '<?xml version="1.0" encoding="UTF-8"?>' + _write_node("CC5Request", elements)


@dataclass(frozen=True)
class CC5Response:
    """A parsed CC5Response: its top-level elements and the children of <Extra>, as text."""

    fields: dict[str, str]
    extra: dict[str, str]


_NAME = re.compile(r"[A-Za-z_][\w.:\-]*", re.ASCII)
_ENTITY = re.compile(r"&(#x[0-9a-fA-F]+|#[0-9]+|lt|gt|amp|quot|apos);")
_NAMED = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}


def _decode_entity(match: re.Match[str]) -> str:
    entity = match.group(1)
    if entity in _NAMED:
        return _NAMED[entity]
    code = int(entity[2:], 16) if entity[1] == "x" else int(entity[1:], 10)
    try:
        return chr(code)
    except (ValueError, OverflowError):
        raise CC5XmlError("Invalid character reference in the CMI response.") from None


def _decode_entities(text: str) -> str:
    return _ENTITY.sub(_decode_entity, text) if "&" in text else text


def _is_space(char: str) -> bool:
    return char in " \t\n\r"


def _trim_value(text: str) -> str:
    """Trims spaces and line breaks around a value, but keeps tabs: TRXn lines are tab-separated."""
    return text.strip(" \n\r")


class _Element:
    __slots__ = ("children", "name", "parts")

    def __init__(self, name: str) -> None:
        self.name = name
        self.parts: list[str] = []
        self.children: list[_Element] = []

    @property
    def text(self) -> str:
        return "".join(self.parts)


def _not_well_formed(detail: str) -> CC5XmlError:
    return CC5XmlError(f"The CMI response is not well-formed XML ({detail}).")


def parse_cc5_response(xml: str) -> CC5Response:
    """Read a CC5Response. Element names are kept as sent; when an element repeats, the last
    one wins. Values are entity-decoded and trimmed (tabs kept)."""
    source = xml[1:] if xml.startswith("﻿") else xml  # byte order mark
    root = _Element("#document")
    stack = [root]
    length = len(source)
    i = 0

    while i < length:
        lt = source.find("<", i)
        text_end = length if lt == -1 else lt
        if text_end > i:
            stack[-1].parts.append(_decode_entities(source[i:text_end]))
        if lt == -1:
            break

        if source.startswith("<!--", lt):
            end = source.find("-->", lt + 4)
            if end == -1:
                raise _not_well_formed("unclosed comment")
            i = end + 3
            continue
        if source.startswith("<![CDATA[", lt):
            end = source.find("]]>", lt + 9)
            if end == -1:
                raise _not_well_formed("unclosed CDATA section")
            stack[-1].parts.append(source[lt + 9 : end])
            i = end + 3
            continue
        if source.startswith("<?", lt):
            end = source.find("?>", lt + 2)
            if end == -1:
                raise _not_well_formed("unclosed processing instruction")
            i = end + 2
            continue
        if source.startswith("<!", lt):
            # <!DOCTYPE ...>, <!ENTITY ...>: refused, so no entity expansion can happen.
            raise CC5XmlError("The CMI response contains a DOCTYPE or ENTITY declaration, which is refused.")

        gt = source.find(">", lt + 1)
        if gt == -1:
            raise _not_well_formed("unclosed tag")
        next_lt = source.find("<", lt + 1)
        if next_lt != -1 and next_lt < gt:
            raise _not_well_formed('"<" inside a tag')

        start, end = lt + 1, gt
        while start < end and _is_space(source[start]):
            start += 1
        closing = start < end and source[start] == "/"
        if closing:
            start += 1
        while start < end and _is_space(source[end - 1]):
            end -= 1
        self_closing = not closing and end > start and source[end - 1] == "/"
        if self_closing:
            end -= 1
        while start < end and _is_space(source[start]):
            start += 1
        name_end = start
        while name_end < end and not _is_space(source[name_end]):
            name_end += 1
        name = source[start:name_end]  # anything after the name (attributes) is ignored
        if not _NAME.fullmatch(name):
            raise _not_well_formed(f"invalid tag <{source[lt + 1 : min(gt, lt + 40)]}>")
        if closing and name_end < end:
            raise _not_well_formed(f"unexpected text in </{name}>")

        current = stack[-1]
        if closing:
            if current.name != name or len(stack) == 1:
                raise _not_well_formed(f"unexpected </{name}>")
            stack.pop()
        else:
            element = _Element(name)
            current.children.append(element)
            if not self_closing:
                stack.append(element)
        i = gt + 1

    if len(stack) != 1:
        raise _not_well_formed(f"<{stack[-1].name}> is not closed")
    top = root.children
    if len(top) != 1 or js_trim(root.text) != "":
        raise CC5XmlError("The CMI response must have exactly one root element.")
    if top[0].name != "CC5Response":
        raise CC5XmlError(f"Expected a <CC5Response>, got <{top[0].name}>.")

    fields: dict[str, str] = {}
    extra: dict[str, str] = {}
    for child in top[0].children:
        if child.name == "Extra":
            for item in child.children:
                extra[item.name] = _trim_value(item.text)
        else:
            fields[child.name] = _trim_value(child.text)
    return CC5Response(fields=fields, extra=extra)
