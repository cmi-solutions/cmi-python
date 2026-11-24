"""Amount formatting shared by every kit (payment page fields and API requests)."""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Union

from ._compat import js_number_to_string, js_trim
from .errors import CMIValidationError

AmountInput = Union[int, float, Decimal, str]

_AMOUNT = re.compile(r"(-?)([0-9]*)(?:\.([0-9]+))?")


def format_amount(amount: AmountInput) -> str:
    """Format an amount for CMI, with exactly 2 decimals.

    Any number of decimals is accepted. Amounts with more than 2 decimals are rounded
    half-up to the cent, the way CMI's gateway does it ("125.6578" -> "125.66",
    "1.005" -> "1.01"). The rounding works on the decimal digits, never on a binary
    float, so the charged amount is known exactly. Prefer ``Decimal`` or ``str`` amounts.
    """
    if isinstance(amount, bool):
        raise CMIValidationError(f'Invalid amount format: "{amount}". Amount must be a number.')
    if isinstance(amount, float):
        if not math.isfinite(amount):
            raise CMIValidationError("Amount must be a valid finite number")
        # Shortest decimal that round-trips: 1.005 -> "1.005", 19.99 * 3 -> "59.97000000000001".
        text = js_number_to_string(amount)
    elif isinstance(amount, int):
        text = str(amount)
    elif isinstance(amount, Decimal):
        if not amount.is_finite():
            raise CMIValidationError("Amount must be a valid finite number")
        text = format(amount, "f")
    elif isinstance(amount, str):
        text = js_trim(amount)
    else:
        text = ""

    match = _AMOUNT.fullmatch(text)
    if not match or (match.group(2) == "" and match.group(3) is None):
        raise CMIValidationError(
            f'Invalid amount format: "{amount}". Amount must contain only numeric characters (e.g., "220" or "220.50")'
        )

    sign, integer_digits, fraction_digits = match.group(1), match.group(2), match.group(3) or ""
    # Whole cents as an int, so very long inputs stay exact.
    cents = int((integer_digits or "0") + fraction_digits[:2].ljust(2, "0"))
    if len(fraction_digits) > 2 and fraction_digits[2] >= "5":
        cents += 1  # half-up (away from zero)

    whole, fraction = divmod(cents, 100)
    negative = sign == "-" and cents != 0
    return f"{'-' if negative else ''}{whole}.{fraction:02d}"
