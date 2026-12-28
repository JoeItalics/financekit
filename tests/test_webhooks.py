import hashlib
import json
import time
from unittest.mock import Mock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from myfinancekit import WebhookEvent, WebhookRouter, WebhookVerificationError
from myfinancekit.server import create_webhook_app
from myfinancekit.webhooks import PlaidWebhookVerifier


@pytest.fixture
def signed_event():
    private = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private.public_key()))
    jwk.update({"kid": "test-key", "alg": "ES256", "use": "sig", "expired_at": None})
    fetch = Mock(return_value=jwk)
    verifier = PlaidWebhookVerifier(fetch)
    body = b'{"webhook_type":"TRANSACTIONS","webhook_code":"SYNC_UPDATES_AVAILABLE","item_id":"id"}'

    def sign(payload=body, age=0):
        return jwt.encode(
            {
                "iat": int(time.time()) - age,
                "request_body_sha256": hashlib.sha256(payload).hexdigest(),
            },
            private,
            algorithm="ES256",
            headers={"kid": "test-key"},
        )

    return verifier, fetch, body, sign


def test_valid_signature_and_cached_key(signed_event):
    verifier, fetch, body, sign = signed_event
    for _ in range(2):
        event = verifier.verify(body, sign())
        assert event.webhook_code == "SYNC_UPDATES_AVAILABLE"
        assert event.item_id == "id"
    fetch.assert_called_once_with("test-key")


def test_reject_tampered_raw_body(signed_event):
    verifier, _, body, sign = signed_event
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body + b" ", sign())


def test_reject_old_event(signed_event):
    verifier, _, body, sign = signed_event
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body, sign(age=301))


def test_reject_wrong_algorithm(signed_event):
    verifier, fetch, body, _ = signed_event
    forged = jwt.encode(
        {"iat": int(time.time()), "request_body_sha256": hashlib.sha256(body).hexdigest()},
        "x" * 32,
        algorithm="HS256",
        headers={"kid": "test-key"},
    )
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body, forged)
    fetch.assert_not_called()


def test_receiver_queues_only_verified_events(signed_event):
    verifier, _, body, sign = signed_event
    enqueue = Mock()
    with TestClient(create_webhook_app(verifier, enqueue)) as client:
        path = "/webhooks/plaid"
        assert client.post(path, content=body).status_code == 400
        assert (
            client.post(
                path, content=body + b" ", headers={"Plaid-Verification": sign()}
            ).status_code
            == 400
        )
        enqueue.assert_not_called()
        assert (
            client.post(path, content=body, headers={"Plaid-Verification": sign()}).status_code
            == 200
        )
        assert enqueue.call_args.args[0].item_id == "id"
        enqueue.side_effect = RuntimeError("queue offline")
        assert (
            client.post(path, content=body, headers={"Plaid-Verification": sign()}).status_code
            == 503
        )


def test_reject_wrong_es256_key(signed_event):
    verifier, _, body, _ = signed_event
    attacker = ec.generate_private_key(ec.SECP256R1())
    signature = jwt.encode(
        {"iat": int(time.time()), "request_body_sha256": hashlib.sha256(body).hexdigest()},
        attacker,
        algorithm="ES256",
        headers={"kid": "test-key"},
    )
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body, signature)


def test_reject_expired_signing_key(signed_event):
    verifier, fetch, body, sign = signed_event
    fetch.return_value["expired_at"] = int(time.time()) - 5
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body, sign())


def test_signed_sync_notification_preserves_metadata(signed_event):
    verifier, _, original, sign = signed_event
    payload = json.loads(original)
    payload.update(
        user_id="example-user",
        initial_update_complete=True,
        historical_update_complete=False,
        environment="sandbox",
    )
    body = json.dumps(payload).encode()
    assert verifier.verify(body, sign(body)) == WebhookEvent(
        "TRANSACTIONS", "SYNC_UPDATES_AVAILABLE", "id", "example-user", True, False, "sandbox"
    )
    legacy = verifier.verify(original, sign())
    assert legacy.environment is None
    assert legacy.initial_update_complete is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("initial_update_complete", "true"),
        ("historical_update_complete", 1),
        ("user_id", []),
        ("environment", "unknown"),
        ("item_id", None),
        ("item_id", ""),
    ],
)
def test_reject_malformed_signed_metadata(signed_event, field, value):
    verifier, _, original, sign = signed_event
    payload = json.loads(original)
    payload[field] = value
    body = json.dumps(payload).encode()
    with pytest.raises(WebhookVerificationError):
        verifier.verify(body, sign(body))


def test_router_specific_type_wins_and_unknown_events_are_ignored():
    router = WebhookRouter()
    calls = []

    @router.on("ERROR")
    def general(event):
        calls.append(("general", event.item_id))

    @router.on("ERROR", webhook_type="ITEM")
    def item(event):
        calls.append(("item", event.item_id))

    router.dispatch(WebhookEvent("ITEM", "ERROR", "one"))
    router(WebhookEvent("AUTH", "ERROR", "two"))
    router(WebhookEvent("TRANSACTIONS", "DEFAULT_UPDATE", "three"))
    assert calls == [("item", "one"), ("general", "two")]
    with pytest.raises(ValueError, match="already registered"):
        router.on("ERROR", webhook_type="ITEM")(item)


def test_router_rejects_async_handlers_and_invalid_routes():
    router = WebhookRouter()

    async def async_handler(event):
        pass

    with pytest.raises(TypeError, match="synchronous"):
        router.on("ERROR")(async_handler)
    with pytest.raises(ValueError, match="non-empty"):
        router.on("")
    with pytest.raises(ValueError, match="non-empty"):
        router.on("ERROR", webhook_type="")


def test_router_does_not_acknowledge_hidden_async_handler(signed_event):
    verifier, _, body, sign = signed_event
    router = WebhookRouter()

    @router.on("SYNC_UPDATES_AVAILABLE")
    def returns_coroutine(event):
        async def work():
            pass

        return work()

    with TestClient(create_webhook_app(verifier, router)) as client:
        response = client.post(
            "/webhooks/plaid", content=body, headers={"Plaid-Verification": sign()}
        )
        assert response.status_code == 503


def test_router_receives_verified_events_and_propagates_queue_failures(signed_event):
    verifier, _, original, sign = signed_event
    router = WebhookRouter()
    queue_sync = Mock()

    @router.on("SYNC_UPDATES_AVAILABLE", webhook_type="TRANSACTIONS")
    def on_transaction_update(event):
        queue_sync(event.item_id)

    with TestClient(create_webhook_app(verifier, router)) as client:
        path = "/webhooks/plaid"
        assert client.post(path, content=original).status_code == 400
        assert client.post(
            path, content=original + b" ", headers={"Plaid-Verification": sign()}
        ).status_code == 400
        queue_sync.assert_not_called()
        unrelated = json.dumps(
            {"webhook_type": "TRANSACTIONS", "webhook_code": "DEFAULT_UPDATE", "item_id": "id"}
        ).encode()
        assert client.post(
            path, content=unrelated, headers={"Plaid-Verification": sign(unrelated)}
        ).status_code == 200
        queue_sync.assert_not_called()
        assert client.post(
            path, content=original, headers={"Plaid-Verification": sign()}
        ).status_code == 200
        queue_sync.assert_called_once_with("id")
        queue_sync.side_effect = RuntimeError("queue unavailable")
        assert client.post(
            path, content=original, headers={"Plaid-Verification": sign()}
        ).status_code == 503
