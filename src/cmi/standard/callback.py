"""Verification of CMI's callbacks, and the framework-agnostic callback handler."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal, Union
from urllib.parse import parse_qsl

from .._compat import js_parse_float_prefix, to_field_string
from .._log import logger
from .._security import SecretString, timing_safe_compare
from ..constants import ConfirmationMode
from . import _hash

if TYPE_CHECKING:
    from .gateway import CMIPaymentGateway

__all__ = [
    "CallbackAnswer",
    "CallbackHandler",
    "CallbackResult",
    "CallbackStatus",
    "OrderData",
    "parse_form_body",
]

CallbackStatus = Literal["ACTION=POSTAUTH", "APPROVED", "DECLINED", "FAILURE"]


@dataclass(frozen=True)
class OrderData:
    """The payment details CMI sent. Card and customer fields are left out of ``repr()``:
    log the order id, not the whole object."""

    order_id: str | None
    #: The amount CMI processed, as an exact Decimal (compare it with your order's amount).
    amount: Decimal
    currency: str | None
    #: Bank transaction ID (TransId). None when absent, e.g. on failure callbacks.
    transaction_id: str | None = None
    # Always present (success and failure)
    #: Bank/gateway return code, "00" = approved (ProcReturnCode).
    return_code: str | None = None
    #: "Approved", "Declined" or "Error" (Response).
    response: str | None = None
    #: 3-D Secure status (mdStatus).
    md_status: str | None = None
    error_message: str | None = None
    error_code: str | None = None
    #: Order id echoed back by CMI (ReturnOid).
    return_oid: str | None = None
    client_ip: str | None = field(default=None, repr=False)
    # Present on success
    auth_code: str | None = None
    #: EXTRA.TRXDATE, as sent by CMI.
    transaction_date: str | None = None
    masked_pan: str | None = field(default=None, repr=False)
    card_holder_name: str | None = field(default=None, repr=False)
    payment_type: str | None = None
    card_brand: str | None = None
    card_issuer: str | None = None
    card_exp_year: str | None = field(default=None, repr=False)
    card_exp_month: str | None = field(default=None, repr=False)
    host_ref_num: str | None = None
    acq_stan: str | None = None
    eci: str | None = None
    tx_status: str | None = None


@dataclass(frozen=True)
class CallbackResult:
    """Result of a callback verification.

    ======================================  =========  ==========  =================================
    Callback from CMI                       success    verified    status
    ======================================  =========  ==========  =================================
    Authentic, approved (ProcReturnCode 00) True       True        ``ACTION=POSTAUTH`` / ``APPROVED``
    Authentic, declined                     False      True        ``DECLINED``
    Approved, refused by validate_order     False      True        ``FAILURE``
    Missing or wrong HASH                   False      False       ``FAILURE``
    ======================================  =========  ==========  =================================
    """

    #: True only for an authentic, approved payment (ProcReturnCode "00").
    success: bool
    status: CallbackStatus
    #: True when the HASH matched, i.e. the data really comes from CMI.
    verified: bool
    message: str
    order_data: OrderData | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class CallbackAnswer:
    """HTTP status and body to answer CMI with."""

    status: int
    body: str


def parse_form_body(body: bytes | str) -> dict[str, list[str]]:
    """Parse an ``application/x-www-form-urlencoded`` body (CMI's callback) into lists of values.

    Pass the result to :meth:`CMIPaymentGateway.verify_callback`: a repeated field keeps its
    last value, like PHP's ``$_POST``.
    """
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else body
    fields: dict[str, list[str]] = {}
    for key, value in parse_qsl(text, keep_blank_values=True, max_num_fields=2000):
        fields.setdefault(key, []).append(value)
    return fields


def _resolve(fields: Mapping[str, str], *keys: str) -> str | None:
    """The first non-empty value among several spellings of a field."""
    for key in keys:
        value = fields.get(key)
        if value:
            return value
    return None


def _parse_amount(value: str | None) -> Decimal:
    """``parseFloat()`` semantics ("10.25" -> 10.25, "abc" -> 0), as an exact Decimal."""
    prefix = js_parse_float_prefix(value)
    if prefix is None or "Infinity" in prefix:
        return Decimal(0)
    try:
        return Decimal(prefix)
    except InvalidOperation:  # pragma: no cover - the prefix is always a valid number
        return Decimal(0)


class CallbackVerifier:
    """Checks the HASH of a callback and reads its fields."""

    __slots__ = ("__store_key", "_confirmation_mode")

    def __init__(self, *, store_key: SecretString, confirmation_mode: ConfirmationMode) -> None:
        self.__store_key = store_key
        self._confirmation_mode = confirmation_mode

    def verify(self, raw_params: Mapping[str, Any]) -> CallbackResult:
        try:
            # Read every field as text exactly once, so the hash and order_data use the same
            # values. A repeated field (oid=A&oid=B, a list) keeps its last value, like $_POST.
            fields = {str(key): to_field_string(raw_params[key]) for key in raw_params}

            received_hash = fields.get("HASH") or fields.get("hash")
            if not received_hash:
                return CallbackResult(False, "FAILURE", False, "Hash not found in callback")

            # Recalculate the hash over every received field, exactly as CMI's callback.php does.
            calculated = _hash.generate_for_callback(fields, self.__store_key)
            if not timing_safe_compare(received_hash, calculated):
                return CallbackResult(False, "FAILURE", False, "Hash verification failed - possible tampering")

            return_code = fields.get("ProcReturnCode", fields.get("ReturnCode", ""))
            error_message = _resolve(fields, "ErrMsg", "errMsg", "ERRMSG")
            core: dict[str, Any] = {
                "order_id": fields.get("oid"),
                "amount": _parse_amount(fields.get("amount")),
                "currency": fields.get("currency"),
                "transaction_id": _resolve(fields, "TransId", "transId"),
                "return_code": return_code,
                "response": _resolve(fields, "Response", "response"),
                "md_status": _resolve(fields, "mdStatus", "MdStatus", "MDSTATUS"),
                "error_message": error_message,
                "error_code": _resolve(fields, "ErrCode", "errcode", "ERRCODE"),
                "return_oid": _resolve(fields, "ReturnOid", "returnOid", "RETURNOID"),
                "client_ip": _resolve(fields, "ClientIp", "clientIp", "CLIENTIP"),
            }

            if return_code == "00":
                order_data = OrderData(
                    **core,
                    auth_code=_resolve(fields, "AuthCode", "authCode", "AUTHCODE"),
                    transaction_date=_resolve(fields, "EXTRA.TRXDATE", "EXTRA.trxdate", "extra.trxdate"),
                    masked_pan=_resolve(fields, "MaskedPan", "maskedPan", "MASKEDPAN"),
                    card_holder_name=_resolve(fields, "cardHolderName", "CardHolderName", "CARDHOLDERNAME"),
                    payment_type=_resolve(fields, "paymentType", "PaymentType", "PAYMENTTYPE"),
                    card_brand=_resolve(fields, "EXTRA.CARDBRAND", "EXTRA.cardbrand", "extra.cardbrand"),
                    card_issuer=_resolve(fields, "EXTRA.CARDISSUER", "EXTRA.cardissuer", "extra.cardissuer"),
                    card_exp_year=_resolve(fields, "EcomPaymentCardExpDateYear", "ecomPaymentCardExpDateYear"),
                    card_exp_month=_resolve(fields, "EcomPaymentCardExpDateMonth", "ecomPaymentCardExpDateMonth"),
                    host_ref_num=_resolve(fields, "HostRefNum", "hostRefNum", "HOSTREFNUM"),
                    acq_stan=_resolve(fields, "acqStan", "AcqStan", "ACQSTAN"),
                    eci=_resolve(fields, "eci", "Eci", "ECI"),
                    tx_status=_resolve(fields, "txstatus", "txStatus", "TXSTATUS"),
                )
                status: CallbackStatus = "ACTION=POSTAUTH" if self._confirmation_mode == "auto" else "APPROVED"
                return CallbackResult(True, status, True, "Payment successful", order_data)

            # Authentic callback for a failed attempt (ProcReturnCode other than "00", or missing).
            # CMI expects the acknowledgement "APPROVED" (see CallbackHandler.get_response).
            return CallbackResult(
                success=False,
                status="DECLINED",
                verified=True,
                message=f"Payment failed with return code: {return_code}",
                order_data=OrderData(**core),
                error_code=return_code,
                error_message=error_message,
            )
        except Exception as error:  # noqa: BLE001 - a broken callback must answer FAILURE, never crash
            logger.error("CMI: error verifying callback: %s", type(error).__name__)
            return CallbackResult(False, "FAILURE", False, f"Error verifying callback: {error}")


CallbackHook = Callable[[CallbackResult], Union[Any, Awaitable[Any]]]


class CallbackHandler:
    """Framework-agnostic handling of CMI's callback.

    It verifies the HASH, runs ``validate_order`` before CMI is answered, works out the
    answer CMI expects, and runs ``on_success`` / ``on_failure``.

    Use :meth:`handle` / :meth:`evaluate` from synchronous code (Django, Flask) and
    :meth:`handle_async` / :meth:`evaluate_async` from async code (FastAPI, Starlette);
    the async methods accept both ``async def`` and plain functions as hooks.

    The HASH proves the data comes from CMI, but a valid callback can be **replayed**:
    check in ``validate_order`` that the order exists, is not already paid and has this
    amount, and make your "paid" update idempotent.
    """

    def __init__(
        self,
        gateway: CMIPaymentGateway,
        *,
        validate_order: Callable[[CallbackResult], bool | Awaitable[bool]] | None = None,
        on_success: CallbackHook | None = None,
        on_failure: CallbackHook | None = None,
        success_response: str = "",
        failure_response: str = "FAILURE",
        declined_response: str = "APPROVED",
        support_get_method: bool = False,
    ) -> None:
        self._gateway = gateway
        self._validate_order = validate_order
        self._on_success = on_success
        self._on_failure = on_failure
        self._success_response = success_response
        self._failure_response = failure_response
        self._declined_response = declined_response
        self._support_get_method = bool(support_get_method)
        self._warned_no_validate_order = False
        if self._support_get_method:
            logger.warning(
                "CMI: 'support_get_method' is enabled. Callback parameters (payment data included) "
                "will be accepted from URL query strings: make sure your access logs and CDN do not keep them."
            )

    @property
    def supports_get_method(self) -> bool:
        """Whether callback parameters may be read from the query string of a GET request."""
        return self._support_get_method

    # ------------------------------------------------------------------ answers

    def get_response(self, result: CallbackResult) -> CallbackAnswer:
        """The answer CMI expects for this result (as in CMI's reference callback.php):

        - approved payment: ``ACTION=POSTAUTH`` or ``APPROVED`` (confirmation mode), or ``success_response``
        - authentic decline: ``APPROVED`` (acknowledgement), or ``declined_response``
        - invalid hash, technical error or rejected order: ``FAILURE``, or ``failure_response``
        """
        if result.success:
            return CallbackAnswer(200, self._success_response or result.status)
        if result.status == "DECLINED" and result.verified:
            return CallbackAnswer(200, self._declined_response)
        return CallbackAnswer(200, self._failure_response)

    def error_response(self) -> CallbackAnswer:
        """The answer sent when handling the callback raised unexpectedly."""
        return CallbackAnswer(500, self._failure_response)

    # ------------------------------------------------------------------ order check

    def _without_validate_order(self, result: CallbackResult) -> CallbackResult:
        if not self._warned_no_validate_order:
            self._warned_no_validate_order = True
            mode = self._gateway.confirmation_mode
            effect = (
                "Payments are captured"
                if mode == "auto"
                else "Payments are approved (and on_success runs for every replayed callback)"
            )
            logger.warning(
                "CMI: confirmation_mode is '%s' but no validate_order was given. %s without checking that "
                "the order exists, matches the amount and was not already paid. Pass validate_order to "
                "check the order before CMI is answered.",
                mode,
                effect,
            )
        return result

    @staticmethod
    def _order_checked(result: CallbackResult, accepted: Any, reason: str) -> CallbackResult:
        if accepted is True:
            return result
        return CallbackResult(
            success=False,
            status="FAILURE",
            verified=result.verified,
            message=f"Order validation failed ({reason})",
            order_data=result.order_data,
            error_code=result.error_code,
            error_message=result.error_message,
        )

    def _verify_and_validate(self, params: Mapping[str, Any]) -> CallbackResult:
        result = self._gateway.verify_callback(params)
        if not result.success:
            return result
        if self._validate_order is None:
            return self._without_validate_order(result)
        accepted: Any = False
        reason = "validate_order did not return True"
        try:
            accepted = self._validate_order(result)
            if inspect.isawaitable(accepted):
                _discard(accepted)
                accepted = False
                reason = "validate_order is async: use handle_async()/evaluate_async() or the Starlette adapter"
                logger.error("CMI: %s", reason)
        except Exception as error:  # noqa: BLE001 - a failing check refuses the payment
            reason = f"validate_order raised {type(error).__name__}: {error}"
            logger.error("CMI: order validation error: %s", reason)
        return self._order_checked(result, accepted, reason)

    async def _verify_and_validate_async(self, params: Mapping[str, Any]) -> CallbackResult:
        result = self._gateway.verify_callback(params)
        if not result.success:
            return result
        if self._validate_order is None:
            return self._without_validate_order(result)
        accepted: Any = False
        reason = "validate_order did not return True"
        try:
            accepted = self._validate_order(result)
            if inspect.isawaitable(accepted):
                accepted = await accepted
        except Exception as error:  # noqa: BLE001 - a failing check refuses the payment
            reason = f"validate_order raised {type(error).__name__}: {error}"
            logger.error("CMI: order validation error: %s", reason)
        return self._order_checked(result, accepted, reason)

    # ------------------------------------------------------------------ public API

    def evaluate(self, params: Mapping[str, Any]) -> tuple[CallbackResult, CallbackAnswer]:
        """Verify the callback and work out the answer for CMI, without running
        ``on_success`` / ``on_failure``. Send the answer first, then call :meth:`notify`,
        so a slow hook cannot delay CMI's answer."""
        result = self._verify_and_validate(params)
        return result, self.get_response(result)

    async def evaluate_async(self, params: Mapping[str, Any]) -> tuple[CallbackResult, CallbackAnswer]:
        """Async :meth:`evaluate`: ``validate_order`` may be an ``async def``."""
        result = await self._verify_and_validate_async(params)
        return result, self.get_response(result)

    def notify(self, result: CallbackResult) -> None:
        """Run ``on_success`` or ``on_failure``. Their exceptions are logged and never propagate."""
        hook = self._on_success if result.success else self._on_failure
        if hook is None:
            return
        try:
            outcome = hook(result)
            if inspect.isawaitable(outcome):
                _discard(outcome)
                logger.error(
                    "CMI: %s is async: use handle_async()/notify_async() or the Starlette adapter",
                    "on_success" if result.success else "on_failure",
                )
        except Exception as error:  # noqa: BLE001 - the answer to CMI must not depend on user code
            logger.error("CMI: callback hook error (CMI answer not affected): %s: %s", type(error).__name__, error)

    async def notify_async(self, result: CallbackResult) -> None:
        """Async :meth:`notify`: hooks may be ``async def`` or plain functions."""
        hook = self._on_success if result.success else self._on_failure
        if hook is None:
            return
        try:
            outcome = hook(result)
            if inspect.isawaitable(outcome):
                await outcome
        except Exception as error:  # noqa: BLE001 - the answer to CMI must not depend on user code
            logger.error("CMI: callback hook error (CMI answer not affected): %s: %s", type(error).__name__, error)

    def handle(self, params: Mapping[str, Any]) -> CallbackResult:
        """Verify, check the order and run the hooks; return the result.

        Answer CMI with ``handler.get_response(result)`` afterwards.
        """
        result, _ = self.evaluate(params)
        self.notify(result)
        return result

    async def handle_async(self, params: Mapping[str, Any]) -> CallbackResult:
        """Async :meth:`handle`."""
        result, _ = await self.evaluate_async(params)
        await self.notify_async(result)
        return result


def _discard(awaitable: Any) -> None:
    """Close a coroutine that will never be awaited (avoids a "never awaited" warning)."""
    close = getattr(awaitable, "close", None)
    if callable(close):
        close()
