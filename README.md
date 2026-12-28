# MyFinanceKit

A lightweight, extensible Python SDK for financial data aggregation with Plaid.
Build a finance dashboard, spreadsheet tool, scheduled sync worker or mobile
backend against the same Python interface.

**Status:** v0.1.0 development — Plaid Sandbox first. Not a production financial
application. No live credentials or financial data belong in this repository.

## Install locally

Python 3.12 or later. The distribution and import name are now `myfinancekit` (formerly `financekit`).
This project is not yet published to PyPI.

```sh
git clone https://github.com/JoeItalics/myfinancekit.git
cd myfinancekit
python -m venv .venv
# Activate .venv with your operating system's shell.
python -m pip install -e ".[dev]"
```

Register at the [Plaid Dashboard](https://dashboard.plaid.com/) and obtain your
Sandbox client ID and secret. Configure the **local process environment**:
```sh
export PLAID_ENV=sandbox
export PLAID_CLIENT_ID="your-sandbox-client-id"
export PLAID_SECRET="your-sandbox-secret"
python examples/sandbox.py
```
On Windows PowerShell, use `$env:PLAID_ENV = "sandbox"` and set the other two
variables the same way. `.env.example` documents the variables; the SDK does
not automatically read `.env` files. Use your own dotenv loader or secret manager
if you prefer. Never paste actual secrets into issue reports or public code.

## Quick start

```python
from myfinancekit import FinanceClient

with FinanceClient.from_env() as finance:
    # Create a disposable Sandbox Item (synthetic data only).
    item = finance.link.sandbox_item()
    accounts = finance.accounts.list(item.access_token)
    changes = finance.transactions.sync(item.access_token)
    # Apply changes.added, changes.modified, changes.removed to your data store.
    # Commit changes.next_cursor in the same database transaction.
    # Disconnect disposable test Items after experimenting.
    finance.link.disconnect(item.access_token)
```

Plaid may return an empty initial sync while it obtains data. See
`changes.update_status`. Pass your previously saved cursor to the next sync:
```python
changes = finance.transactions.sync(stored_access_token, cursor=saved_cursor)
```
Use this inside a live client context. The cursor belongs to a single Item and
must never be advanced if applying its changes fails. Upsert added and modified
transactions by Item and transaction ID, then delete removed IDs. Serialize
sync jobs per Item to protect against conflicting cursor updates.

## API overview

| Method | Purpose |
|---|---|
| `link.create_token(user_id, webhook_url=..., redirect_uri=...)` | Create a Plaid Link token for a user |
| `link.exchange(public_token)` | Backend exchange of a one-time public token |
| `link.sandbox_item()` | Connect a synthetic Sandbox Item |
| `link.update_webhook(access_token, webhook_url)` | Change an existing Item's webhook destination |
| `link.disconnect(access_token)` | Revoke a connected Item |
| `accounts.list(access_token)` | List accounts with cached balances |
| `accounts.balances(access_token, fresh=True)` | Explicitly request a live balance (may incur fees) |
| `transactions.sync(access_token, cursor=...)` | Fetch all pages of the incremental transaction delta |
| `webhook_verifier()` | Authenticate incoming Plaid webhook notifications |
| `WebhookRouter.on(webhook_code, webhook_type=...)` | Register a callback for verified notifications |

Returned dataclasses are independent of the Plaid SDK. Amounts use `Decimal`;
currency is preserved and unknown balances remain `None`. Positive Plaid
transaction amounts generally represent outflows; negative amounts represent
inflows. Pending items may be replaced by posted transactions with new IDs.
Do not equate every outflow with spending (transfers and credit card payments
are examples). Transactions Sync returns updates, not a date-filtered report.

## JSON and CSV exports

Export a completed `SyncResult` with no additional dependencies, API calls, or
automatic file writes:

```python
json_data = changes.to_json(indent=2)
csv_data = changes.to_csv()
spreadsheet_data = changes.to_csv(spreadsheet_safe=True)
```

The JSON string contains `added`, `modified`, `removed`, `next_cursor`, `pages`,
and `update_status`. Each transaction has the normalized model fields, with
decimal amounts encoded as strings for precision, ISO dates, JSON booleans for
`pending`, and `null` for missing values. `Transaction.to_dict()` provides an
individual JSON-compatible record.

CSV has one row per change, with an `operation` column (`added`, `modified`, or
`removed`) followed by transaction fields. Removed rows contain only the
transaction ID and operation. Missing values become empty cells, pending is
`true` or `false`, and an empty delta returns only the header. CSV is a table of
changes, **not** a full statement. Keep `changes.next_cursor` and the Item ID
separately when importing CSV; commit the cursor only after all changes succeed.
Use JSON when lossless null/empty distinctions and sync metadata are required.

The default CSV preserves original text for database imports. When opening a
CSV in a spreadsheet, use `spreadsheet_safe=True` to prefix formula-like text
with an apostrophe; this intentionally changes affected text cells and is not
a substitute for safe spreadsheet import settings. All exports contain plaintext
financial data. The caller is responsible for access control, encryption at
rest, retention and deletion. Do not log or publicly share exports.

## Webhook server (optional)

MyFinanceKit is server-agnostic. For applications requiring live notifications,
install `".[server]"` and use the optional FastAPI receiver with a durable
application-specific enqueue callback. See [webhook integration guide](docs/webhooks.md).
You must call transaction sync once per newly linked Item to activate
`SYNC_UPDATES_AVAILABLE` events. Webhooks notify you that data is available;
they are not the transaction data itself.

## Security and scope

- Sandbox is the default. Production must be deliberately selected and
  requires appropriate Plaid access and user authorization.
- Configure the production connection on a trusted backend, never inside
  a mobile client, spreadsheet or browser.
- Only the Transactions product is requested in the link flow; the package
  does not initiate money movement.
- Credentials and access tokens are not printed in model representations.
  Consumers must also avoid logging raw SDK data, serializing secrets, or
  enabling HTTP body debugging.
- The SDK does **not** persist access tokens or financial records. Applications
  must encrypt tokens at rest, enforce access control, and support revocation
  and data deletion before connecting real accounts.
- Responses and API failures expose normalized data and limited error metadata.
  The SDK avoids automatic retries of non-idempotent provider requests.
- Link creation is currently US/English only; customize the Link display name via
  `PLAID_CLIENT_NAME`. Production UI, OAuth configuration,
  user authentication, durable storage, synchronization scheduling, reporting,
  and deployment are intentionally out of scope for this first release.

## Development

```sh
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check .
```

Tests mock Plaid HTTPS responses using the official Python SDK. No credentials
or live financial accounts are required. An actual Sandbox smoke test requires
your own keys.

## Roadmap

1. Plaid client, account and transaction APIs, signed webhook adapter.
2. Dependency-free JSON and CSV exports; developer-owned storage and cursor management.
3. Webhook integration, scheduling and reconciliation examples.
4. Analytics and application integration examples.
5. Mobile client and additional providers.

See [Plaid documentation](https://plaid.com/docs/) and the MIT license.
MyFinanceKit is independent of Plaid.
