"""Callback verification and CallbackHandler (sync and async)."""

from __future__ import annotations

import asyncio
import logging
from decimal import Decimal
from typing import Any

import pytest

from cmi import CallbackResult, CMIPaymentGateway, parse_form_body

from .conftest import CONFIG, sign_callback


class TestVerifyCallback:
    def test_manual_mode_answers_approved(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        result = gateway.verify_callback(approved_fields)
        assert (result.success, result.verified, result.status) == (True, True, "APPROVED")

    def test_auto_mode_answers_postauth(self, auto_gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        assert auto_gateway.verify_callback(approved_fields).status == "ACTION=POSTAUTH"

    @pytest.mark.parametrize("field", ["amount", "oid", "ProcReturnCode", "currency"])
    def test_tampering_is_detected(self, gateway: CMIPaymentGateway, approved_fields: dict, field: str) -> None:
        result = gateway.verify_callback({**approved_fields, field: "999"})
        assert (result.success, result.verified, result.status) == (False, False, "FAILURE")
        assert "tampering" in result.message

    def test_wrong_store_key(self, approved_fields: dict) -> None:
        other = CMIPaymentGateway(**{**CONFIG, "store_key": "ANOTHER-KEY-1234567"})
        assert other.verify_callback(approved_fields).verified is False

    def test_missing_or_empty_hash(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        for fields in ({}, {k: v for k, v in approved_fields.items() if k != "HASH"}, {**approved_fields, "HASH": ""}):
            result = gateway.verify_callback(fields)
            assert (result.verified, result.status, result.message) == (False, "FAILURE", "Hash not found in callback")

    def test_lower_case_hash_and_encoding_fields(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields = {k: v for k, v in approved_fields.items() if k != "HASH"}
        fields["ENCODING"] = "UTF-8"  # skipped by the hash, whatever its case
        fields["hash"] = sign_callback(fields)["HASH"]
        assert gateway.verify_callback(fields).verified is True

    def test_order_data_on_success(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields = sign_callback(
            {
                **approved_fields,
                "cardHolderName": "ISHAK ZAIL",
                "EXTRA.CARDISSUER": "CIH",
                "txstatus": "Y",
                "EcomPaymentCardExpDateYear": "28",
                "EcomPaymentCardExpDateMonth": "09",
                "eci": "05",
                "paymentType": "CARD",
            }
        )
        data = gateway.verify_callback(fields).order_data
        assert data is not None
        assert data.order_id == "123ABC"
        assert data.amount == Decimal("10.25")
        assert isinstance(data.amount, Decimal)
        assert data.currency == "504"
        assert data.transaction_id == "17327P7GH13718"
        assert (data.return_code, data.response, data.md_status) == ("00", "Approved", "1")
        assert (data.auth_code, data.masked_pan, data.card_brand) == ("746579", "400000***7190", "VISA")
        assert data.transaction_date == "23/11/2026 15:57:06"
        assert (data.host_ref_num, data.acq_stan, data.return_oid) == ("732715056928", "56928", "123ABC")
        assert (data.card_holder_name, data.card_issuer, data.tx_status) == ("ISHAK ZAIL", "CIH", "Y")
        assert (data.card_exp_year, data.card_exp_month, data.eci, data.payment_type) == ("28", "09", "05", "CARD")
        assert data.client_ip == "81.192.141.16"
        # Card and customer data stay out of repr() (logs).
        text = repr(data)
        for secret in ("ISHAK ZAIL", "400000***7190", "81.192.141.16"):
            assert secret not in text
        assert "123ABC" in text

    def test_lower_case_variants(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields = {k: v for k, v in approved_fields.items() if k not in ("MaskedPan", "EXTRA.TRXDATE")}
        fields.update({"maskedPan": "4111***1111", "extra.trxdate": "01/01/2026", "CardHolderName": "Z"})
        data = gateway.verify_callback(sign_callback(fields)).order_data
        assert data is not None
        assert (data.masked_pan, data.transaction_date, data.card_holder_name) == ("4111***1111", "01/01/2026", "Z")

    def test_order_data_on_decline(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields = sign_callback(
            {**approved_fields, "ProcReturnCode": "51", "Response": "Declined", "errMsg": "Insufficient funds"}
        )
        result = gateway.verify_callback(fields)
        assert (result.success, result.verified, result.status) == (False, True, "DECLINED")
        assert approved_fields["ErrMsg"] == ""  # empty: the errMsg spelling is used instead
        assert (result.error_code, result.error_message) == ("51", "Insufficient funds")
        assert result.order_data is not None
        assert result.order_data.return_code == "51"
        assert result.order_data.auth_code is None  # success-only fields are not read

    def test_missing_proc_return_code(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields = sign_callback({k: v for k, v in approved_fields.items() if k != "ProcReturnCode"})
        result = gateway.verify_callback(fields)
        assert (result.status, result.error_code) == ("DECLINED", "")

    def test_repeated_fields_keep_the_last_value(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        fields: dict[str, Any] = dict(approved_fields)
        fields["oid"] = ["FORGED", approved_fields["oid"]]
        result = gateway.verify_callback(fields)
        assert result.verified is True
        assert result.order_data is not None and result.order_data.order_id == "123ABC"

    def test_unparseable_amount_is_zero(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        data = gateway.verify_callback(sign_callback({**approved_fields, "amount": "abc"})).order_data
        assert data is not None and data.amount == Decimal(0)
        data = gateway.verify_callback(sign_callback({**approved_fields, "amount": "12.5MAD"})).order_data
        assert data is not None and data.amount == Decimal("12.5")

    def test_raw_body(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        from urllib.parse import urlencode

        body = urlencode(approved_fields).encode()
        assert gateway.verify_callback(parse_form_body(body)).verified is True
        assert parse_form_body("a=1&a=2&b=") == {"a": ["1", "2"], "b": [""]}

    def test_never_raises(self, gateway: CMIPaymentGateway) -> None:
        class Broken(dict):  # type: ignore[type-arg]
            def __getitem__(self, key: str) -> Any:
                raise RuntimeError("boom")

        result = gateway.verify_callback(Broken(HASH="x"))
        assert (result.verified, result.status) == (False, "FAILURE")


class TestCallbackHandler:
    def test_answers(self, auto_gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        handler = auto_gateway.create_callback_handler(validate_order=lambda r: True)
        assert handler.evaluate(approved_fields)[1].body == "ACTION=POSTAUTH"
        assert handler.evaluate({**approved_fields, "amount": "1"})[1].body == "FAILURE"
        declined = sign_callback({**approved_fields, "ProcReturnCode": "05"})
        assert handler.evaluate(declined)[1].body == "APPROVED"
        assert handler.error_response().status == 500
        assert handler.error_response().body == "FAILURE"

    def test_custom_answers(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        handler = gateway.create_callback_handler(
            validate_order=lambda r: True, success_response="OK", failure_response="NO", declined_response="ACK"
        )
        assert handler.evaluate(approved_fields)[1].body == "OK"
        assert handler.evaluate({**approved_fields, "amount": "1"})[1].body == "NO"
        assert handler.evaluate(sign_callback({**approved_fields, "ProcReturnCode": "05"}))[1].body == "ACK"
        assert handler.error_response().body == "NO"

    def test_validate_order_must_return_true(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        handler = gateway.create_callback_handler(validate_order=lambda r: "yes")
        result = handler.handle(approved_fields)
        assert (result.success, result.status, result.verified) == (False, "FAILURE", True)
        assert "did not return True" in result.message

    def test_validate_order_is_not_called_for_failures(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        calls: list[CallbackResult] = []
        handler = gateway.create_callback_handler(validate_order=lambda r: calls.append(r) or True)
        handler.handle({**approved_fields, "amount": "1"})
        handler.handle(sign_callback({**approved_fields, "ProcReturnCode": "05"}))
        assert calls == []

    def test_hooks(self, gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        seen: list[str] = []
        handler = gateway.create_callback_handler(
            validate_order=lambda r: True,
            on_success=lambda r: seen.append("success"),
            on_failure=lambda r: seen.append(f"failure:{r.verified}"),
        )
        handler.handle(approved_fields)
        handler.handle({**approved_fields, "amount": "1"})
        handler.handle(sign_callback({**approved_fields, "ProcReturnCode": "05"}))
        assert seen == ["success", "failure:False", "failure:True"]

    def test_hook_errors_never_change_the_answer(
        self, gateway: CMIPaymentGateway, approved_fields: dict, caplog: pytest.LogCaptureFixture
    ) -> None:
        def broken(_: CallbackResult) -> None:
            raise RuntimeError("database down")

        handler = gateway.create_callback_handler(validate_order=lambda r: True, on_success=broken)
        with caplog.at_level(logging.ERROR, logger="cmi"):
            result = handler.handle(approved_fields)
        assert result.success is True
        assert handler.get_response(result).body == "APPROVED"
        assert any("database down" in r.getMessage() for r in caplog.records)

    def test_async_hooks_are_refused_by_the_sync_methods(
        self, gateway: CMIPaymentGateway, approved_fields: dict, caplog: pytest.LogCaptureFixture
    ) -> None:
        async def check(_: CallbackResult) -> bool:
            return True

        async def hook(_: CallbackResult) -> None:
            return None

        handler = gateway.create_callback_handler(validate_order=check, on_failure=hook)
        with caplog.at_level(logging.ERROR, logger="cmi"):
            result = handler.handle(approved_fields)
        assert result.status == "FAILURE"
        assert "async" in result.message
        assert sum("async" in r.getMessage() for r in caplog.records) == 2

    def test_async_handler(self, auto_gateway: CMIPaymentGateway, approved_fields: dict) -> None:
        seen: list[str] = []

        async def check(result: CallbackResult) -> bool:
            await asyncio.sleep(0)
            return result.order_data is not None and result.order_data.amount == Decimal("10.25")

        async def on_success(_: CallbackResult) -> None:
            seen.append("async success")

        handler = auto_gateway.create_callback_handler(
            validate_order=check, on_success=on_success, on_failure=lambda r: seen.append("sync failure")
        )
        result = asyncio.run(handler.handle_async(approved_fields))
        assert result.status == "ACTION=POSTAUTH"
        result = asyncio.run(handler.handle_async({**approved_fields, "amount": "1"}))
        assert result.status == "FAILURE"
        assert seen == ["async success", "sync failure"]

        def sync_check(_: CallbackResult) -> bool:
            raise ValueError("no such order")

        handler = auto_gateway.create_callback_handler(validate_order=sync_check)
        result, answer = asyncio.run(handler.evaluate_async(approved_fields))
        assert answer.body == "FAILURE"
        assert "no such order" in result.message

    def test_warns_once_without_validate_order(
        self, auto_gateway: CMIPaymentGateway, approved_fields: dict, caplog: pytest.LogCaptureFixture
    ) -> None:
        handler = auto_gateway.create_callback_handler()
        with caplog.at_level(logging.WARNING, logger="cmi"):
            handler.handle(approved_fields)
            handler.handle(approved_fields)
        warnings = [r for r in caplog.records if "no validate_order" in r.getMessage()]
        assert len(warnings) == 1
        assert "Payments are captured" in warnings[0].getMessage()

        caplog.clear()
        checked = auto_gateway.create_callback_handler(validate_order=lambda r: True)
        with caplog.at_level(logging.WARNING, logger="cmi"):
            checked.handle(approved_fields)
        assert not caplog.records

    def test_support_get_method_warns(self, gateway: CMIPaymentGateway, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="cmi"):
            handler = gateway.create_callback_handler(support_get_method=True)
        assert handler.supports_get_method is True
        assert any("query strings" in r.getMessage() for r in caplog.records)
        assert gateway.create_callback_handler().supports_get_method is False
