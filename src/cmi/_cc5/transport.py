"""CC5 transport: sends one CC5Request to CMI's XML API and reads the CC5Response.

- The request is posted as the form field ``DATA=<?xml ...?><CC5Request>...</CC5Request>``,
  with the API user's Name, Password and ClientId first.
- https only (plain http only for localhost); redirects are refused, so the credentials are
  never resent to another URL.
- One attempt only: nothing is retried automatically (see CMIApiError).
- Standard library only (urllib). Pass ``http_post`` to use another HTTP client.
"""

from __future__ import annotations

import codecs
import math
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from .._compat import js_trim
from .._log import logger
from .._security import SecretString
from .._validation import is_secure_or_local_url
from ..errors import CMIApiError, CMIValidationError
from .xml import CC5Node, CC5Response, CC5XmlError, build_cc5_request, parse_cc5_response

__all__ = ["MAX_RESPONSE_BYTES", "CC5Transport", "HttpPost", "HttpResponse", "require_text", "urllib_http_post"]

DEFAULT_TIMEOUT = 30.0
MAX_TIMEOUT = 300.0
#: CMI's answers are a few kilobytes; anything far bigger is not a CC5Response.
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_CLIENT_ID_LENGTH = 15
MAX_CREDENTIAL_LENGTH = 255
_CONTROL_CHARS = re.compile("[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class HttpResponse:
    """What an ``http_post`` function returns."""

    status: int
    #: Response headers, names in lower case.
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""


#: ``http_post(url, body, headers, timeout) -> HttpResponse``. Raise TimeoutError on a
#: timeout and OSError (or any exception) on a network failure; never follow redirects.
HttpPost = Callable[[str, bytes, Mapping[str, str], float], HttpResponse]


class _ResponseTooLarge(Exception):
    pass


class _RedirectRefused(urllib.error.URLError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would resend the credentials to another URL: refuse it."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:  # noqa: PLR0917 - urllib's signature
        fp.close()  # the redirect answer is not read: release its connection
        raise _RedirectRefused(f"redirect refused (HTTP {code})")


_opener = urllib.request.build_opener(_NoRedirect())


def urllib_http_post(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    """The default ``http_post``, on :mod:`urllib.request` (certificates are verified).

    ``timeout`` bounds the connection and every read, and the whole answer must arrive
    before the deadline.
    """
    deadline = time.monotonic() + timeout
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        response = _opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        return HttpResponse(status=status, headers={k.lower(): v for k, v in error.headers.items()})
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise error.reason from error
        raise
    with response:
        response_headers = {k.lower(): v for k, v in response.headers.items()}
        declared = response_headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
            raise _ResponseTooLarge()
        chunks: list[bytes] = []
        size = 0
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("deadline passed while reading the answer")
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise _ResponseTooLarge()
            chunks.append(chunk)
        return HttpResponse(status=response.status, headers=response_headers, body=b"".join(chunks))


def require_text(value: Any, name: str, max_length: int, trim: bool = True) -> str:
    """A required text setting: trimmed, not empty, not too long, no control characters."""
    if not isinstance(value, str) or js_trim(value) == "":
        raise CMIValidationError(f"{name} is required and must be a non-empty string.")
    text = js_trim(value) if trim else value
    if len(text) > max_length:
        raise CMIValidationError(f"{name} must be at most {max_length} characters.")
    if _CONTROL_CHARS.search(text):
        raise CMIValidationError(
            f"{name} must not contain control characters (line breaks, tabs, invisible characters)."
        )
    return text


def _charset(headers: Mapping[str, str], body: bytes) -> str:
    """Charset: the Content-Type header, else the XML declaration, else UTF-8."""
    match = re.search(r"charset=[\"']?([\w-]+)", headers.get("content-type", ""), re.IGNORECASE | re.ASCII)
    if not match:
        match = re.search(r"<\?xml[^>]*encoding=[\"']([\w-]+)[\"']", body[:200].decode("latin-1"), re.I | re.A)
    charset = match.group(1) if match else "utf-8"
    try:
        codecs.lookup(charset)
    except LookupError:
        return "utf-8"
    return charset


class CC5Transport:
    """One connection to CMI's XML API, with its credentials. Server-only."""

    __slots__ = ("__password", "_api_url", "_client_id", "_http_post", "_timeout", "_username")

    def __init__(
        self,
        *,
        api_url: str,
        client_id: str,
        username: str,
        password: str,
        timeout: float = DEFAULT_TIMEOUT,
        http_post: HttpPost | None = None,
    ) -> None:
        api = require_text(api_url, "api_url", 2048)
        if not is_secure_or_local_url(api):
            raise CMIValidationError(f'api_url must be an https:// URL (plain http only for localhost), got "{api}".')
        self._api_url = api
        self._client_id = require_text(client_id, "client_id", MAX_CLIENT_ID_LENGTH)
        self._username = require_text(username, "username", MAX_CREDENTIAL_LENGTH)
        # The password is not trimmed: spaces around it may be part of it.
        if not isinstance(password, str) or password == "":
            raise CMIValidationError("password is required and must be a non-empty string.")
        self.__password = SecretString(require_text(password, "password", MAX_CREDENTIAL_LENGTH, trim=False))

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
            or timeout > MAX_TIMEOUT
        ):
            raise CMIValidationError(f"timeout must be a number of seconds greater than 0 and at most {MAX_TIMEOUT:g}.")
        self._timeout = float(timeout)
        if http_post is not None and not callable(http_post):
            raise CMIValidationError("http_post must be a function (url, body, headers, timeout) -> HttpResponse.")
        self._http_post: HttpPost = http_post or urllib_http_post

    def describe(self) -> dict[str, str]:
        """Non-secret settings, for logs and ``repr()``."""
        return {"api_url": self._api_url, "client_id": self._client_id, "password": "********"}

    def _encode(self, elements: Sequence[tuple[str, CC5Node]]) -> bytes:
        xml = build_cc5_request(
            [
                ("Name", self._username),
                ("Password", self.__password.get_value()),
                ("ClientId", self._client_id),
                *elements,
            ]
        )
        return urlencode({"DATA": xml}).encode("ascii")

    def send(self, operation: str, order_id: str, elements: Sequence[tuple[str, CC5Node]]) -> CC5Response:
        """Send one CC5Request (credentials first, then ``elements``) and read the CC5Response.

        Raises CMIApiError when no usable answer comes back. Never retries.
        """
        headers = {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/xml, text/xml, */*",
        }

        def timed_out() -> CMIApiError:
            logger.warning("CMI API %s for order %s: timed out", operation, order_id)
            return CMIApiError("TIMEOUT", operation, f"CMI API {operation} timed out after {self._timeout:g} s.")

        def too_large() -> CMIApiError:
            logger.warning("CMI API %s for order %s: invalid answer (too large)", operation, order_id)
            return CMIApiError("INVALID_RESPONSE", operation, f"CMI API {operation}: The CMI answer is too large.")

        # The request body (which holds the password) is never kept in a local variable of this
        # frame, and the HTTP client's frames are cut from the errors ("from None"), so error
        # reporters that capture local variables do not see it.
        try:
            response = self._http_post(self._api_url, self._encode(elements), headers, self._timeout)
        except TimeoutError:
            raise timed_out() from None
        except _ResponseTooLarge:
            raise too_large() from None
        except CC5XmlError as error:  # a request value XML cannot carry: nothing was sent
            raise CMIValidationError(str(error)) from None
        except Exception as error:  # noqa: BLE001 - any other failure is NETWORK
            logger.warning("CMI API %s for order %s: network error", operation, order_id)
            reason = str(error) or type(error).__name__
            raise CMIApiError("NETWORK", operation, f"CMI API {operation} failed: {reason}.") from None

        if not 200 <= response.status < 300:
            logger.warning("CMI API %s for order %s: HTTP %s", operation, order_id, response.status)
            raise CMIApiError(
                "HTTP_STATUS",
                operation,
                f"CMI API {operation} answered HTTP {response.status}.",
                status=response.status,
            )
        if len(response.body) > MAX_RESPONSE_BYTES:
            raise too_large()

        headers_lower = {k.lower(): v for k, v in response.headers.items()}
        text = response.body.decode(_charset(headers_lower, response.body), "replace")
        try:
            answer = parse_cc5_response(text)
        except CC5XmlError as error:
            logger.warning("CMI API %s for order %s: invalid answer (%s)", operation, order_id, error)
            raise CMIApiError("INVALID_RESPONSE", operation, f"CMI API {operation}: {error}") from None

        logger.debug(
            "CMI API %s for order %s: %s (%s)",
            operation,
            order_id,
            answer.fields.get("Response", "?"),
            answer.fields.get("ProcReturnCode", "?"),
        )
        return answer
