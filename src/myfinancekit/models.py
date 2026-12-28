"""Provider-independent financial models."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class ConnectedItem:
    item_id: str
    access_token: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class LinkToken:
    token: str = field(repr=False)
    expiration: datetime


@dataclass(frozen=True, slots=True)
class Balance:
    current: Decimal | None
    available: Decimal | None
    limit: Decimal | None
    currency: str | None


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    name: str
    type: str
    subtype: str | None
    mask: str | None
    balance: Balance


@dataclass(frozen=True, slots=True)
class Transaction:
    transaction_id: str
    account_id: str
    date: date
    amount: Decimal
    currency: str | None
    name: str
    merchant: str | None
    category: str | None
    detailed_category: str | None
    pending: bool
    pending_transaction_id: str | None


@dataclass(frozen=True, slots=True)
class SyncPage:
    added: tuple[Transaction, ...]
    modified: tuple[Transaction, ...]
    removed: tuple[str, ...]
    next_cursor: str
    has_more: bool
    update_status: str | None = None


@dataclass(frozen=True, slots=True)
class SyncResult:
    """Complete changes for one Item, with its next cursor."""

    added: tuple[Transaction, ...]
    modified: tuple[Transaction, ...]
    removed: tuple[str, ...]
    next_cursor: str
    pages: int
    update_status: str | None = None


@dataclass(frozen=True, slots=True)
class WebhookEvent:
    webhook_type: str
    webhook_code: str
    item_id: str | None
