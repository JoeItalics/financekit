import csv
import io
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

from myfinancekit import SyncResult, Transaction


def transaction() -> Transaction:
    return Transaction(
        transaction_id="pending-1",
        account_id="account-1",
        date=date(2026, 12, 27),
        amount=Decimal("123456789012345.6700"),
        currency="USD",
        name='Café, "Central"\nNYC',
        merchant=None,
        category="FOOD_AND_DRINK",
        detailed_category=None,
        pending=True,
        pending_transaction_id=None,
    )


def result() -> SyncResult:
    pending = transaction()
    posted = replace(
        pending,
        transaction_id="posted-1",
        pending=False,
        pending_transaction_id="pending-1",
        amount=Decimal("-0.0100"),
    )
    return SyncResult(
        (posted,),
        (replace(pending, transaction_id="pending-2"),),
        ("pending-1",),
        "next",
        2,
        "HISTORICAL_UPDATE_COMPLETE",
    )


def test_transaction_record_preserves_types():
    record = transaction().to_dict()
    assert record["date"] == "2026-12-27"
    assert record["amount"] == "123456789012345.6700"
    assert record["pending"] is True
    assert record["merchant"] is None
    assert isinstance(transaction().amount, Decimal)


def test_json_preserves_delta_and_cursor():
    changes = result()
    data = json.loads(changes.to_json(indent=2))
    assert data == {
        "added": [changes.added[0].to_dict()],
        "modified": [changes.modified[0].to_dict()],
        "removed": ["pending-1"],
        "next_cursor": "next",
        "pages": 2,
        "update_status": "HISTORICAL_UPDATE_COMPLETE",
    }
    assert data["added"][0]["pending"] is False
    assert data["added"][0]["pending_transaction_id"] == "pending-1"
    assert data["added"][0]["amount"] == "-0.0100"


def test_csv_preserves_operations_and_quotes():
    changes = result()
    rows = list(csv.DictReader(io.StringIO(changes.to_csv(), newline="")))
    assert [row["operation"] for row in rows] == ["added", "modified", "removed"]
    assert rows[0]["pending"] == "false"
    assert rows[1]["pending"] == "true"
    assert rows[1]["amount"] == "123456789012345.6700"
    assert rows[1]["name"] == 'Café, "Central"\nNYC'
    assert rows[0]["pending_transaction_id"] == "pending-1"
    assert rows[2]["transaction_id"] == "pending-1"
    assert all(not v for k, v in rows[2].items() if k not in ("transaction_id", "operation"))


def test_empty_exports_include_sync_metadata_and_csv_header():
    changes = SyncResult((), (), (), "cursor", 1, "NOT_READY")
    data = json.loads(changes.to_json())
    assert data["next_cursor"] == "cursor"
    assert data["update_status"] == "NOT_READY"
    assert data["added"] == data["modified"] == data["removed"] == []
    reader = csv.DictReader(io.StringIO(changes.to_csv(), newline=""))
    assert list(reader) == []
    assert "operation" in reader.fieldnames
    assert "pending" in reader.fieldnames


def test_spreadsheet_mode_prefixes_formula_like_text_only():
    tx = replace(transaction(), name="  =1+1", merchant="\ttext", amount=Decimal("-1.50"))
    changes = SyncResult((tx,), (), ("=removed",), "cursor", 1)
    raw, removed = csv.DictReader(io.StringIO(changes.to_csv()))
    assert raw["name"] == "  =1+1"
    assert removed["transaction_id"] == "=removed"
    escaped, removed = csv.DictReader(io.StringIO(changes.to_csv(spreadsheet_safe=True)))
    assert escaped["name"] == "'  =1+1"
    assert escaped["merchant"] == "'\ttext"
    assert escaped["amount"] == "-1.50"
    assert removed["transaction_id"] == "'=removed"
