"""API kit: CMI's back-office XML API (CC5): capture (PostAuth), refund (Credit), void,
order status and order history. Server-only: it holds the API password."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, NoReturn, Union

from .._amount import format_amount
from .._cc5 import CC5Node, CC5Response, CC5Transport, HttpPost, require_text
from .._cc5.transport import DEFAULT_TIMEOUT
from .._security import assert_server_runtime
from ..constants import normalize_currency
from ..errors import CMIValidationError
from ._order_status import history_lines, parse_history_line, parse_order_status_text, transaction_from_status_fields
from .types import CMIOrderHistoryResult, CMIOrderStatusResult, CMITransactionResult

__all__ = ["AsyncCMIApiClient", "CMIApiClient"]

MAX_ORDER_ID_LENGTH = 64
Amount = Union[int, float, Decimal, str]


def _order_id(value: Any) -> str:
    return require_text(value, "order_id", MAX_ORDER_ID_LENGTH)


def _positive_amount(value: Amount, operation: str) -> str:
    amount = format_amount(value)
    if amount.startswith("-") or re.fullmatch(r"0+\.00", amount):
        raise CMIValidationError(f'The {operation} amount must be greater than 0 (got "{value}").')
    return amount


def _optional(value: str | None) -> str | None:
    return value or None


def _base(answer: CC5Response) -> dict[str, Any]:
    fields, extra = answer.fields, answer.extra
    return {
        "response": fields.get("Response", ""),
        "proc_return_code": fields.get("ProcReturnCode", ""),
        "message": _optional(fields.get("ErrMsg")),
        "error_code": _optional(extra.get("ERRORCODE", fields.get("ERRORCODE"))),
        "order_id": _optional(fields.get("OrderId")),
        "fields": fields,
        "extra": extra,
    }


def _is_approved(base: Mapping[str, Any]) -> bool:
    return bool(base["response"] == "Approved" and base["proc_return_code"] == "00")


class CMIApiClient:
    """CMI back-office API client (API kit).

    It uses an **API user** (name and password created for API access in CMI's back office)
    and the API URL, both given by CMI, not the store key: it is independent from the
    Standard kit's :class:`~cmi.CMIPaymentGateway`. Run it on your server only.

    Every operation sends one request and never retries. A refused operation is a result
    (``approved=False``); a :class:`~cmi.CMIApiError` means no usable answer came back.
    After a CMIApiError on ``post_auth``, ``refund`` or ``void``, CMI may still have done it:
    call :meth:`order_status` (or :meth:`order_history`) before sending it again.

    Example::

        api = CMIApiClient(
            api_url=os.environ["CMI_API_URL"],
            client_id=os.environ["CMI_CLIENT_ID"],
            username=os.environ["CMI_API_USER"],
            password=os.environ["CMI_API_PASSWORD"],
        )
        status = api.order_status("ORDER-123")
        if status.transaction and status.transaction.status == "preauthorized":
            capture = api.post_auth("ORDER-123")
            if not capture.approved:
                print(capture.proc_return_code, capture.message)
    """

    __slots__ = ("__transport",)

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
        """
        :param api_url: URL of CMI's XML API, ``https://`` only (plain http only for localhost).
        :param client_id: Merchant ID (ClientId), up to 15 characters.
        :param username: API user name.
        :param password: API user password (kept in a SecretString, never logged).
        :param timeout: Seconds allowed for the call (connection and answer). Default 30, max 300.
        :param http_post: Optional HTTP function ``(url, body, headers, timeout) -> HttpResponse``,
            to use another HTTP client or a proxy. It must not follow redirects.
        """
        assert_server_runtime()
        self.__transport = CC5Transport(
            api_url=api_url,
            client_id=client_id,
            username=username,
            password=password,
            timeout=timeout,
            http_post=http_post,
        )

    def post_auth(self, order_id: str, amount: Amount | None = None) -> CMITransactionResult:
        """Capture a pre-authorized order (PostAuth). Leave ``amount`` out to capture the whole
        authorized amount; a smaller amount captures part of it."""
        oid = _order_id(order_id)
        elements: list[tuple[str, CC5Node]] = [("Type", "PostAuth"), ("OrderId", oid)]
        if amount is not None:
            elements.append(("Total", _positive_amount(amount, "capture")))
        return self._transaction("post_auth", oid, elements)

    def refund(self, order_id: str, amount: Amount | None = None, currency: str | None = None) -> CMITransactionResult:
        """Refund a captured order (Credit). Leave ``amount`` out to refund the whole order.
        Several partial refunds are allowed, up to the captured amount. ``currency`` ("504" or
        "MAD", default MAD) goes with ``amount`` only."""
        oid = _order_id(order_id)
        elements: list[tuple[str, CC5Node]] = [("Type", "Credit"), ("OrderId", oid)]
        if amount is not None:
            numeric = normalize_currency(currency if currency is not None else "504")
            if not numeric:
                raise CMIValidationError(f'Unsupported currency "{currency}".')
            elements += [("Total", _positive_amount(amount, "refund")), ("Currency", numeric)]
        elif currency is not None:
            raise CMIValidationError(
                "currency is only used with amount (a partial refund). Leave both out for a full refund, "
                "or give the amount to refund."
            )
        return self._transaction("refund", oid, elements)

    def void(self, order_id: str) -> CMITransactionResult:
        """Cancel (void) an order's pre-authorization, capture, sale or refund."""
        oid = _order_id(order_id)
        return self._transaction("void", oid, [("Type", "Void"), ("OrderId", oid)])

    def order_status(self, order_id: str) -> CMIOrderStatusResult:
        """Query an order's status. Nothing changes on CMI's side.

        CMI reports the order's last successful transaction, or its last failed one when none
        succeeded. For a ``transient`` status (pending, reversal_required, processing), query
        again later (CMI suggests every 5 minutes).
        """
        oid = _order_id(order_id)
        answer = self.__transport.send("order_status", oid, [("OrderId", oid), ("Extra", [("ORDERSTATUS", "QUERY")])])
        base = _base(answer)
        if not _is_approved(base):
            return CMIOrderStatusResult(**base, found=False)

        # Separate Extra elements win; the ORDERSTATUS name:value text fills any gap.
        merged = parse_order_status_text(answer.extra["ORDERSTATUS"]) if answer.extra.get("ORDERSTATUS") else {}
        for key, value in answer.extra.items():
            if value != "" or key not in merged:
                merged[key] = value
        return CMIOrderStatusResult(
            **base,
            found=True,
            transaction=transaction_from_status_fields(merged),
            masked_pan=_optional(answer.extra.get("PAN")),
        )

    def order_history(self, order_id: str) -> CMIOrderHistoryResult:
        """List every transaction of an order (authorizations, captures, refunds, voids)."""
        oid = _order_id(order_id)
        answer = self.__transport.send("order_history", oid, [("OrderId", oid), ("Extra", [("ORDERHISTORY", "QUERY")])])
        base = _base(answer)
        found = _is_approved(base)
        transactions = tuple(parse_history_line(line) for line in history_lines(answer.extra)) if found else ()
        return CMIOrderHistoryResult(**base, found=found, transactions=transactions)

    def _transaction(self, operation: str, order_id: str, elements: list[tuple[str, CC5Node]]) -> CMITransactionResult:
        answer = self.__transport.send(operation, order_id, elements)
        base = _base(answer)
        fields, extra = answer.fields, answer.extra
        return CMITransactionResult(
            **base,
            approved=_is_approved(base),
            trans_id=_optional(fields.get("TransId")),
            group_id=_optional(fields.get("GroupId")),
            auth_code=_optional(fields.get("AuthCode")),
            host_ref_num=_optional(fields.get("HostRefNum")),
            settle_id=_optional(extra.get("SETTLEID")),
            transaction_date=_optional(extra.get("TRXDATE")),
            card_brand=_optional(extra.get("CARDBRAND")),
            card_issuer=_optional(extra.get("CARDISSUER")),
        )

    def __repr__(self) -> str:
        d = self.__transport.describe()
        return f"CMIApiClient(api_url={d['api_url']!r}, client_id={d['client_id']!r}, password='********')"

    def __reduce__(self) -> NoReturn:
        raise TypeError("CMIApiClient cannot be pickled: it holds the CMI API password")


class AsyncCMIApiClient:
    """:class:`CMIApiClient` for asyncio code (FastAPI, Starlette...).

    Each call runs the blocking HTTP request in a worker thread (``asyncio.to_thread``),
    so the event loop is never blocked. Same settings, methods and results as
    :class:`CMIApiClient`.
    """

    __slots__ = ("_client",)

    def __init__(self, **settings: Any) -> None:
        self._client = CMIApiClient(**settings)

    async def post_auth(self, order_id: str, amount: Amount | None = None) -> CMITransactionResult:
        return await asyncio.to_thread(self._client.post_auth, order_id, amount)

    async def refund(
        self, order_id: str, amount: Amount | None = None, currency: str | None = None
    ) -> CMITransactionResult:
        return await asyncio.to_thread(self._client.refund, order_id, amount, currency)

    async def void(self, order_id: str) -> CMITransactionResult:
        return await asyncio.to_thread(self._client.void, order_id)

    async def order_status(self, order_id: str) -> CMIOrderStatusResult:
        return await asyncio.to_thread(self._client.order_status, order_id)

    async def order_history(self, order_id: str) -> CMIOrderHistoryResult:
        return await asyncio.to_thread(self._client.order_history, order_id)

    def __repr__(self) -> str:
        return "Async" + repr(self._client)

    def __reduce__(self) -> NoReturn:
        raise TypeError("AsyncCMIApiClient cannot be pickled: it holds the CMI API password")
