"""JavaScript/PHP semantics, URL checks, currencies and languages."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from cmi import constants
from cmi._compat import js_number_to_string, js_string, js_to_number, js_trim, php_trim, to_field_string, utf8
from cmi._php import php_html_entity_decode, php_strip_trailing_newline, php_strnatcasecmp
from cmi._security import timing_safe_compare
from cmi._validation import is_phone_number, is_secure_or_local_url, is_valid_redirect_url, is_valid_url


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (1.0, "1"),
        (-0.0, "0"),
        (1.5, "1.5"),
        (0.1 + 0.2, "0.30000000000000004"),
        (1e21, "1e+21"),
        (1.5e22, "1.5e+22"),
        (1e-7, "1e-7"),
        (0.000015, "0.000015"),
        (123456789.125, "123456789.125"),
        (1e16, "10000000000000000"),
        (float("inf"), "Infinity"),
        (float("nan"), "NaN"),
        (-2.5e-8, "-2.5e-8"),
    ],
)
def test_js_number_to_string(number: float, expected: str) -> None:
    assert js_number_to_string(number) == expected


def test_js_string_and_field_strings() -> None:
    assert js_string(True) == "true"
    assert js_string(None) == ""
    assert js_string(Decimal("10.50")) == "10.50"
    assert js_string([1, None, "a"]) == "1,,a"
    assert to_field_string(["first", "last"]) == "last"
    assert to_field_string([]) == ""


def test_trims() -> None:
    assert js_trim("  x ﻿") == "x"
    assert php_trim("  x \x00\x0b") == "  x"


@pytest.mark.parametrize(
    ("value", "expected"), [("10", 10.0), (" 12 ", 12.0), ("", 0.0), ("0x1A", 26.0), (True, 1.0), (3, 3.0)]
)
def test_js_to_number(value: Any, expected: float) -> None:
    assert js_to_number(value) == expected


@pytest.mark.parametrize("value", ["10abc", "nan", "inf", "1_000", None, [1]])
def test_js_to_number_nan(value: Any) -> None:
    assert js_to_number(value) != js_to_number(value)  # NaN


def test_utf8_replaces_lone_surrogates_like_node() -> None:
    assert utf8("a\ud800b") == b"a\xef\xbf\xbdb"
    assert utf8("é") == "é".encode()


def test_strip_trailing_newline_like_pcre() -> None:
    assert php_strip_trailing_newline("a\n") == "a"
    assert php_strip_trailing_newline("a\n\n") == "a"
    assert php_strip_trailing_newline("a\nb") == "a\nb"
    assert php_strip_trailing_newline("a\r\n") == "a\r"


def test_entity_decoding_edge_cases() -> None:
    assert php_html_entity_decode("&#0; &#x110000; &#65; &#xD800; &bogus;") == "&#0; &#x110000; A &#xD800; &bogus;"


def test_natcasecmp_edge_cases() -> None:
    assert php_strnatcasecmp("", "") == 0
    assert php_strnatcasecmp("", "a") == -1
    assert php_strnatcasecmp("a", "") == 1
    assert php_strnatcasecmp("ABC", "abc") == 0
    assert php_strnatcasecmp("x 1", "x  1") == 0
    assert php_strnatcasecmp("a1", "a01") == 1
    assert php_strnatcasecmp("1.10", "1.9") == 1
    assert php_strnatcasecmp("item10", "item9") == 1
    assert php_strnatcasecmp("item9", "item10") == -1
    assert php_strnatcasecmp("a", "ab") == -1
    assert php_strnatcasecmp("a12b", "a12") == 1


def test_timing_safe_compare() -> None:
    assert timing_safe_compare("abc", "abc")
    assert not timing_safe_compare("abc", "abd")
    assert not timing_safe_compare("abc", "abcd")
    assert timing_safe_compare("", "")
    assert not timing_safe_compare(None, "x")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("url", "valid"),
    [
        ("https://a.ma/x?y=1", True),
        ("myapp://success", True),
        ("localhost:3000", True),
        ("https://", False),
        ("https://a.ma:99999", False),
        ("https://a b.ma", False),
        ("/relative", False),
        ("", False),
        (None, False),
    ],
)
def test_is_valid_url(url: Any, valid: bool) -> None:
    assert is_valid_url(url) is valid


def test_secure_and_redirect_urls() -> None:
    assert is_secure_or_local_url("https://cmi.co.ma")
    assert is_secure_or_local_url("http://LOCALHOST:3000")
    assert not is_secure_or_local_url("http://localhost.evil.ma")
    assert not is_secure_or_local_url("ws://localhost")
    assert not is_valid_redirect_url("JavaScript:alert(1)")
    assert is_valid_redirect_url("http://x.ma")


@pytest.mark.parametrize("phone", ["+212612345678", "0522 (12) 34-56", "0612345678"])
def test_phone_numbers(phone: str) -> None:
    assert is_phone_number(phone)


# Like cmi-node: the number must start with a digit or "+".
@pytest.mark.parametrize("phone", ["12345", "-0612345678", "(0522) 12-34-56", "06 12 AB", "+" + "1" * 21, " "])
def test_bad_phone_numbers(phone: str) -> None:
    assert not is_phone_number(phone)


def test_currencies() -> None:
    assert constants.normalize_currency("mad") == "504"
    assert constants.normalize_currency(504) == "504"
    assert constants.normalize_currency("036") == "036"
    assert constants.normalize_currency_code("840") == "USD"
    assert constants.normalize_currency(True) is None
    assert constants.normalize_currency("TOSTRING") is None
    assert constants.is_moroccan_dirham("MAD")
    assert not constants.is_moroccan_dirham("EUR")
    assert constants.get_currency_info("JPY") == constants.CurrencyInfo("JPY", "392", "Japanese Yen", 0)
    assert len(constants.SUPPORTED_CURRENCIES) == 34


def test_languages() -> None:
    assert constants.normalize_language(" FR ") == "fr"
    assert constants.normalize_language("Arabic") == "ar"
    assert constants.normalize_language("xx") is None
    assert constants.normalize_language(None) is None
    assert not constants.is_supported_language(3)
