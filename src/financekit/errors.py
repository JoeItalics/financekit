"""Public exception types. Raw provider request/response bodies are not displayed."""


class FinanceKitError(Exception):
    """Base exception for expected SDK failures."""


class ConfigurationError(FinanceKitError):
    """Configuration is missing or invalid."""


class ProviderError(FinanceKitError):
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


class SyncError(FinanceKitError):
    """Synchronization could not complete; preserve the starting cursor."""


class WebhookVerificationError(FinanceKitError):
    """A webhook could not be authenticated."""
