from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest

from myfinancekit import (
    ConfigurationError,
    ConnectedItem,
    FinanceClient,
    PlaidConfig,
    ProviderError,
    SyncError,
)
from myfinancekit.models import SyncPage, Transaction
from myfinancekit.providers.base import BankingProvider


def transaction(id: str) -> Transaction:
    return Transaction(
        id,
        "account-1",
        date(2026, 1, 2),
        Decimal("12.34"),
        "USD",
        "Test",
        None,
        "FOOD_AND_DRINK",
        None,
        False,
        None,
    )


def page(added=(), modified=(), removed=(), cursor="next", more=False):
    return SyncPage(added, modified, removed, cursor, more, "HISTORICAL_UPDATE_COMPLETE")


@pytest.fixture
def provider():
    return Mock(spec=BankingProvider)


def test_config(monkeypatch):
    monkeypatch.setenv("PLAID_CLIENT_ID", "private-id")
    monkeypatch.setenv("PLAID_SECRET", "private-secret")
    monkeypatch.delenv("PLAID_ENV", raising=False)
    config = PlaidConfig.from_env()
    assert config.environment == "sandbox"
    assert "private-secret" not in repr(config)
    assert "private-id" not in repr(config)
    assert "private-token" not in repr(ConnectedItem("id", "private-token"))
    monkeypatch.setenv("PLAID_ENV", "invalid")
    with pytest.raises(ConfigurationError):
        PlaidConfig.from_env()


def test_missing_credentials():
    with pytest.raises(ConfigurationError):
        PlaidConfig("", "")


def test_default_balances_are_cached(provider):
    client = FinanceClient(provider)
    client.accounts.list("token")
    provider.accounts.assert_called_once_with("token")
    client.accounts.balances("token", fresh=True)
    provider.accounts.assert_called_with("token", fresh=True)


def test_sync_collects_all_pages(provider):
    provider.sync_page.side_effect = [
        page((transaction("new"),), cursor="page-2", more=True),
        page(modified=(transaction("changed"),), removed=("deleted",), cursor="done"),
    ]
    result = FinanceClient(provider).transactions.sync("token", cursor="saved")
    assert result.added[0].transaction_id == "new"
    assert result.modified[0].transaction_id == "changed"
    assert result.removed == ("deleted",)
    assert result.next_cursor == "done"
    assert result.pages == 2
    assert [call.args for call in provider.sync_page.call_args_list] == [
        ("token", "saved", 500),
        ("token", "page-2", 500),
    ]


def test_mutation_restarts_from_original_cursor(provider):
    provider.sync_page.side_effect = [
        page((transaction("discard"),), cursor="page-2", more=True),
        ProviderError("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"),
        page((transaction("keep"),), cursor="done"),
    ]
    result = FinanceClient(provider).transactions.sync("token", cursor="saved")
    assert [tx.transaction_id for tx in result.added] == ["keep"]
    assert provider.sync_page.call_args.args == ("token", "saved", 500)


def test_repeated_cursor_guard(provider):
    provider.sync_page.return_value = page(cursor="", more=True)
    with pytest.raises(SyncError):
        FinanceClient(provider).transactions.sync("token")


def test_no_cursor_advance_on_error(provider):
    provider.sync_page.side_effect = [
        page(cursor="temporary", more=True),
        ProviderError("ITEM_LOGIN_REQUIRED"),
    ]
    with pytest.raises(ProviderError, match="ITEM_LOGIN_REQUIRED"):
        FinanceClient(provider).transactions.sync("token", cursor="saved")


def test_sync_not_ready_is_valid(provider):
    provider.sync_page.return_value = SyncPage((), (), (), "", False, "NOT_READY")
    result = FinanceClient(provider).transactions.sync("token")
    assert result.next_cursor == ""
    assert result.update_status == "NOT_READY"


def test_no_retry_on_other_provider_error(provider):
    provider.sync_page.side_effect = ProviderError("RATE_LIMIT_EXCEEDED")
    with pytest.raises(ProviderError):
        FinanceClient(provider).transactions.sync("token")
    assert provider.sync_page.call_count == 1


def test_context_closes_provider(provider):
    with FinanceClient(provider):
        pass
    provider.close.assert_called_once()
