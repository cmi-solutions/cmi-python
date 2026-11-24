"""Parity with CMI's reference PHP scripts (PackageIntegrationEcomCmi_V2.0/2.Scripts/PHP).

The expected values were computed by running the PHP reference code itself with PHP 8.3
(they are the same vectors cmi-node is tested against). Do not edit them by hand.
"""

from __future__ import annotations

from functools import cmp_to_key

import pytest

from cmi import CMIPaymentGateway, CMIValidationError
from cmi._php import php_html_entity_decode, php_strnatcasecmp
from cmi.standard import _hash
from cmi.standard._sanitize import apply_document_rule, remove_accents

from .conftest import CONFIG, PARITY, STORE_KEY, sign_callback

REQUEST_CASES = PARITY["request_cases"]
CALLBACK_CASES = PARITY["callback_cases"]


@pytest.mark.parametrize("case", REQUEST_CASES, ids=[c["name"] for c in REQUEST_CASES])
def test_payment_request_hash_matches_php(gateway: CMIPaymentGateway, case: dict) -> None:
    params = gateway.create_payment_params(case["request"])
    assert params["hash"] == case["phpHash"]


def test_posts_exactly_the_values_it_hashes(gateway: CMIPaymentGateway) -> None:
    params = gateway.create_payment_params({**REQUEST_CASES[0]["request"], "note": "  hello  "})
    assert params["note"] == "hello"
    posted = {k: v for k, v in params.items() if k != "hash"}
    assert _hash.generate(posted, STORE_KEY) == params["hash"]


@pytest.mark.parametrize("case", CALLBACK_CASES, ids=[c["name"] for c in CALLBACK_CASES])
def test_callback_answer_matches_php(auto_gateway: CMIPaymentGateway, case: dict) -> None:
    handler = auto_gateway.create_callback_handler()
    result = auto_gateway.verify_callback(case["fields"])
    assert result.verified is True
    assert handler.get_response(result).body == case["phpAnswer"]


def test_tampered_callback_answers_failure(auto_gateway: CMIPaymentGateway) -> None:
    handler = auto_gateway.create_callback_handler()
    result = auto_gateway.verify_callback({**CALLBACK_CASES[0]["fields"], "amount": "1.00"})
    assert result.verified is False
    assert handler.get_response(result).body == "FAILURE"


def test_authentic_decline_is_declined_never_approved(auto_gateway: CMIPaymentGateway) -> None:
    result = auto_gateway.verify_callback(CALLBACK_CASES[1]["fields"])
    assert result.success is False
    assert result.status == "DECLINED"


def test_proc_return_code_0_is_a_decline(auto_gateway: CMIPaymentGateway) -> None:
    fields = sign_callback({**CALLBACK_CASES[0]["fields"], "ProcReturnCode": "0"})
    assert auto_gateway.verify_callback(fields).status == "DECLINED"


@pytest.mark.parametrize(("raw", "expected"), list(PARITY["accent_cases"].items()))
def test_str_without_accents(raw: str, expected: str) -> None:
    assert remove_accents(raw) == expected


def test_sorts_field_names_like_natcasesort() -> None:
    keys = [
        "price10",
        "price2",
        "price1",
        "qty10",
        "qty9",
        "_charset_",
        "amount",
        "EXTRA.TRXDATE",
        "BillToName",
        "item007",
        "item7",
    ]
    assert sorted(keys, key=cmp_to_key(php_strnatcasecmp)) == [
        "amount",
        "BillToName",
        "EXTRA.TRXDATE",
        "item007",
        "item7",
        "price1",
        "price2",
        "price10",
        "qty9",
        "qty10",
        "_charset_",
    ]


def test_decodes_entities_like_html_entity_decode() -> None:
    decoded = php_html_entity_decode("Tom &amp; Jerry &#39;x&#x27; &eacute; &apos; &AMP; &euro;")
    assert decoded == "Tom & Jerry 'x' é &apos; &AMP; €"


def test_document_rule_of_the_cmi_guide() -> None:
    assert apply_document_rule("document abc") == "document.abc"
    assert apply_document_rule("documentabc") == "document.bc"
    assert apply_document_rule("document.bc") == "document.bc"
    assert apply_document_rule("DOCUMENT abc") == "DOCUMENT.abc"
    assert _hash.generate({"description": "Achat documentation"}, "K") == _hash.generate(
        {"description": "Achat document.tion"}, "K"
    )


@pytest.mark.parametrize("tel", ["0612345678", "0522123456", "0021201020304", "+212612345678", "06 12 34 56 78"])
def test_accepts_moroccan_phone_numbers(gateway: CMIPaymentGateway, tel: str) -> None:
    gateway.create_payment_params({**REQUEST_CASES[0]["request"], "tel": tel})


def test_rejects_a_bill_to_name_with_no_character_cmi_accepts(gateway: CMIPaymentGateway) -> None:
    with pytest.raises(CMIValidationError, match="BillToName"):
        gateway.create_payment_params({**REQUEST_CASES[0]["request"], "BillToName": "محمد العلوي"})


def test_drops_an_optional_billing_field_the_cleaning_leaves_empty(gateway: CMIPaymentGateway) -> None:
    params = gateway.create_payment_params({**REQUEST_CASES[0]["request"], "BillToCity": "الرباط"})
    assert not any(k.lower() == "billtocity" for k in params)


class TestValidateOrder:
    """validate_order runs before CMI is answered (CMI's integration guide)."""

    approved = CALLBACK_CASES[0]["fields"]

    def run(self, **options: object) -> tuple[str, list[str]]:
        gateway = CMIPaymentGateway(**CONFIG, confirmation_mode="auto")
        order: list[str] = []
        handler = gateway.create_callback_handler(
            **options,
            on_success=lambda r: order.append("on_success"),
            on_failure=lambda r: order.append("on_failure"),
        )
        result, answer = handler.evaluate(self.approved)
        order.append("answer")
        handler.notify(result)
        return answer.body, order

    def test_answers_postauth_when_the_order_matches(self) -> None:
        from decimal import Decimal

        body, order = self.run(validate_order=lambda r: r.order_data.amount == Decimal("10.25"))
        assert body == "ACTION=POSTAUTH"
        assert order == ["answer", "on_success"]

    def test_answers_failure_when_the_order_does_not_match(self) -> None:
        body, order = self.run(validate_order=lambda r: False)
        assert body == "FAILURE"
        assert order == ["answer", "on_failure"]

    def test_answers_failure_when_validate_order_raises(self) -> None:
        def broken(_: object) -> bool:
            raise RuntimeError("database down")

        body, _ = self.run(validate_order=broken)
        assert body == "FAILURE"

    def test_is_applied_by_handle(self) -> None:
        gateway = CMIPaymentGateway(**CONFIG, confirmation_mode="auto")
        handler = gateway.create_callback_handler(validate_order=lambda r: False)
        result = handler.handle(self.approved)
        assert result.status == "FAILURE"
        assert handler.get_response(result).body == "FAILURE"
