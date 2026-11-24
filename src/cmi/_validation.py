"""URL, e-mail and phone checks shared by every kit."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import SplitResult, urlsplit

from ._compat import js_trim

_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*", re.ASCII)
_HOST_SCHEMES = {"http", "https", "ws", "wss", "ftp"}
_BLOCKED_REDIRECT_SCHEMES = {"javascript", "data", "vbscript", "file"}
_EMAIL = re.compile(r"[a-zA-Z0-9]+(?:[._+-][a-zA-Z0-9]+)*@[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*\.[a-zA-Z]{2,}", re.ASCII)
_PHONE_FORMAT = re.compile(r"[+0-9][0-9\s\-()]*")
_PHONE_DIGITS = re.compile(r"\+?[0-9]{6,20}")


def parse_url(url: Any) -> SplitResult | None:
    """The URL's parts, or None when it is not an absolute URL (like ``new URL()`` failing)."""
    if not isinstance(url, str) or url == "":
        return None
    # No whitespace or control character anywhere (WHATWG would silently strip some).
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url):
        return None
    try:
        parts = urlsplit(url)
        if not parts.scheme or not _SCHEME.fullmatch(parts.scheme):
            return None
        if not url[len(parts.scheme) :].startswith(":"):
            return None
        if parts.scheme.lower() in _HOST_SCHEMES:
            if not parts.hostname:
                return None
            _ = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return None
    return parts


def is_valid_url(url: Any) -> bool:
    return parse_url(url) is not None


def has_http_protocol(url: Any) -> bool:
    parts = parse_url(url)
    return parts is not None and parts.scheme.lower() in ("http", "https")


def is_secure_or_local_url(url: Any) -> bool:
    """HTTPS, or plain HTTP on a local development host (localhost, *.localhost, 127.0.0.1, [::1]),
    so the gateway, callback and API URLs are never used in clear text over the internet."""
    parts = parse_url(url)
    if parts is None:
        return False
    scheme = parts.scheme.lower()
    if scheme == "https":
        return True
    if scheme != "http":
        return False
    host = (parts.hostname or "").lower()
    return host == "localhost" or host.endswith(".localhost") or host in ("127.0.0.1", "::1")


def is_valid_redirect_url(url: Any) -> bool:
    """http, https, or a safe custom scheme (mobile deeplink such as ``myapp://success``)."""
    parts = parse_url(url)
    return parts is not None and parts.scheme.lower() not in _BLOCKED_REDIRECT_SCHEMES


def is_valid_email(email: Any) -> bool:
    return isinstance(email, str) and _EMAIL.fullmatch(email) is not None


def is_phone_number(phone: str) -> bool:
    """Digits, spaces, dashes and parentheses, with an optional leading "+": 6 to 20 digits.

    Leading zeros are allowed (Moroccan numbers such as 0612345678 or 00212612345678).
    """
    trimmed = js_trim(phone)
    if not _PHONE_FORMAT.fullmatch(trimmed):
        return False
    cleaned = re.sub(r"[\s\-()]", "", trimmed)
    return _PHONE_DIGITS.fullmatch(cleaned) is not None


def is_digits(value: str) -> bool:
    """Only the digits 0-9 (no sign, no decimal point)."""
    return re.fullmatch(r"[0-9]+", js_trim(value)) is not None
