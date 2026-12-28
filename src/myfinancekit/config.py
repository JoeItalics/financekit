"""Explicit, server-side credential configuration."""

import os
from dataclasses import dataclass, field

from .errors import ConfigurationError


@dataclass(frozen=True, slots=True)
class PlaidConfig:
    client_id: str = field(repr=False)
    secret: str = field(repr=False)
    environment: str = "sandbox"
    timeout: float = 30.0
    client_name: str = "MyFinanceKit"

    def __post_init__(self) -> None:
        if not self.client_id.strip() or not self.secret.strip():
            raise ConfigurationError("Set PLAID_CLIENT_ID and PLAID_SECRET.")
        if self.environment not in {"sandbox", "production"}:
            raise ConfigurationError("PLAID_ENV must be sandbox or production.")
        if not self.client_name.strip():
            raise ConfigurationError("PLAID_CLIENT_NAME cannot be blank.")
        if not 0 < self.timeout <= 120:
            raise ConfigurationError("timeout must be between 0 and 120 seconds.")

    @classmethod
    def from_env(cls) -> "PlaidConfig":
        return cls(
            client_id=os.environ.get("PLAID_CLIENT_ID", ""),
            secret=os.environ.get("PLAID_SECRET", ""),
            environment=os.environ.get("PLAID_ENV", "sandbox").lower(),
            client_name=os.environ.get("PLAID_CLIENT_NAME", "MyFinanceKit"),
        )
