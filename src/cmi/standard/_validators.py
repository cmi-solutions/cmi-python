"""Validation of the gateway configuration and of payment requests."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from .._compat import js_parse_float_prefix, js_to_number, js_trim
from .._validation import (
    has_http_protocol,
    is_digits,
    is_phone_number,
    is_secure_or_local_url,
    is_valid_email,
    is_valid_redirect_url,
    is_valid_url,
)
from ..constants import (
    SUPPORTED_ACCOUNT_TYPES,
    SUPPORTED_CONFIRMATION_MODES,
    SUPPORTED_STORE_TYPES,
    SUPPORTED_TRAN_TYPES,
    AccountType,
    ConfirmationMode,
    is_moroccan_dirham,
    is_supported_currency,
    is_supported_language,
)
from ..errors import CMIValidationError

# ----------------------------------------------------------------------------- configuration

#: Configuration keys accepted by ``CMIPaymentGateway.from_dict()``, compared case-insensitively
#: and without underscores, so ``storeKey``, ``store_key`` and ``STOREKEY`` are the same field.
CONFIG_FIELDS = {
    "storekey": "store_key",
    "clientid": "client_id",
    "gatewayurl": "gateway_url",
    "storetype": "storetype",
    "trantype": "trantype",
    "accounttype": "account_type",
    "callbackurl": "callback_url",
    "confirmationmode": "confirmation_mode",
}


def normalize_config(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Map raw configuration keys to keyword names, rejecting unknown and duplicate fields."""
    if not isinstance(raw, Mapping):
        raise CMIValidationError("The CMI configuration must be a mapping (dict).")
    normalized: dict[str, Any] = {}
    for key, value in raw.items():
        name = CONFIG_FIELDS.get(str(key).replace("_", "").lower())
        if name is None:
            raise CMIValidationError(
                f'Unknown configuration field detected: "{key}". '
                "The configuration must only contain valid schema fields."
            )
        if name in normalized:
            raise CMIValidationError(
                f'Duplicate configuration field detected: "{key}" maps to the same field as a '
                f'previously provided key ("{name}"). Ensure each field is provided only once.'
            )
        normalized[name] = value
    return normalized


def _require_text(value: Any, name: str) -> str:
    if isinstance(value, bool) or value is None or value == "":
        raise CMIValidationError(f"Missing required config field: {name}")
    if name == "client_id" and isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        raise CMIValidationError(f"{name} must be a string")
    return value


def validate_config(
    *,
    store_key: Any,
    client_id: Any,
    gateway_url: Any,
    storetype: Any,
    trantype: Any,
    callback_url: Any,
) -> tuple[str, str, str, str, str, str | None]:
    """Validate the gateway settings and return them as (store_key, client_id, gateway_url,
    storetype, trantype, callback_url)."""
    store_key = _require_text(store_key, "store_key")
    client_id = _require_text(client_id, "client_id")
    gateway_url = _require_text(gateway_url, "gateway_url")
    storetype = _require_text(storetype, "storetype")
    trantype = _require_text(trantype, "trantype")

    if not is_digits(client_id):
        raise CMIValidationError(f"client_id must be numeric: {client_id}")
    client_id = js_trim(client_id)

    if not is_valid_url(gateway_url) or not has_http_protocol(gateway_url):
        raise CMIValidationError(f"Invalid gateway_url: {gateway_url} or missing http/https protocol")
    if not is_secure_or_local_url(gateway_url):
        raise CMIValidationError(
            f"gateway_url must use https:// (got {gateway_url}). Plain http is only allowed for localhost."
        )

    if callback_url is not None and callback_url != "":
        if not isinstance(callback_url, str) or not is_valid_url(callback_url) or not has_http_protocol(callback_url):
            raise CMIValidationError(f"Invalid callback_url: {callback_url} or missing http/https protocol")
        if not is_secure_or_local_url(callback_url):
            raise CMIValidationError(
                f"callback_url must use https:// (got {callback_url}). Plain http is only allowed for localhost."
            )
    else:
        callback_url = None

    if storetype.lower() not in SUPPORTED_STORE_TYPES:
        raise CMIValidationError(
            f'Unsupported store type: "{storetype}". '
            f"Supported types (case-insensitive): {', '.join(SUPPORTED_STORE_TYPES)}"
        )
    if trantype.lower() not in SUPPORTED_TRAN_TYPES:
        raise CMIValidationError(
            f'Unsupported transaction type: "{trantype}". '
            f"Supported types (case-insensitive): {', '.join(SUPPORTED_TRAN_TYPES)}"
        )
    return store_key, client_id, gateway_url, storetype, trantype, callback_url


def validate_account_type(value: Any) -> AccountType:
    if value is None or value == "":
        return "inshore"
    normalized = value.lower() if isinstance(value, str) else None
    for account_type in SUPPORTED_ACCOUNT_TYPES:
        if normalized == account_type:
            return account_type
    raise CMIValidationError(
        f'Unsupported account type: "{value}". Supported types: {", ".join(SUPPORTED_ACCOUNT_TYPES)}'
    )


def validate_confirmation_mode(value: Any) -> ConfirmationMode:
    if value is None or value == "":
        return "manual"
    normalized = value.lower() if isinstance(value, str) else None
    for mode in SUPPORTED_CONFIRMATION_MODES:
        if normalized == mode:
            return mode
    raise CMIValidationError(
        f'Unsupported confirmation mode: "{value}". '
        f"Supported modes (case-insensitive): {', '.join(SUPPORTED_CONFIRMATION_MODES)}"
    )


# ----------------------------------------------------------------------------- payment requests

#: Lower-cased field name -> canonical CMI name. Other (custom) fields are kept as they are.
PAYMENT_REQUEST_FIELDS = {
    "amount": "amount",
    "oid": "oid",
    "okurl": "okUrl",
    "failurl": "failUrl",
    "shopurl": "shopUrl",
    "email": "email",
    "billtoname": "BillToName",
    "currency": "currency",
    "lang": "lang",
    "hashalgorithm": "hashAlgorithm",
    "tel": "tel",
    "rnd": "rnd",
    "encoding": "encoding",
    "autoredirect": "AutoRedirect",
    "billtocity": "BillToCity",
    "billtocountry": "BillToCountry",
    "billtostreet1": "BillToStreet1",
    "billtostateprov": "BillToStateProv",
    "billtopostalcode": "BillToPostalCode",
    "billtotelvoice": "BillToTelVoice",
    "billtocompany": "BillToCompany",
    "billtostreet2": "BillToStreet2",
    "billtostreet3": "BillToStreet3",
    "amountcur": "amountCur",
    "symbolcur": "symbolCur",
    "description": "description",
    "sessiontimeout": "sessiontimeout",
    "redirectget": "redirectGet",
    "callbackresponse": "CallbackResponse",
}

_BILLING_LIMITS = (
    ("BillToCompany", 255),
    ("BillToStreet1", 255),
    ("BillToStreet2", 255),
    ("BillToStreet3", 255),
    ("BillToCity", 64),
    ("BillToStateProv", 32),
    ("BillToPostalCode", 32),
    ("BillToCountry", 3),
)

_AMOUNT_TEXT = re.compile(r"-?[0-9]*\.?[0-9]+", re.ASCII)


def normalize_request(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Known fields (``shopurl``, ``OKURL``...) get their canonical name (``shopUrl``, ``okUrl``);
    custom fields are kept as they are. Two keys for the same field are an error."""
    if not isinstance(raw, Mapping):
        raise CMIValidationError("The payment request must be a mapping (dict).")
    normalized: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise CMIValidationError(f"Payment request field names must be strings (got {key!r}).")
        canonical = PAYMENT_REQUEST_FIELDS.get(key.lower(), key)
        if canonical in normalized:
            raise CMIValidationError(
                f'Duplicate field detected: "{key}" maps to the same field as a previously provided key '
                f'("{canonical}"). Ensure each field is provided only once.'
            )
        normalized[canonical] = value
    return normalized


def check_duplicate_fields(fields: Mapping[str, Any]) -> None:
    """Field names must be unique case-insensitively ("BillToName" and "billtoname" clash)."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for key in fields:
        lower = key.lower()
        if lower in seen:
            duplicates.append(key)
        else:
            seen.add(lower)
    if duplicates:
        raise CMIValidationError(
            f"Duplicate fields detected (case-insensitive): {', '.join(duplicates)}. "
            "Ensure each field is provided only once."
        )


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or js_trim(value) == ""


def validate_request(request: Mapping[str, Any], account_type: AccountType = "inshore") -> None:
    """Validate a normalized payment request (see :func:`normalize_request`)."""
    check_duplicate_fields(request)

    amount = request.get("amount")
    if amount is None:
        raise CMIValidationError("Amount is required")
    if isinstance(amount, str):
        if not _AMOUNT_TEXT.fullmatch(js_trim(amount)):
            raise CMIValidationError(f'Invalid amount format: "{amount}". Amount must contain only numeric characters.')
        prefix = js_parse_float_prefix(amount)
        numeric = float(prefix) if prefix is not None else math.nan
    elif isinstance(amount, (int, float, Decimal)) and not isinstance(amount, bool):
        numeric = float(amount)
    else:
        raise CMIValidationError(f'Invalid amount: "{amount}". Must be a valid number.')
    if math.isnan(numeric) or math.isinf(numeric):
        raise CMIValidationError(f'Invalid amount: "{amount}". Must be a valid number.')
    if numeric < 1:
        raise CMIValidationError("Amount must be greater than or equal to 1")

    redirect_help = "Must be a valid http/https URL or a mobile deeplink (e.g., myapp://success)"
    for name in ("shopUrl", "okUrl", "failUrl"):
        value = request.get(name)
        if not value or not is_valid_redirect_url(value):
            raise CMIValidationError(f"Valid {name} is required. {redirect_help}")

    email = request.get("email")
    if not email or not is_valid_email(email):
        raise CMIValidationError("Valid email is required")
    if len(email) > 64:
        raise CMIValidationError("email cannot exceed 64 characters")

    bill_to_name = request.get("BillToName")
    if not isinstance(bill_to_name, str) or js_trim(bill_to_name) == "":
        raise CMIValidationError("BillToName is required")
    if len(bill_to_name) > 255:
        raise CMIValidationError("BillToName cannot exceed 255 characters")

    currency = request.get("currency")
    if not currency or not is_supported_currency(currency):
        raise CMIValidationError(
            f'Unsupported currency: {currency}. Must be a valid currency code (e.g., "MAD") or numeric '
            'code (e.g., "504"). Check the supported currencies list.'
        )

    amount_cur = request.get("amountCur")
    symbol_cur = request.get("symbolCur")
    is_mad = is_moroccan_dirham(currency)
    if account_type == "inshore":
        if not is_mad:
            raise CMIValidationError(
                "Inshore accounts only accept MAD as the processing currency.\n"
                'Use currency: "504" or "MAD".\n'
                "For multi-currency display, use amountCur and symbolCur fields."
            )
    elif is_mad:
        raise CMIValidationError("Offshore accounts cannot use MAD as processing currency.")
    elif amount_cur is not None or symbol_cur is not None:
        raise CMIValidationError(
            "Offshore accounts cannot use amountCur or symbolCur fields because they "
            "already use a custom processing currency."
        )

    has_amount_cur = amount_cur is not None and js_to_number(amount_cur) > 0
    has_symbol_cur = isinstance(symbol_cur, str) and js_trim(symbol_cur) != ""
    if has_amount_cur != has_symbol_cur:
        raise CMIValidationError(
            "amountCur and symbolCur must be provided together.\n"
            "Either provide both (for foreign currency display) or neither (MAD only)."
        )
    if has_symbol_cur:
        if not is_supported_currency(symbol_cur):
            raise CMIValidationError(f"Invalid symbolCur: {symbol_cur}. Must be a valid currency code.")
        if is_moroccan_dirham(symbol_cur):
            raise CMIValidationError(
                "symbolCur should not be MAD since the main currency is already MAD.\n"
                "For MAD-only payments, omit amountCur and symbolCur fields."
            )

    lang = request.get("lang")
    if lang and not is_supported_language(lang):
        raise CMIValidationError(f"Unsupported language: {lang}. Check the supported languages list.")

    if request.get("phone"):
        raise CMIValidationError("The 'phone' field is not supported by CMI. Use 'tel' instead.")

    tel = request.get("tel")
    if tel:
        if not isinstance(tel, str) or not is_phone_number(tel) or js_trim(tel) == "":
            raise CMIValidationError("Invalid phone number format")
        if len(tel) > 32:
            raise CMIValidationError("tel cannot exceed 32 characters")

    oid = request.get("oid")
    if oid is not None:
        if _is_blank(oid):
            raise CMIValidationError("oid must be a non-empty string when provided")
        if len(oid) > 64:
            raise CMIValidationError("oid cannot exceed 64 characters")

    rnd = request.get("rnd")
    if rnd is not None:
        if _is_blank(rnd):
            raise CMIValidationError("rnd must be a non-empty string when provided")
        if len(rnd) > 20:
            raise CMIValidationError("rnd cannot exceed 20 characters")

    hash_algorithm = request.get("hashAlgorithm")
    if hash_algorithm is not None:
        if _is_blank(hash_algorithm):
            raise CMIValidationError(
                "hashAlgorithm cannot be empty when provided. Use 'ver3' or omit the field for default."
            )
        if hash_algorithm != "ver3":
            raise CMIValidationError("hashAlgorithm must be 'ver3'")

    encoding = request.get("encoding")
    if encoding is not None:
        if _is_blank(encoding):
            raise CMIValidationError(
                "encoding cannot be empty when provided. Use 'UTF-8' or omit the field for default."
            )
        if encoding != "UTF-8":
            raise CMIValidationError("encoding must be 'UTF-8'")

    auto_redirect = request.get("AutoRedirect")
    if auto_redirect is not None and not isinstance(auto_redirect, bool):
        raise CMIValidationError("AutoRedirect must be a boolean (True or False)")

    timeout = request.get("sessiontimeout")
    if timeout is not None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout):
            raise CMIValidationError("sessiontimeout must be a number (seconds). Min: 30, Max: 2700, Default: 1800.")
        if timeout < 30 or timeout > 2700:
            raise CMIValidationError(f"sessiontimeout must be between 30 and 2700 seconds (got {timeout}).")

    for field, max_length in _BILLING_LIMITS:
        value = request.get(field)
        if value is not None:
            if _is_blank(value):
                raise CMIValidationError(f"{field} must be a non-empty string")
            if len(value) > max_length:
                raise CMIValidationError(f"{field} cannot exceed {max_length} characters")
