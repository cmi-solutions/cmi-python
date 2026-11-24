"""Django adapter for CMI's callback.

::

    # urls.py
    from cmi.adapters.django import create_django_view

    urlpatterns = [
        path("cmi/callback", create_django_view(gateway, validate_order=validate_order,
                                                on_success=mark_paid)),
    ]

The view is CSRF-exempt and exempt from ``LoginRequiredMiddleware`` (CMI's server can neither
send your CSRF token nor log in): its protection is the HASH. It is a plain Django view, so
DRF's default authentication, permission and parser settings do not apply to it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

try:
    from django.http import HttpRequest, HttpResponse, HttpResponseNotAllowed
    from django.views.decorators.csrf import csrf_exempt
except ImportError as error:  # pragma: no cover
    raise ImportError("cmi.adapters.django needs Django: pip install 'cmi-python[django]'") from error

try:  # Django 5.1+: exempts the view from LoginRequiredMiddleware
    from django.contrib.auth.decorators import login_not_required
except ImportError:  # pragma: no cover - older Django has no LoginRequiredMiddleware

    def login_not_required(view_func: Any) -> Any:
        view_func.login_required = False
        return view_func


from .._log import logger
from ..standard import CallbackHandler, CallbackResult, CMIPaymentGateway

__all__ = ["create_django_view"]


class _AnswerThenNotify(HttpResponse):
    """Runs ``after`` once Django has sent the answer (when the server closes the response),
    before Django's own clean-up (database connections are still usable)."""

    def __init__(self, *args: Any, after: Callable[[], None] | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cmi_after = after

    def close(self) -> None:
        after, self._cmi_after = self._cmi_after, None
        try:
            if after is not None:
                after()
        finally:
            super().close()


def create_django_view(gateway: CMIPaymentGateway, **options: Any) -> Callable[[HttpRequest], HttpResponse]:
    """A Django view for CMI's callback.

    It verifies the HASH, runs ``validate_order``, answers CMI (``ACTION=POSTAUTH``,
    ``APPROVED`` or ``FAILURE``) and runs ``on_success`` / ``on_failure`` after the answer
    has been sent. Only POST is accepted (and GET with ``support_get_method``). The handler
    is available as ``view.cmi_handler``.
    """
    handler: CallbackHandler = gateway.create_callback_handler(**options)
    allowed = ["POST", "GET"] if handler.supports_get_method else ["POST"]

    # CMI's server cannot log in nor send a CSRF token: the HASH is the protection. Without
    # these, CsrfViewMiddleware answers 403 and LoginRequiredMiddleware redirects CMI to the
    # login page, so payments are never confirmed.
    @login_not_required
    @csrf_exempt
    def cmi_callback(request: HttpRequest) -> HttpResponse:
        if request.method not in allowed:
            return HttpResponseNotAllowed(allowed)
        result: CallbackResult | None = None
        try:
            query = request.GET if request.method == "GET" else request.POST
            result, answer = handler.evaluate(dict(query.lists()))
        except Exception as error:  # noqa: BLE001 - CMI must always get an answer
            logger.error("CMI: callback handler error: %s", type(error).__name__)
            answer = handler.error_response()

        finished = result
        return _AnswerThenNotify(
            answer.body,
            status=answer.status,
            content_type="text/plain; charset=utf-8",
            after=(lambda: handler.notify(finished)) if finished is not None else None,
        )

    cmi_callback.cmi_handler = handler  # type: ignore[attr-defined]
    return cmi_callback
