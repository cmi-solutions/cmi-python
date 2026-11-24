"""cmi-python: Python SDK for the CMI payment gateway (Centre Monétique Interbancaire, Morocco).

Two kits, one package:

- **Standard kit** (:mod:`cmi.standard`): signs the payment form that sends the customer to
  CMI's payment page, and verifies CMI's callback. Adapters for Django, Flask and
  FastAPI/Starlette live in :mod:`cmi.adapters`.
- **API kit** (:mod:`cmi.api`): captures, refunds, voids and checks orders through CMI's
  back-office XML API.

Everything is re-exported here, so ``from cmi import CMIPaymentGateway, CMIApiClient`` works.
"""

from ._amount import format_amount
from ._log import logger
from ._security import SecretString
from .api import (
    AsyncCMIApiClient,
    CMIApiClient,
    CMIApiResponse,
    CMIOrderHistoryEntry,
    CMIOrderHistoryResult,
    CMIOrderStatus,
    CMIOrderStatusResult,
    CMIOrderTransaction,
    CMITransactionResult,
    HttpPost,
    HttpResponse,
)
from .constants import (
    SUPPORTED_ACCOUNT_TYPES,
    SUPPORTED_CONFIRMATION_MODES,
    SUPPORTED_CURRENCIES,
    SUPPORTED_LANGUAGES,
    SUPPORTED_STORE_TYPES,
    SUPPORTED_TRAN_TYPES,
    AccountType,
    ConfirmationMode,
)
from .errors import CMIApiError, CMIApiErrorCode, CMIError, CMIValidationError
from .standard import (
    CallbackAnswer,
    CallbackHandler,
    CallbackResult,
    CallbackStatus,
    CMIPaymentGateway,
    OrderData,
    parse_form_body,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    # Standard kit
    "CMIPaymentGateway",
    "CallbackHandler",
    "CallbackResult",
    "CallbackAnswer",
    "CallbackStatus",
    "OrderData",
    "parse_form_body",
    # API kit
    "CMIApiClient",
    "AsyncCMIApiClient",
    "CMIApiResponse",
    "CMITransactionResult",
    "CMIOrderStatus",
    "CMIOrderTransaction",
    "CMIOrderStatusResult",
    "CMIOrderHistoryEntry",
    "CMIOrderHistoryResult",
    "HttpPost",
    "HttpResponse",
    # Errors
    "CMIError",
    "CMIValidationError",
    "CMIApiError",
    "CMIApiErrorCode",
    # Values and helpers
    "SUPPORTED_CURRENCIES",
    "SUPPORTED_LANGUAGES",
    "SUPPORTED_STORE_TYPES",
    "SUPPORTED_TRAN_TYPES",
    "SUPPORTED_CONFIRMATION_MODES",
    "SUPPORTED_ACCOUNT_TYPES",
    "ConfirmationMode",
    "AccountType",
    "SecretString",
    "format_amount",
    "logger",
]
