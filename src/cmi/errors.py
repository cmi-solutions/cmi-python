"""Exceptions raised by the SDK."""

from __future__ import annotations

from typing import Literal

__all__ = ["CMIApiError", "CMIApiErrorCode", "CMIError", "CMIValidationError"]


class CMIError(Exception):
    """Base class of every exception raised by the SDK."""


class CMIValidationError(CMIError, ValueError):
    """A setting or a payment request field is missing or invalid.

    Raised before anything is sent to CMI, so it is always safe to fix and retry.
    Messages never contain a secret (store key, API password).
    """


CMIApiErrorCode = Literal["TIMEOUT", "NETWORK", "HTTP_STATUS", "INVALID_RESPONSE"]


class CMIApiError(CMIError):
    """No usable answer came back from CMI's XML API.

    ``code`` is ``TIMEOUT``, ``NETWORK``, ``HTTP_STATUS`` or ``INVALID_RESPONSE``. A declined
    or refused operation is NOT an error: it is a result with ``approved=False``.

    The request may still have reached CMI. After any CMIApiError on an operation that
    moves money (capture, refund, void), the outcome is unknown: query the order status
    before sending it again, or the money may move twice.
    """

    def __init__(
        self,
        code: CMIApiErrorCode,
        operation: str,
        message: str,
        *,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code: CMIApiErrorCode = code
        #: The operation that failed, e.g. ``"refund"``.
        self.operation = operation
        #: HTTP status, for ``HTTP_STATUS`` errors.
        self.status = status

    def __repr__(self) -> str:
        return f"CMIApiError(code={self.code!r}, operation={self.operation!r}, message={str(self)!r})"
