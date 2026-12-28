import hashlib
import json
import time
from unittest.mock import Mock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from myfinancekit import WebhookVerificationError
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
