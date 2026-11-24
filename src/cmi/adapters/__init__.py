"""Framework adapters for CMI's callback. Import only the one you use:

- :mod:`cmi.adapters.django`: ``create_django_view(gateway, ...)``
- :mod:`cmi.adapters.flask`: ``create_flask_view(gateway, ...)``, ``register_flask_callback(app, gateway, ...)``
- :mod:`cmi.adapters.fastapi` / :mod:`cmi.adapters.starlette`:
  ``create_starlette_endpoint(gateway, ...)``, ``register_fastapi_callback(app, gateway, ...)``

Every adapter takes the :class:`~cmi.CallbackHandler` options (``validate_order``,
``on_success``, ``on_failure``, ``success_response``, ``failure_response``,
``declined_response``, ``support_get_method``), answers CMI first, then runs
``on_success`` / ``on_failure`` once the answer has been sent.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

__all__: list[str] = []


def lists_to_fields(items: Iterable[tuple[str, Any]]) -> dict[str, list[Any]]:
    """(key, value) pairs -> {key: [values]}; the verifier keeps the last value of a repeated field."""
    fields: dict[str, list[Any]] = {}
    for key, value in items:
        fields.setdefault(key, []).append(value)
    return fields
