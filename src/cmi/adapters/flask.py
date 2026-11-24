"""Flask adapter for CMI's callback.

::

    from cmi.adapters.flask import register_flask_callback

    register_flask_callback(app, gateway, path="/cmi/callback",
                            validate_order=validate_order, on_success=mark_paid)

CMI posts a form-encoded body, which Flask parses by itself. If you use Flask-WTF's
``CSRFProtect``, exempt the callback view (CMI cannot send your CSRF token).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

try:
    from flask import Flask, Response, request
except ImportError as error:  # pragma: no cover
    raise ImportError("cmi.adapters.flask needs Flask: pip install 'cmi-python[flask]'") from error

from .._log import logger
from ..standard import CallbackHandler, CallbackResult, CMIPaymentGateway

__all__ = ["create_flask_view", "register_flask_callback"]


def create_flask_view(gateway: CMIPaymentGateway, **options: Any) -> Callable[[], Response]:
    """A Flask view for CMI's callback.

    It verifies the HASH, runs ``validate_order``, answers CMI (``ACTION=POSTAUTH``,
    ``APPROVED`` or ``FAILURE``) and runs ``on_success`` / ``on_failure`` after the answer
    has been sent (``Response.call_on_close``). The handler is available as
    ``view.cmi_handler``.
    """
    handler: CallbackHandler = gateway.create_callback_handler(**options)

    def cmi_callback() -> Response:
        result: CallbackResult | None = None
        try:
            if request.method == "GET" and handler.supports_get_method:
                data = request.args.to_dict(flat=False)
            else:
                data = request.form.to_dict(flat=False)
            result, answer = handler.evaluate(data)
        except Exception as error:  # noqa: BLE001 - CMI must always get an answer
            logger.error("CMI: callback handler error: %s", type(error).__name__)
            answer = handler.error_response()

        response = Response(answer.body, status=answer.status, mimetype="text/plain")
        if result is not None:
            finished = result
            response.call_on_close(lambda: handler.notify(finished))
        return response

    cmi_callback.cmi_handler = handler  # type: ignore[attr-defined]
    return cmi_callback


def register_flask_callback(
    app: Flask,
    gateway: CMIPaymentGateway,
    path: str = "/cmi/callback",
    *,
    endpoint: str = "cmi_callback",
    **options: Any,
) -> Callable[[], Response]:
    """Register the callback view on ``app`` at ``path`` (POST, plus GET with ``support_get_method``)."""
    view = create_flask_view(gateway, **options)
    methods = ["POST", "GET"] if options.get("support_get_method") else ["POST"]
    app.add_url_rule(path, endpoint=endpoint, view_func=view, methods=methods)
    return view
