# src/hsl_datacore/secrets/env.py
import os

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.secrets import env_name


class EnvSecrets:
    """Secrets from environment variables: `erp_dsn` → $ERP_DSN."""

    name = "env"

    def __init__(self, client: ClientConfig, environ: dict[str, str] | None = None):
        self._environ = os.environ if environ is None else environ

    def get(self, secret: str) -> str:
        key = env_name(secret)
        if key not in self._environ:
            raise KeyError(f"secret '{secret}' not set (expected environment variable {key})")
        return self._environ[key]
