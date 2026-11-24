"""Starlette / FastAPI adapter for CMI's callback.

::

    from cmi.adapters.fastapi import register_fastapi_callback

    register_fastapi_callback(app, gateway, path="/cmi/callback",
                              validate_order=validate_order, on_success=mark_paid)

The endpoint reads the form-encoded body itself (no python-multipart needed). Hooks may be
``async def`` or plain functions; plain functions run in Starlette's thread pool.
"""

# No "from __future__ import annotations": FastAPI reads the endpoint's annotations.

from collections.abc import Awaitable, Callable
from typing import Any

try:
    from starlette.background import BackgroundTask
    from starlette.concurrency import run_in_threadpool
    from starlette.requests import Request
    from starlette.responses import PlainTextResponse, Response
except ImportError as error:  # pragma: no cover
    raise ImportError(
        "cmi.adapters.starlette needs Starlette (or FastAPI): pip install 'cmi-python[fastapi]'"
    ) from error

import inspect

from .._log import logger
from ..standard import CallbackHandler, CallbackResult, CMIPaymentGateway, parse_form_body
from . import lists_to_fields

__all__ = ["DEFAULT_MAX_BODY_SIZE", "create_starlette_endpoint", "register_fastapi_callback"]

#: CMI's callbacks are a few kilobytes; bigger bodies are refused (HTTP 413).
DEFAULT_MAX_BODY_SIZE = 100 * 1024


def _in_threadpool(hook: Callable[..., Any] | None) -> Callable[..., Any] | None:
    """Run a plain function in the thread pool, so a blocking hook never blocks the event loop."""
    if hook is None or inspect.iscoroutinefunction(hook):
        return hook

    async def threaded(result: CallbackResult) -> Any:
        outcome = await run_in_threadpool(hook, result)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        return outcome

    return threaded


async def _read_body(request: Request, limit: int) -> bytes | None:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def create_starlette_endpoint(
    gateway: CMIPaymentGateway,
    *,
    max_body_size: int = DEFAULT_MAX_BODY_SIZE,
    **options: Any,
) -> Callable[[Request], Awaitable[Response]]:
    """An ``async`` endpoint for CMI's callback, for Starlette routes and FastAPI.

    It verifies the HASH, awaits ``validate_order``, answers CMI (``ACTION=POSTAUTH``,
    ``APPROVED`` or ``FAILURE``) and runs ``on_success`` / ``on_failure`` as a background
    task, after the answer has been sent. The handler is available as ``endpoint.cmi_handler``.
    """
    for name in ("validate_order", "on_success", "on_failure"):
        if name in options:
            options[name] = _in_threadpool(options[name])
    handler: CallbackHandler = gateway.create_callback_handler(**options)

    async def cmi_callback(request: Request) -> Response:
        result: CallbackResult | None = None
        try:
            if request.method == "GET" and handler.supports_get_method:
                data: Any = lists_to_fields(request.query_params.multi_items())
            else:
                body = await _read_body(request, max_body_size)
                if body is None:
                    logger.warning("CMI: callback body larger than %d bytes refused", max_body_size)
                    failure = handler.error_response()
                    return PlainTextResponse(failure.body, status_code=413)
                data = parse_form_body(body)
            result, answer = await handler.evaluate_async(data)
        except Exception as error:  # noqa: BLE001 - CMI must always get an answer
            logger.error("CMI: callback handler error: %s", type(error).__name__)
            answer = handler.error_response()

        background = BackgroundTask(handler.notify_async, result) if result is not None else None
        return PlainTextResponse(answer.body, status_code=answer.status, background=background)

    cmi_callback.cmi_handler = handler  # type: ignore[attr-defined]
    return cmi_callback


def register_fastapi_callback(
    app: Any,
    gateway: CMIPaymentGateway,
    path: str = "/cmi/callback",
    **options: Any,
) -> Callable[[Request], Awaitable[Response]]:
    """Register the callback endpoint on a FastAPI app (or APIRouter), hidden from the OpenAPI
    schema. POST only, plus GET with ``support_get_method``."""
    endpoint = create_starlette_endpoint(gateway, **options)
    methods = ["POST", "GET"] if options.get("support_get_method") else ["POST"]
    app.add_api_route(path, endpoint, methods=methods, include_in_schema=False)
    return endpoint
