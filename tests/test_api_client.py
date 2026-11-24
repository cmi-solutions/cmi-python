"""API kit: the order status table, and CMIApiClient against a fake CMI (an injected
http_post, and a real local HTTP server for the transport). The sample answers are the
ones in CMI's "API payment integration" guide V2.0."""

from __future__ import annotations

import asyncio
import logging
import pickle
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar
from urllib.parse import parse_qs

import pytest

from cmi import AsyncCMIApiClient, CMIApiClient, CMIApiError, CMIValidationError, HttpResponse
from cmi.api._order_status import (
    cents_to_amount,
    describe_status,
    history_lines,
    parse_history_line,
    parse_order_status_text,
)

PASSWORD = "S3cret-API-Passw0rd!"
CONFIG: dict[str, Any] = {
    "api_url": "https://testpayment.cmi.co.ma/fim/api",
    "client_id": "600000123",
    "username": "api_user",
    "password": PASSWORD,
}

POSTAUTH_APPROVED = """<CC5Response>
    <OrderId>ORDER12345</OrderId>
    <GroupId>ORDER12345</GroupId>
    <Response>Approved</Response>
    <AuthCode>332816</AuthCode>
    <HostRefNum>720114004948</HostRefNum>
    <ProcReturnCode>00</ProcReturnCode>
    <TransId>17201OSAE17750</TransId>
    <ErrMsg/>
    <Extra>
    <SETTLEID>1</SETTLEID>
    <TRXDATE>20170520 14:18:00</TRXDATE>
    <ERRORCODE/>
    <CARDBRAND>VISA</CARDBRAND>
    <CARDISSUER>CDM</CARDISSUER>
    <NUMCODE>00</NUMCODE>
    </Extra>
</CC5Response>"""

ORDER_STATUS = """<CC5Response>
      <ErrMsg>Record(s) found for ORDER-17201OMPE17203</ErrMsg>
      <ProcReturnCode>00</ProcReturnCode>
      <Response>Approved</Response>
      <OrderId>ORDER12345</OrderId>
      <TransId>17201OSAE17750</TransId>
      <Extra>
      <AUTH_CODE>332816</AUTH_CODE>
      <HOST_REF_NUM>720114004948</HOST_REF_NUM>
      <CAVV_3D/>
      <AUTH_DTTM>2017-05-20 14:18:00.427</AUTH_DTTM>
      <MDSTATUS/>
      <ORD_ID>ORDER-17201OMPE17203</ORD_ID>
      <TRANS_ID>17201OSAE17750</TRANS_ID>
      <CHARGE_TYPE_CD>S</CHARGE_TYPE_CD>
      <SETTLEID/>
      <TRANS_STAT>C</TRANS_STAT>
      <CAPTURE_DTTM>2017-05-20 14:18:00.427</CAPTURE_DTTM>
      <ORIG_TRANS_AMT>10000</ORIG_TRANS_AMT>
      <CAPTURE_AMT>10000</CAPTURE_AMT>
      <XID_3D/>
      <HOSTDATE>0520-141800</HOSTDATE>
      <PROC_RET_CD>00</PROC_RET_CD>
      <ECI_3D/>
      <ORDERSTATUS>
     ORD_ID:ORDER-17201OMPE17203 CHARGE_TYPE_CD:S ORIG_TRANS_AMT:10000
     CAPTURE_AMT:10000 TRANS_STAT:C AUTH_DTTM:2017-05-20 14:18:00.427
     CAPTURE_DTTM:2017-05-20 14:18:00.427 AUTH_CODE:332816
     TRANS_ID:17201OSAE17750
     </ORDERSTATUS>
     <PAN>4000 00** **** 0010</PAN>
     <NUMCODE>0</NUMCODE>
     </Extra>
</CC5Response>"""

ORDER_HISTORY = """<CC5Response>
    <ErrMsg/>
    <ProcReturnCode>00</ProcReturnCode>
    <Response>Approved</Response>
    <OrderId>ORDER-17201OMPE17203</OrderId>
    <Extra>
    <TRX1>
     C V 10000 10000 2017-05-20 14:20:15.118 2017-05-20 14:20:15.118 2017-05-20
     14:22:21.238 720114004948 217255 00 17201OUPB17934
    </TRX1>
    <TRXCOUNT>2</TRXCOUNT>
    <NUMCODE>0</NUMCODE>
    <TRX2>
     S C 10000 10000 2017-05-20 14:18:00.427 2017-05-20 14:18:00.427
     720114004948 332816 00 17201OSAE17750
     </TRX2>
     </Extra>
</CC5Response>"""

DECLINED = """<?xml version="1.0" encoding="UTF-8"?>
<CC5Response><OrderId>ORDER12345</OrderId><Response>Error</Response>
<ProcReturnCode>99</ProcReturnCode><ErrMsg>Montant du remboursement depasse le montant capture</ErrMsg>
<Extra><ERRORCODE>CORE-2509</ERRORCODE><NUMCODE>992509</NUMCODE></Extra></CC5Response>"""

NOT_FOUND = """<CC5Response><ErrMsg>No record found for ORDER-X</ErrMsg><ProcReturnCode>99</ProcReturnCode>
<Response>Error</Response><Extra><NUMCODE>99</NUMCODE></Extra></CC5Response>"""


class Sent:
    def __init__(self, url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> None:
        self.url, self.headers, self.timeout = url, dict(headers), timeout
        self.xml = parse_qs(body.decode("ascii"))["DATA"][0]


def fake(answer: str | Callable[[], HttpResponse], sent: list[Sent] | None = None) -> Callable[..., HttpResponse]:
    def http_post(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        if sent is not None:
            sent.append(Sent(url, body, headers, timeout))
        if callable(answer):
            return answer()
        return HttpResponse(200, {"content-type": "text/xml; charset=UTF-8"}, answer.encode())

    return http_post


def client(answer: str | Callable[[], HttpResponse], sent: list[Sent] | None = None, **extra: Any) -> CMIApiClient:
    return CMIApiClient(**{**CONFIG, "http_post": fake(answer, sent), **extra})


def tag(xml: str, name: str) -> str | None:
    match = re.search(f"<{name}>([^<]*)</{name}>", xml)
    return match.group(1) if match else None


# ================================================================ statuses


@pytest.mark.parametrize(
    ("code", "charge", "status", "ship", "transient"),
    [
        ("D", "S", "declined", False, False),
        ("A", "S", "preauthorized", False, False),
        ("C", "S", "captured", True, False),
        ("S", "S", "settled", True, False),
        ("C", "C", "refunded", False, False),
        ("S", "C", "refunded", False, False),
        ("V", "S", "voided", False, False),
        ("PN", "S", "pending", False, True),
        ("R", "S", "reversal_required", False, True),
        ("NW", "C", "processing", False, True),
        ("ERR", "S", "error", False, False),
        ("CNCL", "S", "cancelled", False, False),
        ("ZZ", "S", "unknown", False, False),
        (" c ", "s", "captured", True, False),
    ],
)
def test_status_table(code: str, charge: str, status: str, ship: bool, transient: bool) -> None:
    assert tuple(describe_status(code, charge)) == (status, ship, transient)


def test_cents() -> None:
    assert cents_to_amount("9196") == Decimal("91.96")
    assert cents_to_amount(" 10000 ") == Decimal("100")
    assert cents_to_amount("") is None
    assert cents_to_amount("12.5") is None
    assert cents_to_amount(None) is None


def test_order_status_text() -> None:
    pairs = parse_order_status_text(
        "ORD_ID:ORDER-1\tCHARGE_TYPE_CD:S AUTH_DTTM:2017-05-20 14:18:00.427 AUTH_CODE:332816 SETTLEID:"
    )
    assert pairs == {
        "ORD_ID": "ORDER-1",
        "CHARGE_TYPE_CD": "S",
        "AUTH_DTTM": "2017-05-20 14:18:00.427",
        "AUTH_CODE": "332816",
        "SETTLEID": "",
    }


def test_order_status_text_is_linear() -> None:
    started = time.perf_counter()
    parse_order_status_text("ORD_ID:x" + " " * (512 * 1024) + "y TRANS_STAT:C " + "A" * (512 * 1024))
    assert time.perf_counter() - started < 2


def test_tab_separated_history_line() -> None:
    line = "\t".join(
        [
            "S",
            "C",
            "10000",
            "5000",
            "2017-05-20 14:18:00.4",
            "2017-05-20 14:19:00.4",
            "",
            "7201",
            "332816",
            "00",
            "T1",
            "1",
        ]
    )
    entry = parse_history_line(line)
    assert entry.status == "captured"
    assert (entry.original_amount, entry.captured_amount) == (Decimal(100), Decimal(50))
    assert entry.captured_at == "2017-05-20 14:19:00.4"
    assert entry.voided_at is None
    assert (entry.host_ref_num, entry.trans_id, entry.settle_id) == ("7201", "T1", "1")


def test_history_lines_whose_tabs_became_spaces() -> None:
    three = parse_history_line(
        "C V 10000 10000 2017-05-20 14:20:15.118 2017-05-20 14:20:15.118 2017-05-20\n"
        " 14:22:21.238 720114004948 217255 00 17201OUPB17934"
    )
    assert three.status == "voided"
    assert three.voided_at == "2017-05-20 14:22:21.238"
    assert (three.host_ref_num, three.trans_id) == ("720114004948", "17201OUPB17934")

    two = parse_history_line(
        "S C 200000 200000 2017-07-19 14:37:46.75 2017-07-19 14:37:46.75 720014004885 939164 00 17200OluB17066"
    )
    assert two.status == "captured"
    assert two.original_amount == Decimal(2000)
    assert two.voided_at is None
    assert (two.auth_code, two.host_return_code) == ("939164", "00")


def test_history_lines_are_ordered_by_number() -> None:
    assert history_lines({"TRX10": "j", "TRX2": "b", "TRXCOUNT": "3", "TRX1": "a", "TRX3": " "}) == ["a", "b", "j"]


# ================================================================ operations


class TestOperations:
    def test_posts_data_with_the_credentials(self) -> None:
        sent: list[Sent] = []
        client(POSTAUTH_APPROVED, sent).post_auth("ORDER12345")
        [request] = sent
        assert request.url == CONFIG["api_url"]
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded; charset=UTF-8"
        assert request.timeout == 30.0
        assert request.xml.startswith('<?xml version="1.0" encoding="UTF-8"?><CC5Request><Name>api_user</Name>')
        assert tag(request.xml, "Password") == PASSWORD
        assert tag(request.xml, "ClientId") == "600000123"
        assert tag(request.xml, "Type") == "PostAuth"
        assert tag(request.xml, "OrderId") == "ORDER12345"
        assert tag(request.xml, "Total") is None  # a full capture sends no Total

    def test_approved_capture(self) -> None:
        result = client(POSTAUTH_APPROVED).post_auth("ORDER12345")
        assert result.approved is True
        assert (result.response, result.proc_return_code) == ("Approved", "00")
        assert (result.message, result.error_code, result.order_id) == (None, None, "ORDER12345")
        assert (result.trans_id, result.group_id, result.auth_code) == ("17201OSAE17750", "ORDER12345", "332816")
        assert (result.host_ref_num, result.settle_id) == ("720114004948", "1")
        assert result.transaction_date == "20170520 14:18:00"
        assert (result.card_brand, result.card_issuer) == ("VISA", "CDM")
        assert result.extra["NUMCODE"] == "00"

    def test_partial_capture_is_rounded_to_the_cent(self) -> None:
        sent: list[Sent] = []
        client(POSTAUTH_APPROVED, sent).post_auth("O-1", amount="1.155")
        assert tag(sent[0].xml, "Total") == "1.16"

    def test_refunds(self) -> None:
        sent: list[Sent] = []
        api = client(POSTAUTH_APPROVED, sent)
        api.refund("O-1", amount=Decimal("0.15"))
        api.refund("O-1", amount=10, currency="mad")
        api.refund("O-1")
        assert (tag(sent[0].xml, "Type"), tag(sent[0].xml, "Total"), tag(sent[0].xml, "Currency")) == (
            "Credit",
            "0.15",
            "504",
        )
        assert tag(sent[1].xml, "Currency") == "504"
        assert (tag(sent[2].xml, "Total"), tag(sent[2].xml, "Currency")) == (None, None)
        with pytest.raises(CMIValidationError, match="Unsupported currency"):
            api.refund("O-1", amount=1, currency="XYZ")

    def test_currency_without_amount_is_refused(self) -> None:
        sent: list[Sent] = []
        with pytest.raises(CMIValidationError, match="currency is only used with amount"):
            client(POSTAUTH_APPROVED, sent).refund("O-1", currency="MAD")
        assert sent == []

    def test_void(self) -> None:
        sent: list[Sent] = []
        assert client(POSTAUTH_APPROVED, sent).void("O-1").approved is True
        assert tag(sent[0].xml, "Type") == "Void"

    def test_refusal_is_a_result(self) -> None:
        result = client(DECLINED).refund("ORDER12345", amount=999)
        assert result.approved is False
        assert (result.response, result.proc_return_code, result.error_code) == ("Error", "99", "CORE-2509")
        assert "depasse" in (result.message or "")

    def test_approved_needs_return_code_00(self) -> None:
        xml = "<CC5Response><Response>Approved</Response><ProcReturnCode>05</ProcReturnCode></CC5Response>"
        assert client(xml).void("O").approved is False

    def test_validates_before_calling_cmi(self) -> None:
        sent: list[Sent] = []
        api = client(POSTAUTH_APPROVED, sent)
        cases: list[tuple[Callable[[], Any], str]] = [
            (lambda: api.void(""), "order_id is required"),
            (lambda: api.void("x" * 65), "at most 64"),
            (lambda: api.void("a\nb"), "control characters"),
            (lambda: api.order_status(None), "order_id is required"),  # type: ignore[arg-type]
            (lambda: api.post_auth("O", amount=0), "greater than 0"),
            (lambda: api.refund("O", amount="-5"), "greater than 0"),
            (lambda: api.refund("O", amount="0.004"), "greater than 0"),
            (lambda: api.post_auth("O", amount="1,5"), "Invalid amount"),
        ]
        for call, message in cases:
            with pytest.raises(CMIValidationError, match=message):
                call()
        assert sent == []

    def test_order_status(self) -> None:
        sent: list[Sent] = []
        result = client(ORDER_STATUS, sent).order_status("ORDER12345")
        assert tag(sent[0].xml, "ORDERSTATUS") == "QUERY"
        assert tag(sent[0].xml, "Type") is None
        assert result.found is True
        assert result.message == "Record(s) found for ORDER-17201OMPE17203"
        assert result.masked_pan == "4000 00** **** 0010"
        t = result.transaction
        assert t is not None
        assert (t.status, t.status_code, t.charge_type) == ("captured", "C", "S")
        assert (t.shipment_possible, t.transient) == (True, False)
        assert (t.original_amount, t.captured_amount) == (Decimal(100), Decimal(100))
        assert (t.authorized_at, t.auth_code, t.host_return_code) == ("2017-05-20 14:18:00.427", "332816", "00")
        assert (t.trans_id, t.settle_id) == ("17201OSAE17750", None)

    def test_order_status_text_fills_the_gaps(self) -> None:
        xml = (
            "<CC5Response><ProcReturnCode>00</ProcReturnCode><Response>Approved</Response><Extra>"
            "<ORDERSTATUS>ORD_ID:O-1\tCHARGE_TYPE_CD:S\tORIG_TRANS_AMT:9196\tCAPTURE_AMT:0\tTRANS_STAT:A\t"
            "AUTH_DTTM:2016-02-25 16:56:06.995</ORDERSTATUS></Extra></CC5Response>"
        )
        t = client(xml).order_status("O-1").transaction
        assert t is not None
        assert (t.status, t.original_amount, t.captured_amount) == ("preauthorized", Decimal("91.96"), Decimal(0))
        assert t.authorized_at == "2016-02-25 16:56:06.995"

    def test_unknown_order(self) -> None:
        status = client(NOT_FOUND).order_status("ORDER-X")
        assert (status.found, status.transaction) == (False, None)
        history = client(NOT_FOUND).order_history("ORDER-X")
        assert (history.found, history.transactions) == (False, ())

    def test_order_history(self) -> None:
        sent: list[Sent] = []
        result = client(ORDER_HISTORY, sent).order_history("ORDER-17201OMPE17203")
        assert tag(sent[0].xml, "ORDERHISTORY") == "QUERY"
        assert result.found is True
        voided_refund, capture = result.transactions
        assert (voided_refund.charge_type, voided_refund.status) == ("C", "voided")
        assert voided_refund.voided_at == "2017-05-20 14:22:21.238"
        assert (capture.status, capture.captured_amount, capture.auth_code) == ("captured", Decimal(100), "332816")
        assert capture.raw.strip().startswith("S C 10000")

    def test_async_client(self) -> None:
        sent: list[Sent] = []
        api = AsyncCMIApiClient(**{**CONFIG, "http_post": fake(POSTAUTH_APPROVED, sent)})

        async def run() -> list[Any]:
            return list(
                await asyncio.gather(
                    api.post_auth("O-1", 5),
                    api.refund("O-1", 1, "MAD"),
                    api.void("O-1"),
                    api.order_status("O-1"),
                    api.order_history("O-1"),
                )
            )

        results = asyncio.run(run())
        assert results[0].approved and results[1].approved and results[2].approved
        assert len(sent) == 5
        assert PASSWORD not in repr(api)


# ================================================================ failures and secrecy


def expect_api_error(call: Callable[[], Any], code: str) -> CMIApiError:
    with pytest.raises(CMIApiError) as info:
        call()
    error = info.value
    assert error.code == code
    assert PASSWORD not in str(error) and PASSWORD not in repr(error)
    # The HTTP client's frames (which hold the request body) are never chained to the error.
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__
    return error


class TestFailures:
    def test_http_status(self) -> None:
        error = expect_api_error(lambda: client(lambda: HttpResponse(503)).order_status("O"), "HTTP_STATUS")
        assert (error.status, error.operation) == (503, "order_status")

    def test_invalid_response(self) -> None:
        expect_api_error(lambda: client("<html>login</html>").void("O"), "INVALID_RESPONSE")
        expect_api_error(lambda: client("not xml at all <").void("O"), "INVALID_RESPONSE")
        big = HttpResponse(200, {}, b"<CC5Response>" + b"x" * (1024 * 1024) + b"</CC5Response>")
        error = expect_api_error(lambda: client(lambda: big).void("O"), "INVALID_RESPONSE")
        assert "too large" in str(error)

    def test_network_and_timeout(self) -> None:
        def network() -> HttpResponse:
            raise ConnectionResetError("reset by peer")

        def timeout() -> HttpResponse:
            raise TimeoutError("timed out")

        expect_api_error(lambda: client(network).post_auth("O"), "NETWORK")
        expect_api_error(lambda: client(timeout).refund("O"), "TIMEOUT")

    def test_never_retries(self) -> None:
        calls = []

        def network() -> HttpResponse:
            calls.append(1)
            raise OSError("down")

        expect_api_error(lambda: client(network).refund("O", amount=1), "NETWORK")
        assert len(calls) == 1

    def test_password_stays_out_of_logs_and_repr(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.DEBUG, logger="cmi"):
            api = client(DECLINED)
            api.refund("O", amount=1)
            with pytest.raises(CMIApiError):
                client(lambda: HttpResponse(500)).void("O")
        assert len(caplog.records) >= 2
        for text in [*(r.getMessage() for r in caplog.records), repr(api), str(api)]:
            assert PASSWORD not in text
        assert "password='********'" in repr(api)
        with pytest.raises(TypeError):
            pickle.dumps(api)


class TestConfiguration:
    def test_https_and_local_http_only(self) -> None:
        CMIApiClient(**CONFIG)
        CMIApiClient(**{**CONFIG, "api_url": "http://127.0.0.1:8080/fim/api"})
        for bad in ["http://testpayment.cmi.co.ma/fim/api", "ftp://x"]:
            with pytest.raises(CMIValidationError, match="https"):
                CMIApiClient(**{**CONFIG, "api_url": bad})

    def test_credentials(self) -> None:
        cases = [
            ({"password": ""}, "password is required"),
            ({"username": " "}, "username is required"),
            ({"client_id": "1234567890123456"}, "client_id must be at most 15"),
            ({"password": "p" * 256}, "at most 255"),
        ]
        for override, message in cases:
            with pytest.raises(CMIValidationError, match=message):
                CMIApiClient(**{**CONFIG, **override})

    @pytest.mark.parametrize(
        ("field", "value"),
        [("username", "api\nuser"), ("password", "pass\x07word"), ("password", "pass\t"), ("client_id", "6000\t1")],
    )
    def test_control_characters(self, field: str, value: str) -> None:
        with pytest.raises(CMIValidationError) as info:
            CMIApiClient(**{**CONFIG, field: value})
        assert str(info.value).startswith(f"{field} must not contain control characters")
        assert value not in str(info.value)

    def test_password_spaces_are_kept(self) -> None:
        sent: list[Sent] = []
        client(POSTAUTH_APPROVED, sent, password=" spaces around are kept ").void("O")
        assert tag(sent[0].xml, "Password") == " spaces around are kept "

    @pytest.mark.parametrize("timeout", [0, -1, 301, float("nan"), True, "30"])
    def test_timeout(self, timeout: Any) -> None:
        with pytest.raises(CMIValidationError, match="timeout"):
            CMIApiClient(**CONFIG, timeout=timeout)


# ================================================================ real HTTP transport


class FakeCMI(BaseHTTPRequestHandler):
    received: ClassVar[list[str]] = []

    def log_message(self, *args: Any) -> None:
        pass

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        FakeCMI.received.append(self.rfile.read(length).decode())
        if self.path == "/ok":
            self._send(200, POSTAUTH_APPROVED.encode(), "text/xml")
        elif self.path == "/latin1":
            body = (
                '<?xml version="1.0" encoding="ISO-8859-1"?><CC5Response><ErrMsg>Montant érroné</ErrMsg></CC5Response>'
            )
            self._send(200, body.encode("latin-1"), "text/xml")
        elif self.path == "/huge":
            self._send(200, b"<CC5Response>" + b"x" * (1024 * 1024 + 10) + b"</CC5Response>", "text/xml")
        elif self.path == "/huge-chunked":
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.end_headers()
            self.wfile.write(b"<CC5Response>" + b"x" * (1024 * 1024 + 10))
            self.close_connection = True
        elif self.path == "/redirect":
            self.send_response(307)
            self.send_header("Location", "/ok")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/drop":
            self.close_connection = True  # closes the connection without answering
        elif self.path == "/slow":
            time.sleep(0.5)
            self._send(200, POSTAUTH_APPROVED.encode(), "text/xml")
        elif self.path == "/stall":
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b"<CC5Response><Response>Appr")
            self.wfile.flush()
            time.sleep(1)
        else:
            self._send(404, b"", "text/plain")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request: Any, client_address: Any) -> None:
        pass  # the client giving up on /slow and /stall is expected


@pytest.fixture(scope="module")
def server_url() -> Iterator[str]:
    server = QuietServer(("127.0.0.1", 0), FakeCMI)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def at(base: str, path: str, **extra: Any) -> CMIApiClient:
    return CMIApiClient(**{**CONFIG, "api_url": base + path, **extra})


class TestHttpTransport:
    def test_sends_a_form_encoded_data_field(self, server_url: str) -> None:
        assert at(server_url, "/ok").post_auth("ORDER 1&2").approved is True
        data = parse_qs(FakeCMI.received[-1])["DATA"][0]
        assert tag(data, "OrderId") == "ORDER 1&amp;2"

    def test_decodes_latin1(self, server_url: str) -> None:
        assert at(server_url, "/latin1").order_status("O").message == "Montant érroné"

    @pytest.mark.parametrize("path", ["/huge", "/huge-chunked"])
    def test_refuses_answers_over_1_mb(self, server_url: str, path: str) -> None:
        error = expect_api_error(lambda: at(server_url, path).order_status("O"), "INVALID_RESPONSE")
        assert "too large" in str(error)

    def test_does_not_follow_redirects(self, server_url: str) -> None:
        before = len(FakeCMI.received)
        expect_api_error(lambda: at(server_url, "/redirect").void("O"), "NETWORK")
        assert len(FakeCMI.received) == before + 1  # only the first request was sent

    def test_http_status(self, server_url: str) -> None:
        assert expect_api_error(lambda: at(server_url, "/missing").void("O"), "HTTP_STATUS").status == 404

    def test_times_out(self, server_url: str) -> None:
        error = expect_api_error(lambda: at(server_url, "/slow", timeout=0.05).order_status("O"), "TIMEOUT")
        assert "0.05 s" in str(error)

    def test_timeout_while_reading(self, server_url: str) -> None:
        error = expect_api_error(lambda: at(server_url, "/stall", timeout=0.2).post_auth("O"), "TIMEOUT")
        assert error.operation == "post_auth"

    def test_connection_dropped(self, server_url: str) -> None:
        expect_api_error(lambda: at(server_url, "/drop").void("O"), "NETWORK")
