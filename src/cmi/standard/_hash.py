"""CMI "ver3" hash, as in CMI's reference PHP scripts.

Field names sorted with natcasesort(), "hash" and "encoding" skipped, "\\" then "|"
escaped, values joined with "|", the escaped store key appended, then base64(sha512).
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable, Mapping
from functools import cmp_to_key
from typing import Any

from .._compat import to_field_string, utf8
from .._php import php_html_entity_decode, php_strip_trailing_newline, php_strnatcasecmp
from .._security import SecretString
from ._sanitize import apply_document_rule

_natcase_key = cmp_to_key(php_strnatcasecmp)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|")


def _compute(params: Mapping[str, Any], store_key: str | SecretString, transform: Callable[[str], str]) -> str:
    # sorted() is stable, like PHP 8's natcasesort().
    parts: list[str] = []
    for key in sorted(params.keys(), key=_natcase_key):
        if key.lower() in ("hash", "encoding"):
            continue
        value = transform(to_field_string(params[key]))
        parts.append(_escape(apply_document_rule(value)) + "|")
    key_value = store_key.get_value() if isinstance(store_key, SecretString) else store_key
    hashval = "".join(parts) + _escape(key_value)
    return base64.b64encode(hashlib.sha512(utf8(hashval)).digest()).decode("ascii")


def generate(params: Mapping[str, Any], store_key: str | SecretString) -> str:
    """Hash of a payment request (2.SendData.php). Values are hashed exactly as they are
    posted to CMI: the builder has already trimmed and cleaned them."""
    return _compute(params, store_key, lambda value: value)


def _callback_value(value: str) -> str:
    return php_html_entity_decode(php_strip_trailing_newline(value))


def generate_for_callback(params: Mapping[str, Any], store_key: str | SecretString) -> str:
    """Hash of a callback or okUrl/failUrl request (callback.php): each received value loses
    one trailing newline and is HTML-entity-decoded, and is not trimmed."""
    return _compute(params, store_key, _callback_value)
