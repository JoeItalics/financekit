"""Provider-independent financial models."""

import csv
import io
import json
from dataclasses import asdict, dataclass, field, fields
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

    def to_dict(self) -> dict[str, str | bool | None]:
        """Return a JSON-compatible record with exact decimal amounts and ISO dates."""
        record = asdict(self)
        record["amount"] = str(self.amount)
        record["date"] = self.date.isoformat()
        return record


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

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize a complete delta and checkpoint, without making API calls."""
        return json.dumps(
            {
                "added": [tx.to_dict() for tx in self.added],
                "modified": [tx.to_dict() for tx in self.modified],
                "removed": list(self.removed),
                "next_cursor": self.next_cursor,
                "pages": self.pages,
                "update_status": self.update_status,
            },
            ensure_ascii=False,
            indent=indent,
        )

    def to_csv(self, *, spreadsheet_safe: bool = False) -> str:
        """Serialize transaction changes as rows, not a full transaction history.

        Save next_cursor separately, only after applying the complete delta.
        For spreadsheet use, spreadsheet_safe prefixes formula-like text with
        an apostrophe. The default preserves the original text for data import.
        """
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(
            buffer, fieldnames=["operation", *(f.name for f in fields(Transaction))]
        )
        writer.writeheader()

        def write(operation: str, record: dict[str, str | bool | None]) -> None:
            row = dict(record)
            if spreadsheet_safe:
                for key, value in row.items():
                    # Decimal amounts and ISO dates are structured, not user text.
                    if key not in ("amount", "date") and isinstance(value, str):
                        if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(
                            ("=", "+", "-", "@", "＝", "＋", "－", "＠")
                        ):
                            row[key] = "'" + value
            if isinstance(row.get("pending"), bool):
                row["pending"] = str(row["pending"]).lower()
            writer.writerow({"operation": operation, **row})

        for tx in self.added:
            write("added", tx.to_dict())
        for tx in self.modified:
            write("modified", tx.to_dict())
        for transaction_id in self.removed:
            write("removed", {"transaction_id": transaction_id})
        return buffer.getvalue()


@dataclass(frozen=True, slots=True)
class WebhookEvent:
    webhook_type: str
    webhook_code: str
    item_id: str | None
    user_id: str | None = None
    initial_update_complete: bool | None = None
    historical_update_complete: bool | None = None
    environment: str | None = None
