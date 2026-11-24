"""Cleaning of payment values, as in CMI's reference 2.SendData.php."""

from __future__ import annotations

import re
import unicodedata

from .._compat import js_trim, php_trim

# Letters that PHP's htmlentities() turns into an entity which str_without_accents() reduces
# to plain letters, other than the usual accent entities (acute, grave, circ, tilde, uml,
# ring, cedil, caron, slash). Entities not listed here and not reducible through Unicode
# decomposition (Ð, Þ, þ, ×, ÷, µ...) are removed, as in PHP.
_SPECIAL_LETTERS = {
    "Æ": "AE", "æ": "ae",  # &AElig; &aelig;
    "Œ": "OE", "œ": "oe",  # &OElig; &oelig;
    "ß": "sz",  # &szlig;
    "Ø": "O", "ø": "o",  # &Oslash; &oslash;
    "ð": "e",  # &eth; matches the "th" suffix in CMI's regex
}  # fmt: skip

_KEPT = re.compile(r"[a-zA-Z0-9_ -]", re.ASCII)
_LETTER = re.compile(r"[a-zA-Z]", re.ASCII)
_COMBINING = re.compile("[̀-ͯ]")
_HTML_UNSAFE = re.compile(r"[<>'\"]")
_DOCUMENT = re.compile(r"(document)[\s\S]", re.ASCII | re.IGNORECASE)
_HTML_ESCAPES = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}
_HTML_ESCAPE = re.compile(r"[&<>\"']")


def _is_accent_entity_letter(char: str) -> bool:
    """Characters from the HTML 4.01 entity table that keep their base letter."""
    code = ord(char)
    # Latin-1 letters (À-ÿ) plus Š š Ÿ, the only other HTML 4.01 letter entities.
    return 0xC0 <= code <= 0xFF or code in (0x160, 0x161, 0x178)


def sanitize_string(value: str | None, max_length: int = 255) -> str:
    """Trimmed, without ``< > ' "``, cut to ``max_length``."""
    if not value:
        return ""
    return _HTML_UNSAFE.sub("", js_trim(value))[:max_length]


def sanitize_email(email: str) -> str:
    return js_trim(email).lower()[:64]


def escape_html(value: str) -> str:
    return _HTML_ESCAPE.sub(lambda m: _HTML_ESCAPES[m.group(0)], value)


def remove_accents(value: str) -> str:
    """Port of ``str_without_accents()`` from CMI's reference 2.SendData.php.

    Accented letters lose their accent (é -> e, Æ -> AE), and every character other than
    a-z, A-Z, 0-9, "_", space and "-" is removed. The result is trimmed.
    """
    out: list[str] = []
    for char in value:
        if _KEPT.fullmatch(char):
            out.append(char)
        elif char in _SPECIAL_LETTERS:
            out.append(_SPECIAL_LETTERS[char])
        elif _is_accent_entity_letter(char):
            base = _COMBINING.sub("", unicodedata.normalize("NFD", char))
            if _LETTER.fullmatch(base):
                out.append(base)
        # Anything else (punctuation, other scripts, symbols) is dropped, as in PHP.
    return php_trim("".join(out))


def apply_document_rule(value: str) -> str:
    """CMI's anti-XSS filter replaces the character that follows "document" with "." before
    checking the hash (integration guide V2.0, §4.1.4). Applying the same change keeps the
    hash identical on both sides; it is idempotent ("document.x" is left unchanged)."""
    return _DOCUMENT.sub(r"\1.", value)
