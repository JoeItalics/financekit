"""Verify Plaid webhooks before an application processes them.

Install the optional webhooks extra. Supply the exact raw HTTP body, before JSON parsing.
Verification authenticates a notification, not its delivery uniqueness.
"""

import hashlib
import hmac
import inspect
import json
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from threading import Lock
from typing import Any

from .errors import ConfigurationError, WebhookVerificationError
from .models import WebhookEvent

type WebhookHandler = Callable[[WebhookEvent], None]


class WebhookRouter:
    """Route verified events to synchronous, application-owned callbacks.

    Register handlers at startup. Match a code alone or a specific type and
    code; an exact type match takes precedence. Unregistered events are ignored.
    This class does not verify signatures or provide a queue or retry service.
    """

    def __init__(self) -> None:
        self._handlers: dict[tuple[str | None, str], WebhookHandler] = {}

    def on(
        self, webhook_code: str, *, webhook_type: str | None = None
    ) -> Callable[[WebhookHandler], WebhookHandler]:
        """Decorate one handler for the given notification code and optional type."""
        if not isinstance(webhook_code, str) or not webhook_code.strip():
            raise ValueError("webhook_code must be a non-empty string.")
        if webhook_type is not None and (
            not isinstance(webhook_type, str) or not webhook_type.strip()
        ):
            raise ValueError("webhook_type must be a non-empty string or None.")
        key = (webhook_type, webhook_code)

        def register(handler: WebhookHandler) -> WebhookHandler:
            if not callable(handler) or (
                inspect.iscoroutinefunction(handler)
                or inspect.isgeneratorfunction(handler)
                or inspect.isasyncgenfunction(handler)
            ):
                raise TypeError("Webhook handlers must be synchronous callables.")
            if key in self._handlers:
                raise ValueError("A handler is already registered for this webhook route.")
            self._handlers[key] = handler
            return handler

        return register

    def dispatch(self, event: WebhookEvent) -> None:
        """Call the matching handler, propagating failures so delivery can be retried."""
        handler = self._handlers.get((event.webhook_type, event.webhook_code))
        if handler is None:
            handler = self._handlers.get((None, event.webhook_code))
        if handler is not None:
            result = handler(event)
            # A callable object or decorator can conceal an async function.
            # Never acknowledge a callback whose work was not actually executed.
            if inspect.iscoroutine(result):
                result.close()
                raise TypeError("Webhook handlers must not return awaitables.")
            if (
                inspect.isawaitable(result)
                or inspect.isgenerator(result)
                or inspect.isasyncgen(result)
            ):
                raise TypeError("Webhook handlers must finish synchronously.")

    __call__ = dispatch


class PlaidWebhookVerifier:
    def __init__(self, fetch_key: Callable[[str], dict[str, Any]]) -> None:
        try:
            import jwt
        except ImportError:
            raise ConfigurationError("Install myfinancekit[webhooks] to verify events.") from None
        self._jwt = jwt
        self._fetch_key = fetch_key
        self._keys: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._lock = Lock()

    def _key(self, kid: str) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cached = self._keys.get(kid)
            if cached and cached[0] > now:
                return cached[1]
            self._keys.pop(kid, None)
            key = self._fetch_key(kid)
            expired_at = key.get("expired_at")
            if (
                key.get("kid") != kid
                or key.get("alg") != "ES256"
                or key.get("kty") != "EC"
                or key.get("crv") != "P-256"
                or key.get("use") != "sig"
                or (expired_at is not None and expired_at <= now)
            ):
                raise WebhookVerificationError("Invalid or expired webhook signing key.")
            expires = min(now + 300, expired_at) if expired_at is not None else now + 300
            self._keys[kid] = (expires, key)
            if len(self._keys) > 32:
                self._keys.popitem(last=False)
            return key

    def verify(self, raw_body: bytes, signature: str) -> WebhookEvent:
        """Check ES256 signature, issued-at time, and SHA-256 body digest."""
        jwt = self._jwt
        if not signature or len(signature) > 8192 or len(raw_body) > 1_000_000:
            raise WebhookVerificationError("Invalid webhook size or missing verification header.")
        try:
            header = jwt.get_unverified_header(signature)
            kid = header.get("kid")
            if (
                header.get("alg") != "ES256"
                or not isinstance(kid, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", kid)
            ):
                raise WebhookVerificationError("Invalid webhook signature header.")
            key = jwt.PyJWK.from_dict(self._key(kid), algorithm="ES256")
            claims = jwt.decode(
                signature,
                key.key,
                algorithms=["ES256"],
                options={"require": ["iat", "request_body_sha256"]},
            )
            issued_at = claims["iat"]
            if type(issued_at) is not int or not 0 <= time.time() - issued_at <= 300:
                raise WebhookVerificationError("Webhook timestamp is outside the allowed window.")
            claimed_hash = claims["request_body_sha256"]
            if not isinstance(claimed_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", claimed_hash):
                raise WebhookVerificationError("Invalid webhook body digest.")
            if not hmac.compare_digest(hashlib.sha256(raw_body).hexdigest(), claimed_hash):
                raise WebhookVerificationError("Webhook body digest does not match.")
            body = json.loads(raw_body)
            if not isinstance(body, dict):
                raise WebhookVerificationError("Webhook body must be a JSON object.")
            kind, code, item_id = (
                body.get("webhook_type"),
                body.get("webhook_code"),
                body.get("item_id"),
            )
            if (
                not isinstance(kind, str)
                or not isinstance(code, str)
                or (item_id is not None and not isinstance(item_id, str))
            ):
                raise WebhookVerificationError("Invalid webhook event fields.")
            if kind == "TRANSACTIONS" and code == "SYNC_UPDATES_AVAILABLE" and not item_id:
                raise WebhookVerificationError("Sync notification is missing an Item ID.")
            user_id = body.get("user_id")
            initial = body.get("initial_update_complete")
            historical = body.get("historical_update_complete")
            environment = body.get("environment")
            if (
                (user_id is not None and not isinstance(user_id, str))
                or (initial is not None and type(initial) is not bool)
                or (historical is not None and type(historical) is not bool)
                or (environment is not None and environment not in ("sandbox", "production"))
            ):
                raise WebhookVerificationError("Invalid webhook notification metadata.")
            return WebhookEvent(kind, code, item_id, user_id, initial, historical, environment)
        except (jwt.PyJWTError, ValueError, TypeError, KeyError):
            raise WebhookVerificationError("Webhook verification failed.") from None
