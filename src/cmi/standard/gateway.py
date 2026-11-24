"""CMIPaymentGateway: the Standard kit's entry point (CMI's hosted payment page)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NoReturn

from .._log import logger
from .._security import SecretString, assert_server_runtime
from ..constants import AccountType, ConfirmationMode
from ._builder import PaymentBuilder
from ._form import generate_form, generate_inputs
from ._validators import normalize_config, validate_account_type, validate_config, validate_confirmation_mode
from .callback import CallbackHandler, CallbackResult, CallbackVerifier

__all__ = ["MIN_STORE_KEY_LENGTH", "CMIPaymentGateway"]

#: Below this length a warning is logged: CMI's ver3 hash is unsalted, so a short store key
#: can be guessed offline from any one payment form.
MIN_STORE_KEY_LENGTH = 16
_warned_weak_key = False


def _warn_if_weak_store_key(store_key: SecretString) -> None:
    global _warned_weak_key
    if _warned_weak_key or len(store_key) >= MIN_STORE_KEY_LENGTH:
        return
    _warned_weak_key = True
    logger.warning(
        "CMI store key is shorter than %d characters. The hash in every payment form can be used to "
        "guess a short key offline: set a long random store key in the CMI back office.",
        MIN_STORE_KEY_LENGTH,
    )


class CMIPaymentGateway:
    """CMI payment gateway, Standard kit: the customer pays on CMI's hosted payment page.

    1. Build the signed parameters: :meth:`create_payment_params`.
    2. Answer the browser with the auto-submitting form: :meth:`generate_payment_form`.
    3. The customer pays on CMI's page (3-D Secure included).
    4. CMI posts the result to your ``callback_url``, server to server: verify it with
       :meth:`verify_callback` or a :class:`CallbackHandler` / framework adapter, and answer CMI.
    5. CMI sends the customer back to your ``okUrl`` or ``failUrl``.

    The store key is a secret: whoever has it can forge a "paid" callback. It is kept in a
    :class:`SecretString`, never logged, and masked in ``repr()``; the gateway cannot be pickled.

    Example::

        gateway = CMIPaymentGateway(
            store_key=os.environ["CMI_STORE_KEY"],
            client_id=os.environ["CMI_CLIENT_ID"],
            gateway_url="https://testpayment.cmi.co.ma/fim/est3Dgate",
            storetype="3d_pay_hosting",
            trantype="PreAuth",
            callback_url="https://api.example.ma/cmi/callback",
            confirmation_mode="auto",
        )
    """

    __slots__ = (
        "__store_key",
        "_account_type",
        "_builder",
        "_callback_url",
        "_client_id",
        "_confirmation_mode",
        "_gateway_url",
        "_storetype",
        "_trantype",
        "_verifier",
    )

    def __init__(
        self,
        *,
        store_key: str,
        client_id: str | int,
        gateway_url: str,
        storetype: str,
        trantype: str,
        callback_url: str | None = None,
        confirmation_mode: ConfirmationMode | str | None = None,
        account_type: AccountType | str | None = None,
    ) -> None:
        """
        :param store_key: Secret key from CMI. Read it from a server-side environment variable.
        :param client_id: Merchant ID from CMI (digits only).
        :param gateway_url: CMI gateway URL, ``https://`` only (plain http only for localhost).
        :param storetype: ``3d_pay_hosting``, ``3d``, ``pay_hosting``... (case-insensitive).
        :param trantype: ``PreAuth``, ``Auth``... (case-insensitive).
        :param callback_url: Where CMI posts the result, ``https://`` only. Without it, confirm
            payments in CMI's back office.
        :param confirmation_mode: ``"auto"``: approved payments are captured (CMI is answered
            ``ACTION=POSTAUTH``). ``"manual"`` (default): they stay pre-authorized (``APPROVED``);
            capture them later with the API kit or the back office.
        :param account_type: ``"inshore"`` (default, MAD) or ``"offshore"`` (foreign currency).
        """
        assert_server_runtime()
        key, client, url, store_type, tran_type, callback = validate_config(
            store_key=store_key,
            client_id=client_id,
            gateway_url=gateway_url,
            storetype=storetype,
            trantype=trantype,
            callback_url=callback_url,
        )
        self._confirmation_mode: ConfirmationMode = validate_confirmation_mode(confirmation_mode)
        self._account_type: AccountType = validate_account_type(account_type)
        self.__store_key = SecretString(key)
        _warn_if_weak_store_key(self.__store_key)

        self._client_id = client
        self._gateway_url = url
        self._storetype = store_type
        self._trantype = tran_type
        self._callback_url = callback
        self._builder = PaymentBuilder(
            client_id=client,
            store_key=self.__store_key,
            storetype=store_type,
            trantype=tran_type,
            account_type=self._account_type,
            callback_url=callback,
        )
        self._verifier = CallbackVerifier(store_key=self.__store_key, confirmation_mode=self._confirmation_mode)

    @classmethod
    def from_dict(cls, config: Mapping[str, Any]) -> CMIPaymentGateway:
        """Create a gateway from a mapping (a settings dict, a parsed JSON or YAML file...).

        Keys are matched case-insensitively and with or without underscores, so cmi-node's
        ``storeKey`` / ``gatewayUrl`` spellings work too. Unknown or duplicate keys are
        rejected, so a typo fails at startup.
        """
        return cls(**normalize_config(config))

    # ------------------------------------------------------------------ payment page

    def create_payment_params(self, request: Mapping[str, Any] | None = None, /, **fields: Any) -> dict[str, str]:
        """Build the parameters to post to CMI, ``hash`` included.

        Give the fields as a mapping, as keyword arguments, or both. Field names are CMI's
        (``amount``, ``currency``, ``BillToName``, ``email``, ``okUrl``, ``failUrl``,
        ``shopUrl``, ``oid``, ``lang``...), compared case-insensitively. Other fields
        (``id1``, ``qty1``, ``price1``...) are posted as they are and included in the hash.

        :returns: Exactly what is posted to CMI, every value as text.
        :raises CMIValidationError: when a field is missing or invalid.
        """
        merged: dict[str, Any] = dict(request) if request is not None else {}
        for key, value in fields.items():
            if key in merged:
                raise TypeError(f"Field {key!r} given both in the mapping and as a keyword argument")
            merged[key] = value
        return self._builder.build(merged)

    def generate_payment_form(self, params: Mapping[str, Any], *, nonce: str | None = None) -> str:
        """The HTML page that posts ``params`` to CMI by itself (with a "Continue" button
        when JavaScript is off). Pass your CSP ``nonce`` under a strict Content-Security-Policy."""
        return generate_form(self._gateway_url, params, nonce)

    def generate_payment_inputs(self, params: Mapping[str, Any]) -> list[str]:
        """Only the escaped hidden ``<input>`` elements, to build your own form."""
        return generate_inputs(params)

    # ------------------------------------------------------------------ callback

    def verify_callback(self, params: Mapping[str, Any]) -> CallbackResult:
        """Verify a callback (or okUrl/failUrl request) from CMI: check its HASH and read it.

        ``params`` are the posted form fields; list values (a repeated field) keep their
        last value. Use :func:`cmi.parse_form_body` for a raw request body.
        """
        return self._verifier.verify(params)

    def create_callback_handler(self, **options: Any) -> CallbackHandler:
        """A :class:`CallbackHandler` for this gateway (``validate_order``, ``on_success``,
        ``on_failure``, ``success_response``, ``failure_response``, ``declined_response``,
        ``support_get_method``)."""
        return CallbackHandler(self, **options)

    # ------------------------------------------------------------------ settings

    @property
    def confirmation_mode(self) -> ConfirmationMode:
        return self._confirmation_mode

    def get_confirmation_mode(self) -> ConfirmationMode:
        return self._confirmation_mode

    @property
    def gateway_url(self) -> str:
        return self._gateway_url

    def get_config(self) -> dict[str, Any]:
        """The settings, without the store key."""
        return {
            "client_id": self._client_id,
            "gateway_url": self._gateway_url,
            "storetype": self._storetype,
            "trantype": self._trantype,
            "callback_url": self._callback_url,
            "confirmation_mode": self._confirmation_mode,
            "account_type": self._account_type,
        }

    def __repr__(self) -> str:
        return (
            f"CMIPaymentGateway(client_id={self._client_id!r}, gateway_url={self._gateway_url!r}, "
            f"store_key='********', confirmation_mode={self._confirmation_mode!r})"
        )

    def __reduce__(self) -> NoReturn:
        raise TypeError("CMIPaymentGateway cannot be pickled: it holds the CMI store key")
