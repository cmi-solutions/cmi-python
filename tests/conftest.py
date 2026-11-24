from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cmi import CMIPaymentGateway
from cmi.standard import _hash

FIXTURES = Path(__file__).parent / "fixtures"

#: Vectors computed by running CMI's reference PHP scripts (2.SendData.php, callback.php)
#: with PHP 8.3 and the store key "TEST1234" (copied from cmi-node's php-parity tests).
PARITY: dict[str, Any] = json.loads((FIXTURES / "php_parity.json").read_text(encoding="utf-8"))
STORE_KEY = PARITY["store_key"]

CONFIG: dict[str, Any] = {
    "store_key": STORE_KEY,
    "client_id": "600200127",
    "gateway_url": "https://testpayment.cmi.co.ma/fim/est3Dgate",
    "storetype": "3d_pay_hosting",
    "trantype": "PreAuth",
    "callback_url": "https://shop.example.ma/callback",
}

BASE_REQUEST: dict[str, Any] = {
    "amount": "150.00",
    "currency": "504",
    "BillToName": "Ishak Zail",
    "email": "customer@example.com",
    "okUrl": "https://shop.example.ma/ok",
    "failUrl": "https://shop.example.ma/fail",
    "shopUrl": "https://shop.example.ma",
}


@pytest.fixture
def gateway() -> CMIPaymentGateway:
    return CMIPaymentGateway(**CONFIG)


@pytest.fixture
def auto_gateway() -> CMIPaymentGateway:
    return CMIPaymentGateway(**CONFIG, confirmation_mode="auto")


@pytest.fixture
def approved_fields() -> dict[str, str]:
    """An authentic, approved callback (PHP-signed)."""
    return dict(PARITY["callback_cases"][0]["fields"])


def sign_callback(fields: dict[str, Any], key: str = STORE_KEY) -> dict[str, Any]:
    """Re-sign callback fields the way CMI does (HASH over every other field)."""
    unsigned = {k: v for k, v in fields.items() if k.lower() != "hash"}
    return {**unsigned, "HASH": _hash.generate_for_callback(unsigned, key)}
