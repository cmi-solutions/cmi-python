"""The SDK's logger.

The SDK logs through the standard :mod:`logging` module, under the ``"cmi"`` logger.
It never logs a secret, the hash input or customer data. Like every library, it adds
a :class:`logging.NullHandler` and leaves the configuration to the application::

    import logging
    logging.getLogger("cmi").setLevel(logging.DEBUG)
"""

from __future__ import annotations

import logging

logger = logging.getLogger("cmi")
logger.addHandler(logging.NullHandler())
