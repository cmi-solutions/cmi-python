"""PHP-compatible helpers used to reproduce, byte for byte, the hash calculation of
CMI's reference PHP scripts (2.SendData.php and callback.php)."""

from __future__ import annotations

import re
from html.entities import name2codepoint

# name2codepoint is the HTML 4.01 entity table, exactly the one PHP's
# html_entity_decode(..., ENT_QUOTES, 'UTF-8') uses by default (252 names, no &apos;).
_ENTITY = re.compile(r"&(?:#([0-9]+)|#[xX]([0-9a-fA-F]+)|([A-Za-z][A-Za-z0-9]*));")


def _is_decodable_code_point(cp: int) -> bool:
    """Code points PHP decodes from numeric entities with the HTML 4.01 doctype."""
    if cp in (0x09, 0x0A, 0x0D):
        return True
    if 0x20 <= cp <= 0x7E:
        return True
    return 0xA0 <= cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF


def _decode_entity(match: re.Match[str]) -> str:
    dec, hexa, name = match.group(1), match.group(2), match.group(3)
    if name is not None:
        cp = name2codepoint.get(name)
        return match.group(0) if cp is None else chr(cp)
    cp = int(dec, 10) if dec is not None else int(hexa, 16)
    return chr(cp) if _is_decodable_code_point(cp) else match.group(0)


def php_html_entity_decode(value: str) -> str:
    """PHP's ``html_entity_decode($value, ENT_QUOTES, 'UTF-8')`` with the default HTML 4.01 table."""
    if "&" not in value:
        return value
    return _ENTITY.sub(_decode_entity, value)


_TRAILING_NEWLINE = re.compile(r"\n(?=\n?\Z)")


def php_strip_trailing_newline(value: str) -> str:
    """callback.php's ``preg_replace("/\\n$/", "", $value)``: PCRE ``$`` also matches before a final newline."""
    return _TRAILING_NEWLINE.sub("", value)


def _is_digit(c: int) -> bool:
    return 0x30 <= c <= 0x39


def _is_space(c: int) -> bool:
    # C isspace(): space, \t, \n, \v, \f, \r
    return c == 0x20 or 0x09 <= c <= 0x0D


def _to_upper(c: int) -> int:
    return c - 0x20 if 0x61 <= c <= 0x7A else c


def php_strnatcasecmp(left: str, right: str) -> int:
    """PHP's ``strnatcasecmp()`` (ext/standard/strnatcmp.c), on the UTF-8 bytes of both strings.

    ``natcasesort()`` orders the field names with it: "item2" comes before "item10", and the
    comparison is done on upper-cased characters (so "_" sorts after letters).
    """
    a = left.encode("utf-8", "surrogatepass")
    b = right.encode("utf-8", "surrogatepass")
    la, lb = len(a), len(b)
    if la == 0 or lb == 0:
        return 0 if la == lb else (1 if la > lb else -1)

    ai = 0
    bi = 0

    def at(buf: bytes, i: int) -> int:
        # Out-of-range reads behave like C's terminating NUL byte.
        return buf[i] if i < len(buf) else 0

    def compare_right() -> int:
        # The longest run of digits wins; with equal length, the first difference decides.
        nonlocal ai, bi
        bias = 0
        while True:
            a_end = ai == la or not _is_digit(a[ai])
            b_end = bi == lb or not _is_digit(b[bi])
            if a_end and b_end:
                return bias
            if a_end:
                return -1
            if b_end:
                return 1
            if a[ai] < b[bi] and not bias:
                bias = -1
            elif a[ai] > b[bi] and not bias:
                bias = 1
            ai += 1
            bi += 1

    def compare_left() -> int:
        # Left-aligned (fractional) numbers: the first different digit wins.
        nonlocal ai, bi
        while True:
            a_end = ai == la or not _is_digit(a[ai])
            b_end = bi == lb or not _is_digit(b[bi])
            if a_end and b_end:
                return 0
            if a_end:
                return -1
            if b_end:
                return 1
            if a[ai] < b[bi]:
                return -1
            if a[ai] > b[bi]:
                return 1
            ai += 1
            bi += 1

    leading = True
    while True:
        ca = at(a, ai)
        cb = at(b, bi)

        # Skip over leading zeros (only at the start of the strings).
        while leading and ca == 0x30 and ai + 1 < la and _is_digit(a[ai + 1]):
            ai += 1
            ca = at(a, ai)
        while leading and cb == 0x30 and bi + 1 < lb and _is_digit(b[bi + 1]):
            bi += 1
            cb = at(b, bi)
        leading = False

        # Skip consecutive whitespace.
        while _is_space(ca):
            ai += 1
            ca = at(a, ai)
        while _is_space(cb):
            bi += 1
            cb = at(b, bi)

        # Process a run of digits.
        if _is_digit(ca) and _is_digit(cb):
            fractional = ca == 0x30 or cb == 0x30
            result = compare_left() if fractional else compare_right()
            if result != 0:
                return result
            if ai == la and bi == lb:
                return 0
            if ai == la:
                return -1
            if bi == lb:
                return 1
            ca = at(a, ai)
            cb = at(b, bi)

        ca = _to_upper(ca)
        cb = _to_upper(cb)
        if ca < cb:
            return -1
        if ca > cb:
            return 1

        ai += 1
        bi += 1
        if ai >= la and bi >= lb:
            return 0
        if ai >= la:
            return -1
        if bi >= lb:
            return 1
