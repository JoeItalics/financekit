"""MyFinanceKit: a lightweight SDK for reusable financial integrations."""

from .client import FinanceClient
from .config import PlaidConfig
from .errors import (
    ConfigurationError,
    MyFinanceKitError,
    ProviderError,
    SyncError,
    WebhookVerificationError,
)
from .models import (
    Account,
    Balance,
    ConnectedItem,
    LinkToken,
    SyncResult,
    Transaction,
    WebhookEvent,
)
from .webhooks import WebhookRouter

__version__ = "0.1.0"
__all__ = [
    "Account",
    "Balance",
    "ConfigurationError",
    "ConnectedItem",
    "FinanceClient",
    "MyFinanceKitError",
    "LinkToken",
    "PlaidConfig",
    "ProviderError",
    "SyncError",
    "SyncResult",
    "Transaction",
    "WebhookEvent",
    "WebhookRouter",
    "WebhookVerificationError",
]
