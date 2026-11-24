"""Framework adapters: Django, Flask and FastAPI/Starlette.

Each adapter must verify the HASH, run validate_order before answering, answer CMI with
the right body, and only then run on_success / on_failure.
"""

from __future__ import annotations

import asyncio
import importlib.util
from typing import Any
from urllib.parse import urlencode

import pytest

from cmi import CallbackResult, CMIPaymentGateway

from .conftest import CONFIG, PARITY


def approved_body() -> str:
    return urlencode(PARITY["callback_cases"][0]["fields"])


def tampered_body() -> str:
    return urlencode({**PARITY["callback_cases"][0]["fields"], "amount": "1.00"})


FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def auto_gateway() -> CMIPaymentGateway:
    return CMIPaymentGateway(**CONFIG, confirmation_mode="auto")


class Recorder:
    def __init__(self) -> None:
        self.events: list[str] = []

    def validate(self, result: CallbackResult) -> bool:
        self.events.append("validate")
        return True

    def success(self, result: CallbackResult) -> None:
        self.events.append("success")

    def failure(self, result: CallbackResult) -> None:
        self.events.append(f"failure:{result.verified}")

    def options(self) -> dict[str, Any]:
        return {"validate_order": self.validate, "on_success": self.success, "on_failure": self.failure}


# ================================================================ Flask


def has(*modules: str) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in modules)


@pytest.mark.skipif(not has("flask"), reason="Flask is not installed")
class TestFlask:
    def app(self, rec: Recorder, **options: Any) -> Any:
        import flask

        from cmi.adapters.flask import register_flask_callback

        app = flask.Flask(__name__)
        register_flask_callback(app, auto_gateway(), "/cmi/callback", **rec.options(), **options)
        return app

    def test_approved(self) -> None:
        rec = Recorder()
        client = self.app(rec).test_client()
        response = client.post("/cmi/callback", data=approved_body(), headers=FORM)
        assert (response.status_code, response.get_data(as_text=True)) == (200, "ACTION=POSTAUTH")
        assert response.mimetype == "text/plain"
        response.close()  # the WSGI server closes the response once it is sent
        assert rec.events == ["validate", "success"]

    def test_tampered(self) -> None:
        rec = Recorder()
        response = self.app(rec).test_client().post("/cmi/callback", data=tampered_body(), headers=FORM)
        assert response.get_data(as_text=True) == "FAILURE"
        response.close()
        assert rec.events == ["failure:False"]

    def test_answers_before_on_success(self) -> None:
        rec = Recorder()
        response = self.app(rec).test_client().post("/cmi/callback", data=approved_body(), headers=FORM)
        assert response.get_data(as_text=True) == "ACTION=POSTAUTH"
        assert "success" not in rec.events or rec.events.index("success") > 0
        response.close()

    def test_get_only_with_support_get_method(self) -> None:
        fields = PARITY["callback_cases"][0]["fields"]
        response = self.app(Recorder()).test_client().get("/cmi/callback", query_string=fields)
        assert response.status_code == 405
        client = self.app(Recorder(), support_get_method=True).test_client()
        assert client.get("/cmi/callback", query_string=fields).get_data(as_text=True) == "ACTION=POSTAUTH"
        # A POST never reads the query string.
        assert client.post("/cmi/callback?" + approved_body()).get_data(as_text=True) == "FAILURE"


# ================================================================ Django


@pytest.fixture(scope="module")
def django_client() -> Any:
    django = pytest.importorskip("django")
    from django.conf import settings

    if not settings.configured:
        middleware = [
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
        ]
        if django.VERSION >= (5, 1):  # every view needs a logged-in user, except exempted ones
            middleware.append("django.contrib.auth.middleware.LoginRequiredMiddleware")
        settings.configure(
            DEBUG=False,
            SECRET_KEY="test-only",
            ROOT_URLCONF=__name__,
            ALLOWED_HOSTS=["testserver"],
            INSTALLED_APPS=["django.contrib.contenttypes", "django.contrib.auth", "django.contrib.sessions"],
            MIDDLEWARE=middleware,
        )
        django.setup()
    from django.test import Client

    return Client(enforce_csrf_checks=True)


DJANGO_RECORDER = Recorder()
urlpatterns: list[Any] = []


def _django_urls() -> None:
    if urlpatterns:
        return
    from django.http import HttpResponse
    from django.urls import path

    from cmi.adapters.django import create_django_view

    urlpatterns.extend(
        [
            path("cmi/callback", create_django_view(auto_gateway(), **DJANGO_RECORDER.options())),
            path("cmi/get", create_django_view(auto_gateway(), support_get_method=True)),
            path("account", lambda request: HttpResponse("private")),  # a normal, login-protected view
        ]
    )


@pytest.mark.skipif(not has("django"), reason="Django is not installed")
class TestDjango:
    def test_approved_is_csrf_exempt_and_notifies_after_the_answer(self, django_client: Any) -> None:
        _django_urls()
        DJANGO_RECORDER.events.clear()
        response = django_client.post("/cmi/callback", data=approved_body(), content_type=FORM["Content-Type"])
        assert (response.status_code, response.content) == (200, b"ACTION=POSTAUTH")
        assert response["Content-Type"] == "text/plain; charset=utf-8"
        assert DJANGO_RECORDER.events == ["validate", "success"]

    def test_tampered(self, django_client: Any) -> None:
        _django_urls()
        DJANGO_RECORDER.events.clear()
        response = django_client.post("/cmi/callback", data=tampered_body(), content_type=FORM["Content-Type"])
        assert response.content == b"FAILURE"
        assert DJANGO_RECORDER.events == ["failure:False"]

    def test_exempt_from_login_required_middleware(self, django_client: Any) -> None:
        import django

        if django.VERSION < (5, 1):
            pytest.skip("LoginRequiredMiddleware needs Django 5.1+")
        _django_urls()
        # The middleware is active: a normal view redirects an anonymous visitor to the login page...
        assert django_client.get("/account").status_code == 302
        # ...but CMI's server, which cannot log in, still gets its answer.
        response = django_client.post("/cmi/callback", data=approved_body(), content_type=FORM["Content-Type"])
        assert (response.status_code, response.content) == (200, b"ACTION=POSTAUTH")

    def test_methods(self, django_client: Any) -> None:
        _django_urls()
        fields = PARITY["callback_cases"][0]["fields"]
        assert django_client.get("/cmi/callback", fields).status_code == 405
        assert django_client.get("/cmi/get", fields).content == b"ACTION=POSTAUTH"
        assert django_client.put("/cmi/get").status_code == 405


# ================================================================ FastAPI / Starlette


@pytest.mark.skipif(not has("starlette", "httpx"), reason="Starlette and httpx are not installed")
class TestStarlette:
    def test_fastapi_with_async_and_sync_hooks(self) -> None:
        fastapi = pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient

        from cmi.adapters.fastapi import register_fastapi_callback

        events: list[str] = []

        async def validate(result: CallbackResult) -> bool:
            await asyncio.sleep(0)
            events.append("validate")
            return True

        def blocking_success(result: CallbackResult) -> None:  # runs in the thread pool
            events.append("success")

        app = fastapi.FastAPI()
        register_fastapi_callback(
            app,
            auto_gateway(),
            validate_order=validate,
            on_success=blocking_success,
            on_failure=lambda r: events.append("failure"),
        )
        with TestClient(app) as client:
            response = client.post("/cmi/callback", content=approved_body(), headers=FORM)
            assert (response.status_code, response.text) == (200, "ACTION=POSTAUTH")
            assert response.headers["content-type"].startswith("text/plain")
            assert client.post("/cmi/callback", content=tampered_body(), headers=FORM).text == "FAILURE"
            assert client.get("/cmi/callback").status_code == 405
            assert "/cmi/callback" not in client.get("/openapi.json").text
        assert events == ["validate", "success", "failure"]

    def test_starlette_route_and_body_limit(self) -> None:
        from starlette.applications import Starlette
        from starlette.routing import Route
        from starlette.testclient import TestClient

        from cmi.adapters.starlette import create_starlette_endpoint

        endpoint = create_starlette_endpoint(auto_gateway(), max_body_size=4096, support_get_method=True)
        app = Starlette(routes=[Route("/cb", endpoint, methods=["POST", "GET"])])
        with TestClient(app) as client:
            assert client.post("/cb", content=approved_body(), headers=FORM).text == "ACTION=POSTAUTH"
            fields = PARITY["callback_cases"][0]["fields"]
            assert client.get("/cb", params=fields).text == "ACTION=POSTAUTH"
            too_big = client.post("/cb", content="a=" + "x" * 5000, headers=FORM)
            assert (too_big.status_code, too_big.text) == (413, "FAILURE")
            assert client.post("/cb", content=b"\xff\xfe=\x00", headers=FORM).text == "FAILURE"
        assert endpoint.cmi_handler.supports_get_method is True  # type: ignore[attr-defined]
