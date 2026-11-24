"""The CC5 XML writer and the hardened CC5Response reader."""

from __future__ import annotations

import time

import pytest

from cmi._cc5 import CC5XmlError, build_cc5_request, escape_xml, parse_cc5_response


def test_builds_ordered_escaped_requests() -> None:
    xml = build_cc5_request([("Name", "a&b"), ("Extra", [("ORDERSTATUS", "QUERY")]), ("Note", "<'\">")])
    assert xml == (
        '<?xml version="1.0" encoding="UTF-8"?><CC5Request><Name>a&amp;b</Name>'
        "<Extra><ORDERSTATUS>QUERY</ORDERSTATUS></Extra><Note>&lt;&apos;&quot;&gt;</Note></CC5Request>"
    )


def test_refuses_what_xml_cannot_carry() -> None:
    with pytest.raises(CC5XmlError, match="control character"):
        escape_xml("a\x00b")
    with pytest.raises(CC5XmlError, match="element name"):
        build_cc5_request([("bad name", "x")])
    assert escape_xml("tab\tand\nnewline") == "tab\tand\nnewline"


def test_reads_fields_and_extra() -> None:
    answer = parse_cc5_response(
        "﻿<?xml version='1.0'?><!-- comment --><CC5Response attr=\"1\">\n <OrderId> O-1 </OrderId>"
        "<ErrMsg/><Response>Appr<![CDATA[oved]]></Response><Extra><TRX1>\tS\tC\t</TRX1>"
        "<NOTE>a &amp; b &#233; &#x41;</NOTE><ERRORCODE /></Extra><OrderId>O-2</OrderId></CC5Response>\n"
    )
    assert answer.fields == {"OrderId": "O-2", "ErrMsg": "", "Response": "Approved"}  # the last OrderId wins
    assert answer.extra == {"TRX1": "\tS\tC\t", "NOTE": "a & b é A", "ERRORCODE": ""}


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        ('<!DOCTYPE x [<!ENTITY a "aaaa">]><CC5Response>&a;</CC5Response>', "DOCTYPE or ENTITY"),
        ("<CC5Response><!ENTITY x SYSTEM 'file:///etc/passwd'></CC5Response>", "DOCTYPE or ENTITY"),
        ("<CC5Response><A></CC5Response>", "unexpected </CC5Response>"),
        ("<CC5Response><A>", "is not closed"),
        ("<CC5Response><A <B>></A></CC5Response>", '"<" inside a tag'),
        ("<CC5Response><1A/></CC5Response>", "invalid tag"),
        ("<CC5Response></CC5Response x>", "unexpected text"),
        ("<CC5Response/><CC5Response/>", "exactly one root"),
        ("text<CC5Response/>", "exactly one root"),
        ("<html><body>login</body></html>", "Expected a <CC5Response>"),
        ("<CC5Response><!-- x </CC5Response>", "unclosed comment"),
        ("<CC5Response><![CDATA[x</CC5Response>", "unclosed CDATA"),
        ("<?xml version='1.0'", "unclosed processing instruction"),
        ("<CC5Response", "unclosed tag"),
        ("<CC5Response>&#99999999999;</CC5Response>", "Invalid character reference"),
        ("", "exactly one root"),
    ],
)
def test_refuses_malformed_or_dangerous_answers(xml: str, message: str) -> None:
    with pytest.raises(CC5XmlError, match=message):
        parse_cc5_response(xml)


def test_unknown_entities_stay_as_text() -> None:
    assert parse_cc5_response("<CC5Response><A>&nbsp;&lt;</A></CC5Response>").fields == {"A": "&nbsp;<"}


def test_linear_time_on_hostile_input() -> None:
    started = time.perf_counter()
    with pytest.raises(CC5XmlError):
        parse_cc5_response("<CC5Response>" + "<a>" * 100_000)
    parse_cc5_response("<CC5Response><A>" + "&amp;" * 200_000 + "</A></CC5Response>")
    assert time.perf_counter() - started < 3
