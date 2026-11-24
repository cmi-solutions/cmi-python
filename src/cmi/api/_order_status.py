"""Reading CMI order statuses: TRANS_STAT codes, amounts in cents, ORDERSTATUS name:value
text and the TRXn lines of an order history."""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, NamedTuple

from .._compat import js_trim
from .types import CMIOrderHistoryEntry, CMIOrderStatus, CMIOrderTransaction


class StatusInfo(NamedTuple):
    status: CMIOrderStatus
    shipment_possible: bool
    transient: bool


_STATUSES: dict[str, StatusInfo] = {
    "D": StatusInfo("declined", False, False),
    "A": StatusInfo("preauthorized", False, False),
    "C": StatusInfo("captured", True, False),
    "S": StatusInfo("settled", True, False),
    "V": StatusInfo("voided", False, False),
    "PN": StatusInfo("pending", False, True),
    "R": StatusInfo("reversal_required", False, True),
    "NW": StatusInfo("processing", False, True),
    "ERR": StatusInfo("error", False, False),
    "CNCL": StatusInfo("cancelled", False, False),
}


def describe_status(status_code: str, charge_type: str) -> StatusInfo:
    """CMI's transaction status table (TRANS_STAT x CHARGE_TYPE_CD)."""
    code = js_trim(status_code).upper()
    charge = js_trim(charge_type).upper()
    if charge == "C" and code in ("C", "S"):
        return StatusInfo("refunded", False, False)
    return _STATUSES.get(code, StatusInfo("unknown", False, False))


def cents_to_amount(value: str | None) -> Decimal | None:
    """ "9196" (cents) -> Decimal("91.96"). None when empty or not a whole number."""
    text = js_trim(value) if value is not None else ""
    if not text or not re.fullmatch(r"-?[0-9]+", text):
        return None
    return Decimal(int(text)) / 100


def _non_empty(value: str | None) -> str | None:
    text = js_trim(value) if value is not None else ""
    return text or None


_STATUS_NAME = re.compile(r"(^|\s)([A-Z][A-Z0-9_]*):")


def parse_order_status_text(text: str) -> dict[str, str]:
    """Read the ORDERSTATUS text: "ORD_ID:x CHARGE_TYPE_CD:S ... AUTH_DTTM:2017-05-20 14:18:00.427 ...".

    Pairs are tab-separated; spaces are accepted too (values such as dates may contain spaces,
    so a new pair only starts at a name made of capitals, digits and underscores). One forward
    scan: the time grows linearly with the text's size.
    """
    pairs: dict[str, str] = {}
    names = list(_STATUS_NAME.finditer(text))
    for index, match in enumerate(names):
        value_end = names[index + 1].start() if index + 1 < len(names) else len(text)
        pairs[match.group(2)] = js_trim(text[match.end() : value_end])
    return pairs


def _transaction_fields(fields: Mapping[str, str | None]) -> dict[str, Any]:
    status_code = _non_empty(fields.get("statusCode")) or ""
    charge_type = _non_empty(fields.get("chargeType")) or ""
    info = describe_status(status_code, charge_type)
    return {
        "status": info.status,
        "shipment_possible": info.shipment_possible,
        "transient": info.transient,
        "status_code": status_code,
        "charge_type": charge_type,
        "original_amount": cents_to_amount(fields.get("originalAmount")),
        "captured_amount": cents_to_amount(fields.get("capturedAmount")),
        "authorized_at": _non_empty(fields.get("authorizedAt")),
        "captured_at": _non_empty(fields.get("capturedAt")),
        "auth_code": _non_empty(fields.get("authCode")),
        "host_ref_num": _non_empty(fields.get("hostRefNum")),
        "host_return_code": _non_empty(fields.get("hostReturnCode")),
        "trans_id": _non_empty(fields.get("transId")),
        "settle_id": _non_empty(fields.get("settleId")),
        "xid": _non_empty(fields.get("xid")),
        "cavv": _non_empty(fields.get("cavv")),
        "eci": _non_empty(fields.get("eci")),
        "md_status": _non_empty(fields.get("mdStatus")),
    }


def transaction_from_status_fields(fields: Mapping[str, str]) -> CMIOrderTransaction:
    """Build a transaction from the status fields (Extra elements, ORDERSTATUS as fallback)."""
    return CMIOrderTransaction(
        **_transaction_fields(
            {
                "statusCode": fields.get("TRANS_STAT"),
                "chargeType": fields.get("CHARGE_TYPE_CD"),
                "originalAmount": fields.get("ORIG_TRANS_AMT"),
                "capturedAmount": fields.get("CAPTURE_AMT"),
                "authorizedAt": fields.get("AUTH_DTTM"),
                "capturedAt": fields.get("CAPTURE_DTTM"),
                "authCode": fields.get("AUTH_CODE"),
                "hostRefNum": fields.get("HOST_REF_NUM"),
                "hostReturnCode": fields.get("PROC_RET_CD"),
                "transId": fields.get("TRANS_ID"),
                "settleId": fields.get("SETTLEID"),
                "xid": fields.get("XID_3D"),
                "cavv": fields.get("CAVV_3D"),
                "eci": fields.get("ECI_3D"),
                "mdStatus": fields.get("MDSTATUS"),
            }
        )
    )


# The TRXn columns, in CMI's order.
_HISTORY_COLUMNS = (
    "chargeType", "statusCode", "originalAmount", "capturedAmount", "authorizedAt", "capturedAt",
    "voidedAt", "hostRefNum", "authCode", "hostReturnCode", "transId", "settleId", "xid", "cavv",
    "eci", "mdStatus",
)  # fmt: skip
_TAIL_COLUMNS = ("hostRefNum", "authCode", "hostReturnCode", "transId", "settleId", "xid", "cavv", "eci", "mdStatus")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?")


def _history_columns(line: str) -> dict[str, str]:
    """Split a TRXn line into its columns.

    CMI documents the line as tab-separated, with empty columns kept. Lines where the tabs
    were turned into spaces are read too: dates ("2017-05-20 14:18:00.427") are joined back,
    and the dates fill the authorized / captured / voided columns in turn.
    """
    columns: dict[str, str] = {}
    if "\t" in line:
        for index, value in enumerate(line.split("\t")):
            if index < len(_HISTORY_COLUMNS):
                columns[_HISTORY_COLUMNS[index]] = js_trim(value)
        return columns

    tokens = re.split(r"\s+", js_trim(line))
    values: list[str] = []
    i = 0
    while i < len(tokens):
        if _DATE.fullmatch(tokens[i]) and i + 1 < len(tokens) and _TIME.fullmatch(tokens[i + 1]):
            values.append(f"{tokens[i]} {tokens[i + 1]}")
            i += 2
        else:
            values.append(tokens[i])
            i += 1
    for name, value in zip(("chargeType", "statusCode", "originalAmount", "capturedAmount"), values, strict=False):
        columns[name] = value
    rest = values[4:]
    for date_column in ("authorizedAt", "capturedAt", "voidedAt"):
        if rest and _DATE.fullmatch(rest[0].split(" ")[0]):
            columns[date_column] = rest.pop(0)
        else:
            break
    for name, value in zip(_TAIL_COLUMNS, rest, strict=False):
        columns[name] = value
    return columns


def parse_history_line(line: str) -> CMIOrderHistoryEntry:
    """Read one TRXn line of an order history."""
    columns = _history_columns(line)
    return CMIOrderHistoryEntry(
        **_transaction_fields(columns),
        voided_at=_non_empty(columns.get("voidedAt")),
        raw=line,
    )


def history_lines(extra: Mapping[str, str]) -> list[str]:
    """The TRX1..TRXn lines of an order history, in order (by number, not by tag order)."""
    numbered = []
    for key, value in extra.items():
        match = re.fullmatch(r"TRX([0-9]+)", key)
        if match:
            numbered.append((int(match.group(1)), value))
    numbered.sort(key=lambda item: item[0])
    return [value for _, value in numbered if js_trim(value) != ""]
