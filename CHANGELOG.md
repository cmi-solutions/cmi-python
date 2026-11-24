# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-11-24

First release: the Python port of [cmi-node](https://github.com/cmi-solutions/cmi-node) 2.1.0.

### Added
- **Standard kit** (`cmi.standard`): `CMIPaymentGateway` with `create_payment_params()`,
  `generate_payment_form()` (CSP nonce support), `generate_payment_inputs()` and `verify_callback()`;
  `CallbackHandler` with `validate_order` (run before CMI is answered), `on_success` / `on_failure`,
  custom answers, and sync (`handle`, `evaluate`, `notify`) and async (`handle_async`,
  `evaluate_async`, `notify_async`) methods; `parse_form_body()` for raw callback bodies.
- Byte-identical `ver3` hashes with CMI's reference PHP scripts and with cmi-node: `natcasesort()`
  field order, `str_without_accents()` billing cleaning, PHP `trim()`, `html_entity_decode()` and the
  trailing-newline rule on callbacks, the "document" anti-XSS rule, half-up rounding to the cent.
  Tested against the PHP-computed vectors used by cmi-node.
- **API kit** (`cmi.api`): `CMIApiClient` and `AsyncCMIApiClient` for CMI's back-office XML API (CC5):
  `post_auth()`, `refund()`, `void()`, `order_status()` and `order_history()`. https only, redirects
  refused, answers over 1 MB rejected, no automatic retry, pluggable `http_post` transport. CMI's XML is
  read by a single-pass parser that refuses DOCTYPE and entity declarations.
- **Adapters** (`cmi.adapters`): Django (`create_django_view`, exempt from CSRF and from Django 5.1's
  `LoginRequiredMiddleware`, usable as is in Django REST framework projects), Flask
  (`create_flask_view`, `register_flask_callback`) and FastAPI/Starlette (`create_starlette_endpoint`,
  `register_fastapi_callback`, 100 KB body limit). Each answers CMI first, then runs the hooks.
- Secrets kept in `SecretString` (masked in `repr`/`str`/f-strings, not picklable); the gateway and the
  API clients refuse to be pickled; the API request body is never chained to exceptions.
- Amounts as exact `Decimal` in callback results and order statuses; `CMIValidationError` (a
  `ValueError`) for invalid settings and requests; logging through the standard `"cmi"` logger.
- No runtime dependencies, fully typed (`py.typed`, `mypy --strict`), Python 3.10+.

[1.0.0]: https://github.com/cmi-solutions/cmi-python/releases/tag/v1.0.0
