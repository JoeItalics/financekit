"""Official Plaid SDK adapter; all Plaid-specific code lives here."""

import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any, TypeVar

import httpx
import plaid
from plaid.core.api_error import ApiError
from plaid.environment import PlaidEnvironment
from plaid.types.account_base import AccountBase
from plaid.types.transaction import Transaction as PlaidTransaction

from ..config import PlaidConfig
from ..errors import ConfigurationError, ProviderError
from ..models import Account, Balance, ConnectedItem, LinkToken, SyncPage, Transaction

T = TypeVar("T")


def _safe_meta(value: Any) -> str | None:
    return (
        value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) else None
    )


def _decimal(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def _account(account: AccountBase) -> Account:
    b = account.balances
    return Account(
        account_id=account.account_id,
        name=account.name,
        type=account.type,
        subtype=account.subtype,
        mask=account.mask,
        balance=Balance(
            current=_decimal(b.current),
            available=_decimal(b.available),
            limit=_decimal(b.limit),
            currency=b.iso_currency_code or b.unofficial_currency_code,
        ),
    )


def _transaction(tx: PlaidTransaction) -> Transaction:
    category = tx.personal_finance_category
    return Transaction(
        transaction_id=tx.transaction_id,
        account_id=tx.account_id,
        date=tx.date,
        amount=Decimal(str(tx.amount)),
        currency=tx.iso_currency_code or tx.unofficial_currency_code,
        name=tx.name,
        merchant=tx.merchant_name,
        category=category.primary if category else None,
        detailed_category=category.detailed if category else None,
        pending=tx.pending,
        pending_transaction_id=tx.pending_transaction_id,
    )


class PlaidProvider:
    def __init__(self, config: PlaidConfig, *, sdk: plaid.Plaid | None = None) -> None:
        self._config = config
        self._http: httpx.Client | None = None
        if sdk is None:
            self._http = httpx.Client(timeout=config.timeout, follow_redirects=False)
            sdk = plaid.Plaid(
                client_id=config.client_id,
                secret=config.secret,
                environment=(
                    PlaidEnvironment.SANDBOX
                    if config.environment == "sandbox"
                    else PlaidEnvironment.PRODUCTION
                ),
                timeout=config.timeout,
                max_retries=0,
                httpx_client=self._http,
            )
        self._sdk = sdk

    def close(self) -> None:
        if self._http is not None:
            self._http.close()

    def _call(self, fn: Callable[..., T], **kwargs: Any) -> T:
        try:
            return fn(**kwargs)
        except ApiError as exc:
            body = (
                exc.body
                if isinstance(exc.body, dict)
                else {
                    "error_code": getattr(exc.body, "error_code", None),
                    "request_id": getattr(exc.body, "request_id", None),
                }
            )
            raise ProviderError(
                _safe_meta(body.get("error_code")) or "PLAID_API_ERROR",
                exc.status_code,
                _safe_meta(body.get("request_id")),
            ) from None
        except httpx.HTTPError:
            raise ProviderError("NETWORK_ERROR") from None

    def accounts(self, access_token: str, *, fresh: bool = False) -> tuple[Account, ...]:
        method = self._sdk.accounts.get_balance if fresh else self._sdk.accounts.get
        response = self._call(method, access_token=access_token)
        return tuple(_account(account) for account in response.accounts)

    def sync_page(self, access_token: str, cursor: str, count: int) -> SyncPage:
        response = self._call(
            self._sdk.transactions.sync, access_token=access_token, cursor=cursor, count=count
        )
        return SyncPage(
            added=tuple(_transaction(tx) for tx in response.added),
            modified=tuple(_transaction(tx) for tx in response.modified),
            removed=tuple(tx.transaction_id for tx in response.removed),
            next_cursor=response.next_cursor,
            has_more=response.has_more,
            update_status=response.transactions_update_status,
        )

    def link_token(
        self, user_id: str, *, webhook_url: str | None, redirect_uri: str | None
    ) -> LinkToken:
        kwargs: dict[str, Any] = {}
        if webhook_url:
            kwargs["webhook"] = webhook_url
        if redirect_uri:
            kwargs["redirect_uri"] = redirect_uri
        response = self._call(
            self._sdk.link.create_token,
            client_name=self._config.client_name,
            language="en",
            country_codes=["US"],
            user={"client_user_id": user_id},
            products=["transactions"],
            **kwargs,
        )
        return LinkToken(response.link_token, response.expiration)

    def exchange(self, public_token: str) -> ConnectedItem:
        response = self._call(self._sdk.item.exchange_public_token, public_token=public_token)
        return ConnectedItem(response.item_id, response.access_token)

    def sandbox_item(self, institution_id: str, webhook_url: str | None) -> ConnectedItem:
        if self._config.environment != "sandbox":
            raise ConfigurationError("Sandbox Items cannot be created in production.")
        kwargs = {"options": {"webhook": webhook_url}} if webhook_url else {}
        response = self._call(
            self._sdk.sandbox.create_public_token,
            institution_id=institution_id,
            initial_products=["transactions"],
            **kwargs,
        )
        return self.exchange(response.public_token)

    def update_webhook(self, access_token: str, webhook_url: str | None) -> None:
        self._call(self._sdk.item.update_webhook, access_token=access_token, webhook=webhook_url)

    def remove(self, access_token: str) -> None:
        self._call(self._sdk.item.remove, access_token=access_token)

    def verification_key(self, key_id: str) -> dict[str, Any]:
        response = self._call(self._sdk.webhook.get_verification_key, key_id=key_id)
        return response.key.model_dump()
