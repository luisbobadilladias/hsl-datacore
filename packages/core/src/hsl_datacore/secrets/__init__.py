# src/hsl_datacore/secrets/__init__.py
"""
Secrets providers resolve the secret *names* used in client.yml (e.g. `erp_dsn`)
to values at run time. Values are never written to config or generated files.

Providers are plugins in the `hsl_datacore.secrets` entry-point group:
  env      — environment variables (`erp_dsn` → $ERP_DSN); also works under `doppler run -- …`
  doppler  — Doppler API with a service token in $DOPPLER_TOKEN
"""
from typing import Protocol, runtime_checkable

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.registry import SECRETS_GROUP, plugin_class


class SecretError(LookupError):
    """A secret is missing or the provider can't be reached. Messages never contain secret values."""


@runtime_checkable
class SecretsProvider(Protocol):
    name: str

    def get(self, secret: str) -> str: ...


def env_name(secret: str) -> str:
    """Secret names are lowercase in client.yml and UPPER_SNAKE in env vars and Doppler."""
    return secret.upper()


def secrets_for(client: ClientConfig) -> SecretsProvider:
    """The secrets provider configured in a client's `secrets.provider`."""
    provider = plugin_class(SECRETS_GROUP, client.secrets.provider)(client)
    if not isinstance(provider, SecretsProvider):
        raise TypeError(f"Secrets plugin '{client.secrets.provider}' does not implement the SecretsProvider protocol")
    return provider


def missing_secrets(client: ClientConfig) -> list[str]:
    """Names of referenced secrets the provider can't resolve. Raises SecretError if the provider itself fails."""
    provider = secrets_for(client)
    missing = []
    for name in client.secret_names:
        try:
            provider.get(name)
        except KeyError:
            missing.append(name)
    return missing
