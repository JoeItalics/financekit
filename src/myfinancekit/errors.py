"""Public exception types. Raw provider request/response bodies are not displayed."""


class MyFinanceKitError(Exception):
    """Base exception for expected SDK failures."""


class ConfigurationError(MyFinanceKitError):
    """Configuration is missing or invalid."""


class ProviderError(MyFinanceKitError):
    """Provider request failed; safe metadata is available for troubleshooting."""

    def __init__(
        self,
        code: str = "PROVIDER_ERROR",
        status: int | None = None,
        request_id: str | None = None,
    ) -> None:
        self.code = code
        self.status = status
        self.request_id = request_id
        # Do not expose response messages, bodies, credentials, or headers.
        super().__init__(f"Financial provider request failed ({code}).")


class SyncError(MyFinanceKitError):
    """Synchronization could not complete; preserve the starting cursor."""


class WebhookVerificationError(MyFinanceKitError):
    """A webhook could not be authenticated."""
