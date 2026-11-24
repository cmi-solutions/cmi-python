"""FastAPI adapter for CMI's callback (the Starlette adapter, under FastAPI's name).

::

    from cmi.adapters.fastapi import register_fastapi_callback

    register_fastapi_callback(app, gateway, path="/cmi/callback",
                              validate_order=validate_order, on_success=mark_paid)
"""

from .starlette import DEFAULT_MAX_BODY_SIZE, create_starlette_endpoint, register_fastapi_callback

create_fastapi_endpoint = create_starlette_endpoint

__all__ = ["DEFAULT_MAX_BODY_SIZE", "create_fastapi_endpoint", "create_starlette_endpoint", "register_fastapi_callback"]
