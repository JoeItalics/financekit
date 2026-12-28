"""Run with your own Sandbox keys set in the environment."""

from myfinancekit import FinanceClient

with FinanceClient.from_env() as finance:
    item = finance.link.sandbox_item()
    try:
        accounts = finance.accounts.list(item.access_token)
        changes = finance.transactions.sync(item.access_token)
        print(f"Accounts: {len(accounts)}, transactions added: {len(changes.added)}")
        print(f"Sync status: {changes.update_status}")
        # An initial sync may return no transactions while Plaid prepares history.
    finally:
        # This disposable example does not retain the access token.
        finance.link.disconnect(item.access_token)
