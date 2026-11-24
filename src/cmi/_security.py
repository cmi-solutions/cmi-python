"""Secret handling, timing-safe comparison and the server-only guard."""

from __future__ import annotations

import hashlib
import hmac
import sys
from typing import Any, NoReturn

from ._compat import utf8
from .errors import CMIValidationError

_MASK = "********"

SERVER_ONLY_MESSAGE = (
    "cmi-python is server-only: it holds your CMI store key and must never run in a browser "
    "(Pyodide, PyScript). Use it in your server code (a view, a route handler, a worker)."
)


def assert_server_runtime() -> None:
    """Refuses to run inside a browser (Pyodide / PyScript run on Emscripten)."""
    if sys.platform == "emscripten":
        raise RuntimeError(SERVER_ONLY_MESSAGE)


class SecretString:
    """A secret value that never shows up in ``repr()``, ``str()``, f-strings, logs or pickles.

    Python has no truly private attributes: this protects against *accidental* exposure
    (a ``print``, a log line, an error report, a cache), not against code that digs into
    the object on purpose.
    """

    __slots__ = ("__value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or value == "":
            raise CMIValidationError("SecretString requires a non-empty string value")
        self.__value = value

    def get_value(self) -> str:
        """The secret itself. Only for the cryptographic operations of the SDK."""
        return self.__value

    def equals(self, other: str | SecretString) -> bool:
        """Constant-time comparison (neither the content nor the length leaks through timing)."""
        other_value = other.get_value() if isinstance(other, SecretString) else other
        if not isinstance(other_value, str):
            return False
        return timing_safe_compare(self.__value, other_value)

    def __len__(self) -> int:
        return len(self.__value)

    def __repr__(self) -> str:
        return f"SecretString({_MASK})"

    def __str__(self) -> str:
        return _MASK

    def __format__(self, format_spec: str) -> str:
        return _MASK

    def __reduce__(self) -> NoReturn:
        raise TypeError("SecretString cannot be pickled: secrets must not end up in caches or files")

    def __copy__(self) -> SecretString:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> SecretString:
        return self

    __hash__ = object.__hash__


def timing_safe_compare(a: str, b: str) -> bool:
    """Constant-time comparison of two strings.

    Both sides are hashed to fixed-length digests first, so neither the value nor the
    length of either string can be inferred from the comparison time.
    """
    try:
        digest_a = hashlib.sha256(utf8(a)).digest()
        digest_b = hashlib.sha256(utf8(b)).digest()
    except (TypeError, AttributeError):
        return False
    return hmac.compare_digest(digest_a, digest_b)
