# Hosting a webhook receiver

Plaid pushes a notification to an HTTPS endpoint; a deployed MyFinanceKit
integration does not need to poll the bank continuously. Plaid still refreshes
transaction data on its own cadence, so this is not a real-time bank feed.

```text
Plaid --HTTPS POST--> webhook receiver --verified event--> durable queue
                                                            |
                                                            v
                                                per-Item sync worker
                                                            |
                                                            v
                                                  database + cursor
                                                            |
                                                            v
                                               dashboard / spreadsheet
```

## Optional FastAPI integration

```sh
python -m pip install -e ".[server]"
```

Each deployer uses their **own** Plaid credentials and HTTPS domain. Register
the public URL with `finance.link.create_token(..., webhook_url=url)` for
new Items or `finance.link.update_webhook(access_token, url)` for existing
Items. Use separate deployments and credentials for Sandbox and Production.

The package supplies an adapter factory. Use this pattern in your own server
application after implementing a durable queue; the example intentionally
does not provide a queue or store financial records:

```python
from myfinancekit import FinanceClient, WebhookRouter
from myfinancekit.server import create_webhook_app
from my_app.queue import queue_sync  # Your durable, idempotent enqueue function.

finance = FinanceClient.from_env()
webhooks = WebhookRouter()

@webhooks.on("SYNC_UPDATES_AVAILABLE", webhook_type="TRANSACTIONS")
def on_transaction_update(event):
    # Resolve the Item against your own authorized connections inside queue_sync.
    # Enqueue or raise; do not synchronously fetch the transactions here.
    queue_sync(event.item_id)

app = create_webhook_app(finance.webhook_verifier(), webhooks)
```

`WebhookRouter` needs no extra dependencies. Register one synchronous callback
per code/type at startup; `webhook_type` is optional. An exact type/code route
takes precedence over a code-only route, and unregistered event codes are
intentionally acknowledged without processing. Register additional routes for
Item errors and other notifications your application needs. Existing direct
callbacks passed to `create_webhook_app` still work. Outside FastAPI, verify the
raw request using `finance.webhook_verifier()` before calling `webhooks.dispatch(event)`.
The router by itself does not authenticate requests.

Verified events expose `webhook_type`, `webhook_code`, `item_id`, and optional
`user_id`, `initial_update_complete`, `historical_update_complete`, and
`environment`. Optional fields are `None` when absent. These fields describe
notification readiness, not transactions themselves; resolve tokens and cursors
from your own storage. Do not treat provider IDs as authentication or log them.

Expose this ASGI app with e.g. `uvicorn my_app:app --host 127.0.0.1 --port 8000`
behind a TLS-terminating reverse proxy. Supply a lifecycle hook in your app
to close the FinanceClient on shutdown. Register the full public HTTPS URL,
ending in `/webhooks/plaid`, not the local address. Do not expose a local dev
server with real credentials.

The receiver validates the Plaid-Verification JWT (ES256), fetches and briefly
caches Plaid public keys, checks the issue time and compares the SHA-256 digest
of the unmodified request body. It returns a success response only when the
callback returns successfully. Rate limit at your reverse proxy, configure
body and timeout limits, keep logs free of personal data, and monitor errors.

## Queue and worker contract

- Only acknowledge after durable enqueue; use an idempotent callback that
  coalesces repeated sync requests by Item. Plaid can retry deliveries, and
  signature freshness alone does not prevent replays.
- Use the configured environment and your own Item ownership mapping when
  resolving events; never route a Sandbox event to a Production connection.
- On a new connection, first call `transactions.sync` once even if there are
  no updates, then listen for `TRANSACTIONS / SYNC_UPDATES_AVAILABLE`.
- The worker resolves the event's Item ID to the authorized owner's encrypted
  token and saved cursor in the application's private database.
- For each Item, lock or serialize workers, fetch all sync pages, and apply the
  added, modified and removed lists with the final cursor in one database
  transaction. If any step fails, retain the original cursor.
- Handle provider errors such as reauthentication, rate limits, and unavailable
  data; apply controlled backoff and retry policy. Do not repeatedly retry
  authentication failures.
- Periodic reconciliation remains useful as a fallback for missed notifications.
  Store immutable transaction IDs rather than relying on hash-based deduplication.
- Implement re-link and disconnection flows separately, including revocation
  and local data removal.

The package deliberately does not ship a running public server, durable queue,
credential vault, user authentication, or database yet.

References:
[Plaid webhook verification](https://plaid.com/docs/api/webhooks/webhook-verification/),
[Transactions Sync](https://plaid.com/docs/api/products/transactions/#transactionssync).
