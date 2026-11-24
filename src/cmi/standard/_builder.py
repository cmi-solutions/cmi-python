"""Builds the signed parameters posted to CMI's payment page."""

from __future__ import annotations

import secrets
import string
import time
from collections.abc import Mapping
from typing import Any

from .._amount import format_amount
from .._compat import js_string, js_to_number, js_trim, php_trim
from .._log import logger
from .._security import SecretString
from ..constants import AccountType, normalize_currency, normalize_currency_code, normalize_language
from ..errors import CMIValidationError
from . import _hash
from ._sanitize import remove_accents, sanitize_email, sanitize_string
from ._validators import check_duplicate_fields, normalize_request, validate_request

#: Optional payment request fields (billing + tel), with their maximum lengths.
OPTIONAL_PAYMENT_FIELDS = {
    "BillToCompany": 255,
    "BillToStreet1": 255,
    "BillToStreet2": 255,
    "BillToStreet3": 255,
    "BillToCity": 64,
    "BillToCountry": 3,
    "BillToStateProv": 32,
    "BillToPostalCode": 32,
    "BillToTelVoice": 255,
    "description": 125,
    "tel": 32,
}

#: Every field handled explicitly by the builder (never passed through as a custom field).
STANDARD_PAYMENT_FIELDS = (
    "amount", "oid", "okUrl", "failUrl", "shopUrl", "email", "BillToName", "rnd", "encoding",
    "currency", "lang", "hashAlgorithm", "AutoRedirect", "amountCur", "symbolCur",
    "sessiontimeout", "redirectGet", "CallbackResponse", *OPTIONAL_PAYMENT_FIELDS,
)  # fmt: skip
_STANDARD_FIELDS_LOWER = frozenset(f.lower() for f in STANDARD_PAYMENT_FIELDS)

#: Billing fields CMI's reference 2.SendData.php cleans with str_without_accents().
PHP_CLEANED_BILLING_FIELDS = (
    "BillToName",
    "BillToCompany",
    "BillToStreet1",
    "BillToCity",
    "BillToStateProv",
    "BillToPostalCode",
    "BillToCountry",
)

MAX_CUSTOM_FIELD_LENGTH = 255
_RND_ALPHABET = string.ascii_letters


def generate_order_id() -> str:
    return f"ORD-{int(time.time() * 1000)}-{secrets.token_hex(4).upper()}"


def generate_random() -> str:
    """20 letters (a-zA-Z), as CMI's ``rnd`` field expects."""
    return "".join(secrets.choice(_RND_ALPHABET) for _ in range(20))


def _clean_billing_fields(request: dict[str, Any]) -> dict[str, Any]:
    """Apply str_without_accents() to the billing fields PHP cleans. A required field left
    empty by the cleaning (a name written only in Arabic letters) is an error; an optional
    one is not sent."""
    cleaned = dict(request)
    for field in PHP_CLEANED_BILLING_FIELDS:
        raw = cleaned.get(field)
        if raw is None or isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
            continue  # left to the validator
        raw_text = js_string(raw)
        value = remove_accents(raw_text)
        if value == "" and js_trim(raw_text) != "":
            if field == "BillToName":
                # The raw value is not echoed: error messages often end up in logs.
                raise CMIValidationError(
                    "BillToName has no character CMI accepts. Use Latin letters, digits, spaces, "
                    '"-" or "_" (accents are removed automatically).'
                )
            del cleaned[field]
            continue
        cleaned[field] = value
    return cleaned


class PaymentBuilder:
    """Turns a payment request into the exact parameters posted to CMI, hash included."""

    __slots__ = ("__store_key", "_account_type", "_callback_url", "_client_id", "_storetype", "_trantype")

    def __init__(
        self,
        *,
        client_id: str,
        store_key: SecretString,
        storetype: str,
        trantype: str,
        account_type: AccountType,
        callback_url: str | None,
    ) -> None:
        self._client_id = client_id
        self.__store_key = store_key
        self._storetype = storetype
        self._trantype = trantype
        self._account_type = account_type
        self._callback_url = callback_url

    def build(self, raw_request: Mapping[str, Any]) -> dict[str, str]:
        # None means "not given", as for keyword arguments.
        request = {k: v for k, v in normalize_request(raw_request).items() if v is not None}
        request = _clean_billing_fields(request)
        validate_request(request, self._account_type)

        params: dict[str, Any] = {
            "oid": request.get("oid") or generate_order_id(),
            "rnd": request.get("rnd") or generate_random(),
            "clientId": self._client_id,
            "trantype": self._trantype,
            "amount": format_amount(request["amount"]),
            "currency": normalize_currency(request["currency"]) or "",
            "storetype": self._storetype.lower(),
            "email": sanitize_email(request["email"]),
            "BillToName": sanitize_string(request["BillToName"], 255),
            "lang": normalize_language(request.get("lang") or "fr"),
            "okUrl": request["okUrl"],
            "failUrl": request["failUrl"],
            "shopUrl": request["shopUrl"],
            "hashAlgorithm": request.get("hashAlgorithm", "ver3"),
            "encoding": request.get("encoding", "UTF-8"),
        }

        # CallbackResponse=False turns the server-to-server callback off for this payment:
        # the callbackUrl is then not sent.
        if request.get("CallbackResponse") is not False and self._callback_url:
            params["callbackUrl"] = self._callback_url

        for field, limit in OPTIONAL_PAYMENT_FIELDS.items():
            value = request.get(field)
            if value is not None:
                params[field] = sanitize_string(js_string(value), limit)

        params["AutoRedirect"] = "true" if request.get("AutoRedirect", False) else "false"
        for field in ("redirectGet", "CallbackResponse", "sessiontimeout"):
            if field in request:
                params[field] = request[field]

        # Offshore accounts don't use amountCur/symbolCur.
        if self._account_type != "offshore":
            amount_cur = request.get("amountCur")
            if amount_cur is not None and js_to_number(amount_cur) > 0:
                params["amountCur"] = format_amount(amount_cur)
            if "symbolCur" in request:
                params["symbolCur"] = normalize_currency_code(request["symbolCur"]) or ""

        self._add_custom_fields(params, request)

        # Post exactly the values that are hashed: PHP-trim every text value, as
        # 2.SendData.php does for both the form and the hash.
        final: dict[str, str] = {}
        for key, value in params.items():
            if value is not None:
                final[key] = php_trim(js_string(value))

        check_duplicate_fields(final)
        final["hash"] = _hash.generate(final, self.__store_key)
        return final

    @staticmethod
    def _add_custom_fields(params: dict[str, Any], request: Mapping[str, Any]) -> None:
        existing = {key.lower() for key in params}
        for key, value in request.items():
            lower = key.lower()
            # The hash is always computed by the SDK: a caller-supplied "hash" is dropped.
            if lower == "hash":
                logger.warning("CMI: custom field %r was ignored; the hash is computed by the SDK.", key)
                continue
            if lower in _STANDARD_FIELDS_LOWER or lower in existing or value is None:
                continue
            text = js_string(value)
            if len(text) > MAX_CUSTOM_FIELD_LENGTH:
                logger.warning(
                    "CMI: custom field %r exceeded %d characters and was truncated.", key, MAX_CUSTOM_FIELD_LENGTH
                )
                text = text[:MAX_CUSTOM_FIELD_LENGTH]
            params[key] = text
