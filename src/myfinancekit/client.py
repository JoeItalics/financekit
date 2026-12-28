"""Framework-agnostic, synchronous public SDK."""

from .config import PlaidConfig
from .errors import ProviderError, SyncError
from .models import Account, ConnectedItem, LinkToken, SyncResult, Transaction
from .providers.base import BankingProvider
from .providers.plaid import PlaidProvider
from .webhooks import PlaidWebhookVerifier


class Accounts:
    def __init__(self, provider: BankingProvider) -> None:
        self._provider = provider

    def list(self, access_token: str) -> tuple[Account, ...]:
        """Retrieve accounts and Plaid's cached balances."""
        return self._provider.accounts(access_token)

    def balances(self, access_token: str, *, fresh: bool = False) -> tuple[Account, ...]:
        """Explicitly opt into a potentially separately billed live balance request."""
        return self._provider.accounts(access_token, fresh=fresh)


class Transactions:
    def __init__(self, provider: BankingProvider) -> None:
        self._provider = provider

    def sync(
        self,
        access_token: str,
        *,
        cursor: str = "",
        count: int = 500,
        mutation_retries: int = 2,
        max_pages: int = 1000,
    ) -> SyncResult:
        """Return a complete delta. Save its cursor only after applying all changes."""
        if not 1 <= count <= 500:
            raise ValueError("count must be between 1 and 500.")
        if mutation_retries < 0 or max_pages < 1:
            raise ValueError("mutation_retries must be nonnegative; max_pages must be positive.")
        for attempt in range(mutation_retries + 1):
            try:
                return self._collect(access_token, cursor, count, max_pages)
            except ProviderError as exc:
                if exc.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                    raise
                if attempt == mutation_retries:
                    raise SyncError(
                        "Transaction data changed during pagination; retry later."
                    ) from None
        raise AssertionError("unreachable")

    def _collect(self, access_token: str, cursor: str, count: int, max_pages: int) -> SyncResult:
        # These accumulators are discarded if pagination fails or must restart.
        added: list[Transaction] = []
        modified: list[Transaction] = []
        removed: list[str] = []
        visited: set[str] = {cursor}
        for page_number in range(1, max_pages + 1):
            page = self._provider.sync_page(access_token, cursor, count)
            added.extend(page.added)
            modified.extend(page.modified)
            removed.extend(page.removed)
            if not page.has_more:
                return SyncResult(
                    tuple(added),
                    tuple(modified),
                    tuple(removed),
                    page.next_cursor,
                    page_number,
                    page.update_status,
                )
            if page.next_cursor in visited:
                raise SyncError("Provider returned a repeated pagination cursor.")
            cursor = page.next_cursor
            visited.add(cursor)
        raise SyncError("Transaction sync exceeded the page limit.")


class Link:
    def __init__(self, provider: BankingProvider) -> None:
        self._provider = provider

    def create_token(
        self,
        user_id: str,
        *,
        webhook_url: str | None = None,
        redirect_uri: str | None = None,
    ) -> LinkToken:
        """Create a short-lived token for Plaid Link (not a banking login)."""
        return self._provider.link_token(
            user_id, webhook_url=webhook_url, redirect_uri=redirect_uri
        )

    def exchange(self, public_token: str) -> ConnectedItem:
        """Exchange the one-time public token on your trusted backend."""
        return self._provider.exchange(public_token)

    def sandbox_item(
        self, institution_id: str = "ins_109508", *, webhook_url: str | None = None
    ) -> ConnectedItem:
        """Create a synthetic Item in Sandbox without a Link UI."""
        return self._provider.sandbox_item(institution_id, webhook_url)

    def update_webhook(self, access_token: str, webhook_url: str | None) -> None:
        """Register or clear the destination for an existing Item."""
        self._provider.update_webhook(access_token, webhook_url)

    def disconnect(self, access_token: str) -> None:
        """Revoke an Item's connection at the provider. Delete local data separately."""
        self._provider.remove(access_token)


class FinanceClient:
    """Use as a context manager so owned HTTP connections are closed."""

    def __init__(self, provider: BankingProvider) -> None:
        self._provider = provider
        self.accounts = Accounts(provider)
        self.transactions = Transactions(provider)
        self.link = Link(provider)

    @classmethod
    def from_config(cls, config: PlaidConfig) -> "FinanceClient":
        return cls(PlaidProvider(config))

    @classmethod
    def from_env(cls) -> "FinanceClient":
        return cls.from_config(PlaidConfig.from_env())

    def webhook_verifier(self) -> PlaidWebhookVerifier:
        """Create a Plaid-specific verifier; retain and reuse it between requests."""
        if not isinstance(self._provider, PlaidProvider):
            raise TypeError("Plaid webhook verification requires a Plaid provider.")
        return PlaidWebhookVerifier(self._provider.verification_key)

    def close(self) -> None:
        self._provider.close()

    def __enter__(self) -> "FinanceClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
