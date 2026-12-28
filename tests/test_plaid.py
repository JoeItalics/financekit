"""Exercise the official SDK using mock HTTPS responses, never real credentials."""

import json
from decimal import Decimal

import httpx
import plaid
import pytest
from plaid.environment import PlaidEnvironment

from myfinancekit import ConfigurationError, FinanceClient, PlaidConfig, ProviderError
from myfinancekit.providers.plaid import PlaidProvider

ACCOUNT = {
    "account_id": "acct-1",
    "balances": {"available": 123.45, "current": 150.10, "limit": None, "iso_currency_code": "USD"},
    "name": "Sandbox Checking",
    "type": "depository",
    "subtype": "checking",
    "mask": "1234",
}
ITEM = {
    "item_id": "item-1",
    "available_products": [],
    "billed_products": ["transactions"],
    "products": ["transactions"],
    "update_type": "background",
}
TX = {
    "transaction_id": "tx-1",
    "account_id": "acct-1",
    "date": "2026-01-02",
    "amount": 12.34,
    "name": "Store",
    "merchant_name": "Store",
    "pending": False,
    "iso_currency_code": "USD",
    "payment_meta": {},
    "location": {},
    "payment_channel": "in store",
    "counterparties": [],
    "personal_finance_category": {
        "primary": "FOOD_AND_DRINK",
        "detailed": "FOOD_AND_DRINK_GROCERIES",
    },
}


@pytest.fixture
def mock_client():
    clients = []

    def make(handler, environment="sandbox"):
        http = httpx.Client(transport=httpx.MockTransport(handler))
        clients.append(http)
        config = PlaidConfig("fake-id", "fake-secret", environment=environment)
        sdk = plaid.Plaid(
            client_id=config.client_id,
            secret=config.secret,
            environment=PlaidEnvironment.SANDBOX,
            max_retries=0,
            httpx_client=http,
        )
        return FinanceClient(PlaidProvider(config, sdk=sdk))

    yield make
    for http in clients:
        http.close()


def test_account_mapping_and_endpoint(mock_client):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        assert request.url.host == "sandbox.plaid.com"
        assert json.loads(request.content)["access_token"] == "fake-token"
        return httpx.Response(200, json={"accounts": [ACCOUNT], "item": ITEM, "request_id": "123"})

    client = mock_client(handler)
    account = client.accounts.list("fake-token")[0]
    assert account.balance.current == Decimal("150.1")
    assert account.balance.available == Decimal("123.45")
    client.accounts.balances("fake-token", fresh=True)
    assert paths == ["/accounts/get", "/accounts/balance/get"]


def test_transaction_mapping(mock_client):
    def handler(request):
        assert request.url.path == "/transactions/sync"
        assert json.loads(request.content)["cursor"] == "saved"
        return httpx.Response(
            200,
            json={
                "accounts": [ACCOUNT],
                "added": [TX],
                "modified": [],
                "removed": [{"transaction_id": "old", "account_id": "acct-1"}],
                "next_cursor": "next",
                "has_more": False,
                "request_id": "req",
                "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE",
            },
        )

    result = mock_client(handler).transactions.sync("fake-token", cursor="saved")
    assert result.added[0].amount == Decimal("12.34")
    assert result.added[0].category == "FOOD_AND_DRINK"
    assert result.removed == ("old",)


def test_link_and_sandbox_exchange(mock_client):
    paths = []
    url = "https://example.org/webhooks/plaid"

    def handler(request):
        body = json.loads(request.content)
        path = request.url.path
        paths.append(path)
        if path == "/link/token/create":
            assert body["webhook"] == url
            assert body["products"] == ["transactions"]
            assert body["user"]["client_user_id"] == "user-1"
            return httpx.Response(
                200,
                json={
                    "link_token": "link-fake",
                    "expiration": "2026-01-01T00:00:00Z",
                    "request_id": "req",
                },
            )
        if path == "/sandbox/public_token/create":
            assert body["options"]["webhook"] == url
            return httpx.Response(200, json={"public_token": "public-fake", "request_id": "req"})
        assert path == "/item/public_token/exchange"
        assert body["public_token"] == "public-fake"
        return httpx.Response(
            200,
            json={
                "access_token": "access-fake",
                "item_id": "item-1",
                "request_id": "req",
            },
        )

    client = mock_client(handler)
    assert client.link.create_token("user-1", webhook_url=url).token == "link-fake"
    item = client.link.sandbox_item(webhook_url=url)
    assert item.access_token == "access-fake"
    assert "access-fake" not in repr(item)
    assert len(paths) == 3


def test_sandbox_forbidden_in_production(mock_client):
    client = mock_client(lambda _: pytest.fail("network call"), "production")
    with pytest.raises(ConfigurationError):
        client.link.sandbox_item()


def test_api_error_sanitized(mock_client):
    def handler(request):
        return httpx.Response(
            400,
            json={
                "error_code": "ITEM_LOGIN_REQUIRED",
                "error_message": "private-secret",
                "error_type": "ITEM_ERROR",
                "request_id": "req",
                "display_message": None,
            },
        )

    with pytest.raises(ProviderError) as error:
        mock_client(handler).accounts.list("fake-token")
    assert error.value.code == "ITEM_LOGIN_REQUIRED"
    assert "private-secret" not in str(error.value)
    assert error.value.status == 400


def test_webhook_update_and_disconnect(mock_client):
    requests = []

    def handler(request):
        requests.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/item/webhook/update":
            return httpx.Response(200, json={"item": ITEM, "request_id": "req"})
        return httpx.Response(200, json={"removed": True, "request_id": "req"})

    client = mock_client(handler)
    client.link.update_webhook("fake-token", "https://example.org/webhooks/plaid")
    client.link.update_webhook("fake-token", None)
    client.link.disconnect("fake-token")
    assert requests[0][1]["webhook"] == "https://example.org/webhooks/plaid"
    assert "webhook" in requests[1][1] and requests[1][1]["webhook"] is None
    assert requests[2][0] == "/item/remove"
