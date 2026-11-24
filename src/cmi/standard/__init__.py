"""Standard kit: CMI's hosted payment page.

The customer is sent to CMI's payment page with a signed form; CMI calls the shop back
(``callback_url``) and returns the customer to ``okUrl`` / ``failUrl``.
Framework adapters: :mod:`cmi.adapters.django`, :mod:`cmi.adapters.flask`,
:mod:`cmi.adapters.fastapi` (Starlette).
"""

from .callback import CallbackAnswer, CallbackHandler, CallbackResult, CallbackStatus, OrderData, parse_form_body
from .gateway import CMIPaymentGateway

__all__ = [
    "CMIPaymentGateway",
    "CallbackAnswer",
    "CallbackHandler",
    "CallbackResult",
    "CallbackStatus",
    "OrderData",
    "parse_form_body",
]
