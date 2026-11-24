"""Values CMI accepts: currencies, languages, store types, transaction types and modes."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, Literal, NamedTuple

__all__ = [
    "SUPPORTED_ACCOUNT_TYPES",
    "SUPPORTED_CONFIRMATION_MODES",
    "SUPPORTED_CURRENCIES",
    "SUPPORTED_LANGUAGES",
    "SUPPORTED_STORE_TYPES",
    "SUPPORTED_TRAN_TYPES",
    "AccountType",
    "ConfirmationMode",
    "CurrencyInfo",
    "get_currency_info",
    "is_moroccan_dirham",
    "is_supported_currency",
    "is_supported_language",
    "normalize_currency",
    "normalize_currency_code",
    "normalize_language",
]


class CurrencyInfo(NamedTuple):
    code: str
    numeric: str
    name: str
    decimals: int


_CURRENCIES = [
    CurrencyInfo("USD", "840", "United States Dollar", 2),
    CurrencyInfo("EUR", "978", "Euro", 2),
    CurrencyInfo("JPY", "392", "Japanese Yen", 0),
    CurrencyInfo("GBP", "826", "British Pound Sterling", 2),
    CurrencyInfo("CNY", "156", "Chinese Yuan", 2),
    CurrencyInfo("AUD", "036", "Australian Dollar", 2),
    CurrencyInfo("CAD", "124", "Canadian Dollar", 2),
    CurrencyInfo("CHF", "756", "Swiss Franc", 2),
    CurrencyInfo("HKD", "344", "Hong Kong Dollar", 2),
    CurrencyInfo("SGD", "702", "Singapore Dollar", 2),
    CurrencyInfo("SEK", "752", "Swedish Krona", 2),
    CurrencyInfo("KRW", "410", "South Korean Won", 0),
    CurrencyInfo("NOK", "578", "Norwegian Krone", 2),
    CurrencyInfo("NZD", "554", "New Zealand Dollar", 2),
    CurrencyInfo("INR", "356", "Indian Rupee", 2),
    CurrencyInfo("MXN", "484", "Mexican Peso", 2),
    CurrencyInfo("TWD", "901", "New Taiwan Dollar", 2),
    CurrencyInfo("ZAR", "710", "South African Rand", 2),
    CurrencyInfo("BRL", "986", "Brazilian Real", 2),
    CurrencyInfo("DKK", "208", "Danish Krone", 2),
    CurrencyInfo("PLN", "985", "Polish Zloty", 2),
    CurrencyInfo("THB", "764", "Thai Baht", 2),
    CurrencyInfo("IDR", "360", "Indonesian Rupiah", 2),
    CurrencyInfo("HUF", "348", "Hungarian Forint", 2),
    CurrencyInfo("CZK", "203", "Czech Koruna", 2),
    CurrencyInfo("ILS", "376", "Israeli New Shekel", 2),
    CurrencyInfo("CLP", "152", "Chilean Peso", 0),
    CurrencyInfo("PHP", "608", "Philippine Peso", 2),
    CurrencyInfo("AED", "784", "UAE Dirham", 2),
    CurrencyInfo("COP", "170", "Colombian Peso", 2),
    CurrencyInfo("MAD", "504", "Moroccan Dirham", 2),
    CurrencyInfo("SAR", "682", "Saudi Riyal", 2),
    CurrencyInfo("TRY", "949", "Turkish Lira", 2),
    CurrencyInfo("EGP", "818", "Egyptian Pound", 2),
]

#: Currencies by alphabetic code ("MAD" -> CurrencyInfo("MAD", "504", ...)).
SUPPORTED_CURRENCIES: MappingProxyType[str, CurrencyInfo] = MappingProxyType({c.code: c for c in _CURRENCIES})
_BY_NUMERIC = {c.numeric: c for c in _CURRENCIES}


def get_currency_info(value: Any) -> CurrencyInfo | None:
    """Currency details from an alphabetic ("MAD", "mad") or numeric ("504") code."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).upper()
    return SUPPORTED_CURRENCIES.get(text) or _BY_NUMERIC.get(text)


def normalize_currency(currency: Any) -> str | None:
    """Numeric code ("504") of a currency given as "MAD", "504", "mad"..., or None."""
    info = get_currency_info(currency)
    return info.numeric if info else None


def normalize_currency_code(currency: Any) -> str | None:
    """Alphabetic code ("MAD") of a currency given as "MAD", "504", "mad"..., or None."""
    info = get_currency_info(currency)
    return info.code if info else None


def is_moroccan_dirham(currency: Any) -> bool:
    info = get_currency_info(currency)
    return info is not None and info.code == "MAD"


def is_supported_currency(currency: Any) -> bool:
    return normalize_currency(currency) is not None


SUPPORTED_LANGUAGES: tuple[str, ...] = (
    "en", "tr", "ar", "fr", "de", "es", "it", "pt", "ru",
    "zh", "ja", "ko", "nl", "pl", "sv", "no", "da", "fi",
    "cs", "el", "he", "hi", "th", "id", "vi", "uk",
)  # fmt: skip

_LANGUAGE_NAMES = {
    "ENGLISH": "en", "TURKISH": "tr", "ARABIC": "ar", "FRENCH": "fr", "GERMAN": "de",
    "SPANISH": "es", "ITALIAN": "it", "PORTUGUESE": "pt", "RUSSIAN": "ru", "CHINESE": "zh",
    "JAPANESE": "ja", "KOREAN": "ko", "DUTCH": "nl", "POLISH": "pl", "SWEDISH": "sv",
    "NORWEGIAN": "no", "DANISH": "da", "FINNISH": "fi", "CZECH": "cs", "GREEK": "el",
    "HEBREW": "he", "HINDI": "hi", "THAI": "th", "INDONESIAN": "id", "VIETNAMESE": "vi",
    "UKRAINIAN": "uk",
}  # fmt: skip


def normalize_language(lang: Any) -> str | None:
    """Two-letter code from "fr", "FR", "french" or "FRENCH", or None when not supported."""
    if not isinstance(lang, str) or not lang:
        return None
    text = lang.strip()
    if text.lower() in SUPPORTED_LANGUAGES:
        return text.lower()
    return _LANGUAGE_NAMES.get(text.upper())


def is_supported_language(lang: Any) -> bool:
    return normalize_language(lang) is not None


SUPPORTED_STORE_TYPES: tuple[str, ...] = (
    "3d", "3d_pay", "3d_half", "3d_full", "3d_hosting", "3d_pay_hosting", "pay_hosting", "pay", "opt_pay_hosting",
)  # fmt: skip

SUPPORTED_TRAN_TYPES: tuple[str, ...] = ("preauth", "auth", "postauth", "void", "credit")

ConfirmationMode = Literal["auto", "manual"]
SUPPORTED_CONFIRMATION_MODES: tuple[ConfirmationMode, ...] = ("auto", "manual")

AccountType = Literal["inshore", "offshore"]
SUPPORTED_ACCOUNT_TYPES: tuple[AccountType, ...] = ("inshore", "offshore")
