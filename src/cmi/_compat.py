"""JavaScript and PHP semantics the SDK needs to reproduce byte for byte.

CMI's reference scripts are PHP, and cmi-node is JavaScript. A payment hash only
matches when every value is turned into text, trimmed and encoded exactly the way
they do it, so the small differences between Python and those languages
(``str(True)``, ``str.strip()``, ``float()``...) are handled here, in one place.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

# ECMAScript WhiteSpace + LineTerminator: what String.prototype.trim() removes.
_JS_WHITESPACE = "\t\n\v\f\r                  　﻿"
# PHP trim(): only " \t\n\r\0\x0B".
_PHP_TRIM = " \t\n\r\0\x0b"


def js_trim(value: str) -> str:
    """``String.prototype.trim()``."""
    return value.strip(_JS_WHITESPACE)


def php_trim(value: str) -> str:
    """PHP's ``trim()``: unlike ``str.strip()``, it keeps non-breaking and Unicode spaces."""
    return value.strip(_PHP_TRIM)


def js_number_to_string(number: float) -> str:
    """``String(number)`` in JavaScript (Number::toString, shortest round-trip digits)."""
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "Infinity" if number > 0 else "-Infinity"
    if number == 0:
        return "0"  # also -0
    if number.is_integer() and abs(number) < 1e21:
        return str(int(number))

    # repr() gives the shortest digits that round-trip, like JavaScript.
    sign, digit_tuple, exponent = Decimal(repr(number)).normalize().as_tuple()
    if not isinstance(exponent, int):  # pragma: no cover - NaN and infinities are handled above
        raise ValueError(number)
    digits = "".join(map(str, digit_tuple))
    k = len(digits)
    n = exponent + k  # value = 0.digits x 10^n
    if k <= n <= 21:
        text = digits + "0" * (n - k)
    elif 0 < n <= 21:
        text = f"{digits[:n]}.{digits[n:]}"
    elif -6 < n <= 0:
        text = "0." + "0" * (-n) + digits
    else:
        mantissa = digits[0] + (f".{digits[1:]}" if k > 1 else "")
        e = n - 1
        text = f"{mantissa}e{'+' if e >= 0 else '-'}{abs(e)}"
    return ("-" if sign else "") + text


def js_string(value: Any) -> str:
    """``String(value)`` in JavaScript, for the value types a payment request can hold."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return js_number_to_string(value)
    if isinstance(value, Decimal):
        return format(value, "f") if value.is_finite() else str(value)
    if isinstance(value, (list, tuple)):
        return ",".join(js_string(item) for item in value)
    return str(value)


def to_field_string(value: Any) -> str:
    """A posted form value as text. A repeated field keeps its last value, like PHP's ``$_POST``."""
    if isinstance(value, (list, tuple)):
        value = value[-1] if value else None
    return js_string(value)


_JS_FLOAT_PREFIX = re.compile(r"[+-]?(?:Infinity|(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)", re.ASCII)
_JS_NUMBER = re.compile(r"[+-]?(?:(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|Infinity)", re.ASCII)


def js_parse_float_prefix(value: Any) -> str | None:
    """The numeric prefix ``parseFloat()`` would read from ``value`` ("10.25abc" -> "10.25")."""
    match = _JS_FLOAT_PREFIX.match(js_trim(to_field_string(value)))
    return match.group(0) if match else None


def js_to_number(value: Any) -> float:
    """JavaScript's ``Number(value)`` / implicit conversion in ``value > 0``."""
    if value is None:
        return math.nan
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if isinstance(value, str):
        text = js_trim(value)
        if text == "":
            return 0.0
        if _JS_NUMBER.fullmatch(text):
            return float(text.replace("Infinity", "inf"))
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", text):
            return float(int(text, 16))
        return math.nan
    return math.nan


def utf8(text: str) -> bytes:
    """UTF-8 bytes of a string, with lone surrogates replaced by U+FFFD as Node.js does."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        repaired = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        return repaired.encode("utf-8")
