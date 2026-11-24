"""CMIPaymentGateway: configuration, payment parameters and the payment form."""

from __future__ import annotations

import copy
import logging
import pickle
import re
from decimal import Decimal
from typing import Any

import pytest

from cmi import CMIPaymentGateway, CMIValidationError, format_amount
from cmi.standard import _hash

from .conftest import BASE_REQUEST, CONFIG, STORE_KEY


def params_for(gateway: CMIPaymentGateway, **fields: Any) -> dict[str, str]:
    return gateway.create_payment_params({**BASE_REQUEST, **fields})


# =============================================================================== configuration


class TestConfiguration:
    def test_valid_config(self, gateway: CMIPaymentGateway) -> None:
        assert gateway.confirmation_mode == "manual"
        assert gateway.get_config() == {
            "client_id": "600200127",
            "gateway_url": "https://testpayment.cmi.co.ma/fim/est3Dgate",
            "storetype": "3d_pay_hosting",
            "trantype": "PreAuth",
            "callback_url": "https://shop.example.ma/callback",
            "confirmation_mode": "manual",
            "account_type": "inshore",
        }

    @pytest.mark.parametrize("field", ["store_key", "client_id", "gateway_url", "storetype", "trantype"])
    def test_missing_required_field(self, field: str) -> None:
        with pytest.raises(CMIValidationError, match=f"Missing required config field: {field}"):
            CMIPaymentGateway(**{**CONFIG, field: ""})

    def test_unknown_keyword_is_a_type_error(self) -> None:
        with pytest.raises(TypeError):
            CMIPaymentGateway(**CONFIG, storeKey="x")  # type: ignore[call-arg]

    @pytest.mark.parametrize("bad", ["12a", "-1", "1.5", "abc"])
    def test_client_id_must_be_digits(self, bad: str) -> None:
        with pytest.raises(CMIValidationError, match="client_id must be numeric"):
            CMIPaymentGateway(**{**CONFIG, "client_id": bad})

    def test_client_id_may_be_an_int(self) -> None:
        gateway = CMIPaymentGateway(**{**CONFIG, "client_id": 600200127})
        assert params_for(gateway)["clientId"] == "600200127"

    @pytest.mark.parametrize("url", ["testpayment.cmi.co.ma/fim", "ftp://x.ma/fim", "https://", "not a url"])
    def test_invalid_gateway_url(self, url: str) -> None:
        with pytest.raises(CMIValidationError, match="gateway_url"):
            CMIPaymentGateway(**{**CONFIG, "gateway_url": url})

    def test_http_only_for_local_hosts(self) -> None:
        with pytest.raises(CMIValidationError, match="https"):
            CMIPaymentGateway(**{**CONFIG, "gateway_url": "http://testpayment.cmi.co.ma/fim/est3Dgate"})
        with pytest.raises(CMIValidationError, match="https"):
            CMIPaymentGateway(**{**CONFIG, "callback_url": "http://shop.example.ma/callback"})
        for local in ["http://localhost:8080/x", "http://shop.localhost/x", "http://127.0.0.1/x", "http://[::1]:90/x"]:
            CMIPaymentGateway(**{**CONFIG, "gateway_url": local, "callback_url": local})

    def test_callback_url_is_optional(self) -> None:
        gateway = CMIPaymentGateway(**{**CONFIG, "callback_url": None})
        assert "callbackUrl" not in params_for(gateway)

    def test_unsupported_storetype_and_trantype(self) -> None:
        with pytest.raises(CMIValidationError, match="Unsupported store type"):
            CMIPaymentGateway(**{**CONFIG, "storetype": "hosted"})
        with pytest.raises(CMIValidationError, match="Unsupported transaction type"):
            CMIPaymentGateway(**{**CONFIG, "trantype": "Sale"})

    def test_case_insensitive_values(self) -> None:
        gateway = CMIPaymentGateway(
            **{**CONFIG, "storetype": "3D_PAY_HOSTING", "trantype": "preauth"},
            confirmation_mode="AUTO",
            account_type="InShore",
        )
        assert gateway.confirmation_mode == "auto"
        params = params_for(gateway)
        assert params["storetype"] == "3d_pay_hosting"
        assert params["trantype"] == "preauth"

    def test_invalid_modes(self) -> None:
        with pytest.raises(CMIValidationError, match="Unsupported confirmation mode"):
            CMIPaymentGateway(**CONFIG, confirmation_mode="later")
        with pytest.raises(CMIValidationError, match="Unsupported account type"):
            CMIPaymentGateway(**CONFIG, account_type="abroad")

    def test_from_dict_accepts_node_and_python_spellings(self) -> None:
        gateway = CMIPaymentGateway.from_dict(
            {
                "storeKey": STORE_KEY,
                "CLIENTID": "600200127",
                "gateway_url": CONFIG["gateway_url"],
                "storetype": "3d_pay_hosting",
                "trantype": "PreAuth",
                "confirmationMode": "auto",
            }
        )
        assert gateway.confirmation_mode == "auto"

    def test_from_dict_rejects_unknown_and_duplicate_fields(self) -> None:
        with pytest.raises(CMIValidationError, match="Unknown configuration field"):
            CMIPaymentGateway.from_dict({**CONFIG, "storeky": "x"})
        with pytest.raises(CMIValidationError, match="Duplicate configuration field"):
            CMIPaymentGateway.from_dict({**CONFIG, "storeKey": "other"})

    def test_warns_once_about_a_short_store_key(self, caplog: pytest.LogCaptureFixture) -> None:
        import cmi.standard.gateway as module

        module._warned_weak_key = False
        with caplog.at_level(logging.WARNING, logger="cmi"):
            CMIPaymentGateway(**CONFIG)
            CMIPaymentGateway(**CONFIG)
        assert sum("shorter than 16" in r.message for r in caplog.records) == 1
        caplog.clear()
        module._warned_weak_key = False
        with caplog.at_level(logging.WARNING, logger="cmi"):
            CMIPaymentGateway(**{**CONFIG, "store_key": "k" * 32})
        assert not caplog.records


# =============================================================================== secrets


class TestSecrets:
    KEY = "CANARY-store-key-0123456789"

    def test_store_key_never_shows(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.DEBUG, logger="cmi"):
            gateway = CMIPaymentGateway(**{**CONFIG, "store_key": self.KEY}, confirmation_mode="auto")
            params = params_for(gateway, hash="forged")
            form = gateway.generate_payment_form(params)
            result = gateway.verify_callback({**params, "ProcReturnCode": "00"})
            handler = gateway.create_callback_handler()
            handler.handle({"HASH": "x"})
        outputs = [
            repr(gateway),
            str(gateway),
            str(gateway.get_config()),
            form,
            str(params),
            repr(result),
            *(r.getMessage() for r in caplog.records),
        ]
        for text in outputs:
            assert self.KEY not in text
        assert "store_key='********'" in repr(gateway)
        assert not any(self.KEY in str(getattr(gateway, slot, "")) for slot in ("_builder", "_verifier"))

    def test_gateway_cannot_be_pickled(self, gateway: CMIPaymentGateway) -> None:
        with pytest.raises(TypeError, match="cannot be pickled"):
            pickle.dumps(gateway)

    def test_secret_string(self) -> None:
        from cmi import SecretString

        secret = SecretString("s3cret")
        assert str(secret) == "********"
        assert repr(secret) == "SecretString(********)"
        assert f"{secret}" == "********"
        assert len(secret) == 6
        assert secret.equals("s3cret")
        assert secret.equals(SecretString("s3cret"))
        assert not secret.equals("other")
        assert copy.deepcopy(secret) is secret
        with pytest.raises(TypeError):
            pickle.dumps(secret)
        with pytest.raises(CMIValidationError):
            SecretString("")


# =============================================================================== payment parameters


class TestPaymentParams:
    def test_valid_request(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway, oid="ORDER-1", rnd="abcdef")
        assert params == {
            "oid": "ORDER-1",
            "rnd": "abcdef",
            "clientId": "600200127",
            "trantype": "PreAuth",
            "amount": "150.00",
            "currency": "504",
            "storetype": "3d_pay_hosting",
            "email": "customer@example.com",
            "BillToName": "Ishak Zail",
            "lang": "fr",
            "okUrl": "https://shop.example.ma/ok",
            "failUrl": "https://shop.example.ma/fail",
            "shopUrl": "https://shop.example.ma",
            "hashAlgorithm": "ver3",
            "encoding": "UTF-8",
            "callbackUrl": "https://shop.example.ma/callback",
            "AutoRedirect": "false",
            "hash": params["hash"],
        }
        assert params["hash"] == _hash.generate({k: v for k, v in params.items() if k != "hash"}, STORE_KEY)

    def test_mapping_and_keywords(self, gateway: CMIPaymentGateway) -> None:
        params = gateway.create_payment_params(BASE_REQUEST, oid="KW-1", lang="en")
        assert params["oid"] == "KW-1"
        assert params["lang"] == "en"
        assert gateway.create_payment_params(**BASE_REQUEST)["amount"] == "150.00"
        with pytest.raises(TypeError, match="both"):
            gateway.create_payment_params(BASE_REQUEST, amount=10)

    def test_generated_oid_and_rnd(self, gateway: CMIPaymentGateway) -> None:
        first, second = params_for(gateway), params_for(gateway)
        assert re.fullmatch(r"ORD-[0-9]+-[0-9A-F]{8}", first["oid"])
        assert first["oid"] != second["oid"]
        assert re.fullmatch(r"[A-Za-z]{20}", first["rnd"])
        assert first["rnd"] != second["rnd"]

    @pytest.mark.parametrize(
        ("amount", "expected"),
        [
            ("125.6578", "125.66"),
            (125.6578, "125.66"),
            (1.005, "1.01"),
            ("9.995", "10.00"),
            (100, "100.00"),
            (Decimal("19.999"), "20.00"),
            (19.99 * 3, "59.97"),
            (" 10.25 ", "10.25"),
        ],
    )
    def test_amount_is_rounded_and_hashed(self, gateway: CMIPaymentGateway, amount: Any, expected: str) -> None:
        params = params_for(gateway, amount=amount)
        assert params["amount"] == expected
        assert params["hash"] == _hash.generate({k: v for k, v in params.items() if k != "hash"}, STORE_KEY)

    @pytest.mark.parametrize(
        ("amount", "message"),
        [
            (0, "greater than or equal to 1"),
            (-5, "greater than or equal to 1"),
            ("0.99", "greater than or equal to 1"),
            ("20a", "Invalid amount format"),
            ("1,5", "Invalid amount format"),
            (float("nan"), "Invalid amount"),
            (True, "Invalid amount"),
            (None, "Amount is required"),
            ([1], "Invalid amount"),
        ],
    )
    def test_invalid_amounts(self, gateway: CMIPaymentGateway, amount: Any, message: str) -> None:
        with pytest.raises(CMIValidationError, match=message):
            params_for(gateway, amount=amount)

    def test_case_insensitive_field_names(self, gateway: CMIPaymentGateway) -> None:
        params = gateway.create_payment_params(
            {
                "AMOUNT": "10",
                "Currency": "mad",
                "billtoname": "A B",
                "EMAIL": "a@b.ma",
                "okurl": "https://x.ma/ok",
                "FAILURL": "https://x.ma/f",
                "shopurl": "https://x.ma",
            }
        )
        assert params["BillToName"] == "A B"
        assert params["okUrl"] == "https://x.ma/ok"
        assert params["currency"] == "504"

    def test_duplicate_fields(self, gateway: CMIPaymentGateway) -> None:
        with pytest.raises(CMIValidationError, match="Duplicate field"):
            gateway.create_payment_params({**BASE_REQUEST, "billtoname": "Other"})
        with pytest.raises(CMIValidationError, match="Duplicate fields"):
            gateway.create_payment_params({**BASE_REQUEST, "note": "a", "NOTE": "b"})

    def test_urls(self, gateway: CMIPaymentGateway) -> None:
        assert params_for(gateway, okUrl="myapp://success")["okUrl"] == "myapp://success"
        for bad in ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "nope", ""]:
            with pytest.raises(CMIValidationError, match="okUrl"):
                params_for(gateway, okUrl=bad)

    def test_email(self, gateway: CMIPaymentGateway) -> None:
        assert params_for(gateway, email="Customer@Example.com")["email"] == "customer@example.com"
        for bad in ["nope", "a@b", "a b@c.ma", "a@b.ma\n"]:
            with pytest.raises(CMIValidationError, match="email"):
                params_for(gateway, email=bad)
        with pytest.raises(CMIValidationError, match="64"):
            params_for(gateway, email="a" * 60 + "@b.ma")

    def test_currency_rules(self) -> None:
        inshore = CMIPaymentGateway(**CONFIG)
        assert params_for(inshore, currency="MAD")["currency"] == "504"
        with pytest.raises(CMIValidationError, match="Inshore accounts only accept MAD"):
            params_for(inshore, currency="EUR")
        with pytest.raises(CMIValidationError, match="Unsupported currency"):
            params_for(inshore, currency="XYZ")

        display = params_for(inshore, amountCur=15, symbolCur="840")
        assert (display["amountCur"], display["symbolCur"]) == ("15.00", "USD")
        with pytest.raises(CMIValidationError, match="together"):
            params_for(inshore, amountCur=15)
        with pytest.raises(CMIValidationError, match="together"):
            params_for(inshore, symbolCur="USD")
        with pytest.raises(CMIValidationError, match="should not be MAD"):
            params_for(inshore, amountCur=15, symbolCur="MAD")

        offshore = CMIPaymentGateway(**CONFIG, account_type="offshore")
        assert params_for(offshore, currency="EUR")["currency"] == "978"
        with pytest.raises(CMIValidationError, match="Offshore accounts cannot use MAD"):
            params_for(offshore)
        with pytest.raises(CMIValidationError, match="amountCur or symbolCur"):
            params_for(offshore, currency="EUR", amountCur=15, symbolCur="USD")

    def test_language(self, gateway: CMIPaymentGateway) -> None:
        assert params_for(gateway, lang="EN")["lang"] == "en"
        assert params_for(gateway, lang="arabic")["lang"] == "ar"
        with pytest.raises(CMIValidationError, match="Unsupported language"):
            params_for(gateway, lang="xx")

    def test_optional_fields(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(
            gateway,
            tel="+212 6 12 34 56 78",
            description="d" * 200,
            BillToCompany="CMI <SA>",
            BillToStreet2="Bd   Zerktouni",
            BillToStreet3="Etage 2",
            BillToCity="Fès",
            BillToCountry="504",
            BillToTelVoice=212522,
        )
        assert params["description"] == "d" * 125
        assert params["BillToCompany"] == "CMI SA"
        assert params["BillToStreet2"] == "Bd   Zerktouni"
        assert params["BillToCity"] == "Fes"
        assert params["BillToTelVoice"] == "212522"

    def test_field_rules(self, gateway: CMIPaymentGateway) -> None:
        cases: list[tuple[dict[str, Any], str]] = [
            ({"phone": "0612345678"}, "Use 'tel'"),
            ({"tel": "06-ABC"}, "Invalid phone"),
            ({"tel": "0" * 33}, "Invalid phone|32"),
            ({"oid": ""}, "oid must be a non-empty"),
            ({"oid": "x" * 65}, "64"),
            ({"rnd": "x" * 21}, "20"),
            ({"hashAlgorithm": "ver2"}, "ver3"),
            ({"hashAlgorithm": " "}, "cannot be empty"),
            ({"encoding": "latin1"}, "UTF-8"),
            ({"AutoRedirect": "true"}, "boolean"),
            ({"sessiontimeout": 10}, "between 30 and 2700"),
            ({"sessiontimeout": 3000}, "between 30 and 2700"),
            ({"sessiontimeout": "600"}, "must be a number"),
            ({"BillToName": "x" * 256}, "255"),
            ({"BillToCity": "x" * 65}, "64"),
            ({"BillToCountry": "MAR1"}, "3"),
            ({"BillToStreet2": " "}, "non-empty"),
        ]
        for fields, message in cases:
            with pytest.raises(CMIValidationError, match=message):
                params_for(gateway, **fields)

    def test_flags_are_posted_as_cmi_expects(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway, AutoRedirect=True, redirectGet=True, sessiontimeout=600)
        assert (params["AutoRedirect"], params["redirectGet"], params["sessiontimeout"]) == ("true", "true", "600")
        assert params["hash"] == _hash.generate({k: v for k, v in params.items() if k != "hash"}, STORE_KEY)

    def test_callback_response_false_turns_the_callback_off(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway, CallbackResponse=False)
        assert params["CallbackResponse"] == "false"
        assert "callbackUrl" not in params
        assert params_for(gateway, CallbackResponse=True)["callbackUrl"] == CONFIG["callback_url"]

    def test_custom_fields(self, gateway: CMIPaymentGateway, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="cmi"):
            params = params_for(
                gateway,
                id1="ITEM-1",
                qty1=2,
                price1=14.99,
                total1=29.98,
                flag=True,
                long="x" * 300,
                HASH="forged",
                clientid="999",
            )
        assert (params["id1"], params["qty1"], params["price1"], params["total1"]) == ("ITEM-1", "2", "14.99", "29.98")
        assert params["flag"] == "true"
        assert params["long"] == "x" * 255
        assert params["clientId"] == "600200127"
        assert [k for k in params if k.lower() == "hash"] == ["hash"]
        assert params["hash"] != "forged"
        assert any("truncated" in r.message for r in caplog.records)
        assert any("hash is computed by the SDK" in r.message for r in caplog.records)

    def test_none_means_not_given(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway, oid=None, tel=None, description=None, note=None)
        assert "tel" not in params and "description" not in params and "note" not in params
        assert params["oid"].startswith("ORD-")


# =============================================================================== payment form


class TestPaymentForm:
    def test_form_posts_to_the_gateway_and_submits_itself(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway)
        html = gateway.generate_payment_form(params)
        assert html.startswith("<!DOCTYPE html>")
        assert '<form method="POST" action="https://testpayment.cmi.co.ma/fim/est3Dgate"' in html
        assert "HTMLFormElement.prototype.submit.call(document.forms.namedItem('paymentForm'))" in html
        for key, value in params.items():
            assert f'<input type="hidden" name="{key}" value="{value}" />' in html
        assert "nonce=" not in html

    def test_values_are_escaped(self, gateway: CMIPaymentGateway) -> None:
        params = params_for(gateway, note='"><script>alert(1)</script>', okUrl="https://x.ma/ok?a=1&b='2'")
        html = gateway.generate_payment_form(params)
        assert "<script>alert(1)" not in html
        assert "&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in html
        assert "https://x.ma/ok?a=1&amp;b=&#39;2&#39;" in html

    def test_placeholders_in_values_are_not_replaced(self, gateway: CMIPaymentGateway) -> None:
        html = gateway.generate_payment_form({"note": "__NONCE__ __ACTION__"}, nonce="abc")
        assert 'value="__NONCE__ __ACTION__"' in html

    def test_csp_nonce(self, gateway: CMIPaymentGateway) -> None:
        html = gateway.generate_payment_form(params_for(gateway), nonce='r4nd"om')
        assert html.count(' nonce="r4nd&quot;om"') == 2

    def test_inputs_only(self, gateway: CMIPaymentGateway) -> None:
        inputs = gateway.generate_payment_inputs({"a": "<b>", "flag": True})
        assert inputs == [
            '<input type="hidden" name="a" value="&lt;b&gt;" />',
            '<input type="hidden" name="flag" value="true" />',
        ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("220", "220.00"),
        ("0220.5", "220.50"),
        (".5", "0.50"),
        ("125.3333", "125.33"),
        (10.235, "10.24"),
        ("220.555", "220.56"),
        ("1.001", "1.00"),
        ("99.999", "100.00"),
        ("0.004", "0.00"),
        (0.1 + 0.2, "0.30"),
        ("123456789012345678.995", "123456789012345679.00"),
        ("-1.005", "-1.01"),
        ("-0.001", "0.00"),
    ],
)
def test_format_amount(value: Any, expected: str) -> None:
    assert format_amount(value) == expected


@pytest.mark.parametrize("bad", ["", ".", "1.2.3", "1e5", "abc", "1,5", 1e21, float("inf")])
def test_format_amount_rejects(bad: Any) -> None:
    with pytest.raises(CMIValidationError):
        format_amount(bad)
