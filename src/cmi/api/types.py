"""Result types of the API kit (CMI's back-office XML API, CC5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

__all__ = [
    "CMIApiResponse",
    "CMIOrderHistoryEntry",
    "CMIOrderHistoryResult",
    "CMIOrderStatus",
    "CMIOrderStatusResult",
    "CMIOrderTransaction",
    "CMITransactionResult",
]

#: Status of an order transaction, from CMI's TRANS_STAT and CHARGE_TYPE_CD.
#:
#: - ``declined`` (D), ``preauthorized`` (A), ``captured`` (C), ``settled`` (S)
#: - ``refunded`` (C or S on a refund line), ``voided`` (V)
#: - ``pending`` (PN), ``reversal_required`` (R), ``processing`` (NW): not final yet, query again
#: - ``error`` (ERR) and ``cancelled`` (CNCL): recurring orders
#: - ``unknown``: a code this SDK does not know
CMIOrderStatus = Literal[
    "declined",
    "preauthorized",
    "captured",
    "settled",
    "refunded",
    "voided",
    "pending",
    "reversal_required",
    "processing",
    "error",
    "cancelled",
    "unknown",
]


@dataclass(frozen=True, kw_only=True)
class CMIApiResponse:
    """What every CMI API answer carries."""

    #: CMI's ``Response``: "Approved", "Declined" or "Error".
    response: str
    #: CMI's ``ProcReturnCode``: "00" approved, "99" gateway error, other values are bank codes.
    proc_return_code: str
    #: ``ErrMsg``: the error text, or for queries "Record(s) found for ...".
    message: str | None = None
    #: ``Extra.ERRORCODE``, when CMI sends one (e.g. "CORE-2008").
    error_code: str | None = None
    #: ``OrderId`` as answered by CMI.
    order_id: str | None = None
    #: Every top-level element of the answer, as text.
    fields: Mapping[str, str] = field(default_factory=dict, repr=False)
    #: Every child of ``<Extra>``, as text.
    extra: Mapping[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True, kw_only=True)
class CMITransactionResult(CMIApiResponse):
    """Answer to a PostAuth (capture), refund (Credit) or Void."""

    #: True when CMI answered ``Response=Approved`` with ``ProcReturnCode=00``.
    approved: bool = False
    trans_id: str | None = None
    group_id: str | None = None
    auth_code: str | None = None
    host_ref_num: str | None = None
    #: ``Extra.SETTLEID``.
    settle_id: str | None = None
    #: ``Extra.TRXDATE``, as sent by CMI ("yyyyMMdd HH:mm:ss", Morocco time).
    transaction_date: str | None = None
    #: ``Extra.CARDBRAND``, e.g. "VISA".
    card_brand: str | None = None
    #: ``Extra.CARDISSUER``.
    card_issuer: str | None = None


@dataclass(frozen=True, kw_only=True)
class CMIOrderTransaction:
    """One transaction of an order, as reported by the status and history queries."""

    status: CMIOrderStatus
    #: CMI's TRANS_STAT code (D, A, C, S, PN, V, R, NW, ERR, CNCL).
    status_code: str
    #: CMI's CHARGE_TYPE_CD: "S" for an authorization/capture, "C" for a refund.
    charge_type: str
    #: True when the goods can be shipped (captured or settled payment).
    shipment_possible: bool
    #: True for a temporary state (pending, reversal required, processing): query again later.
    transient: bool
    #: Authorized amount (ORIG_TRANS_AMT, converted from cents).
    original_amount: Decimal | None = None
    #: Captured amount (CAPTURE_AMT, converted from cents).
    captured_amount: Decimal | None = None
    #: AUTH_DTTM, as sent by CMI ("yyyy-MM-dd HH:mm:ss.S", Morocco time).
    authorized_at: str | None = None
    #: CAPTURE_DTTM, as sent by CMI.
    captured_at: str | None = None
    #: VOID_DTTM (history only), as sent by CMI.
    voided_at: str | None = None
    auth_code: str | None = None
    host_ref_num: str | None = None
    #: PROC_RET_CD: the bank's return code for this transaction ("00" approved).
    host_return_code: str | None = None
    trans_id: str | None = None
    settle_id: str | None = None
    xid: str | None = None
    cavv: str | None = None
    eci: str | None = None
    md_status: str | None = None


@dataclass(frozen=True, kw_only=True)
class CMIOrderStatusResult(CMIApiResponse):
    """Answer to an order status query."""

    #: True when CMI found the order.
    found: bool = False
    #: The order's last successful transaction, or its last failed one when none succeeded.
    transaction: CMIOrderTransaction | None = None
    #: Masked card number (Extra.PAN), e.g. "4000 00** **** 0010".
    masked_pan: str | None = field(default=None, repr=False)


@dataclass(frozen=True, kw_only=True)
class CMIOrderHistoryEntry(CMIOrderTransaction):
    """One line of an order history."""

    #: The TRXn line as sent by CMI.
    raw: str = ""


@dataclass(frozen=True, kw_only=True)
class CMIOrderHistoryResult(CMIApiResponse):
    """Answer to an order history query."""

    found: bool = False
    #: Every transaction of the order, in CMI's TRX1..TRXn order.
    transactions: tuple[CMIOrderHistoryEntry, ...] = ()
