# src/hsl_datacore/secrets/doppler.py
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.secrets import SecretError, env_name

DOPPLER_API = "https://api.doppler.com/v3/configs/config/secrets/download"
TOKEN_ENV = "DOPPLER_TOKEN"


class DopplerSecrets:
    """
    Secrets from Doppler: one Doppler project per client (default: the client id),
    one config per environment (default: prd). Authenticates with a service token
    scoped to that project/config, read from $DOPPLER_TOKEN.

    All secrets of the config are fetched once, on first use, and kept in memory.
    """

    name = "doppler"

    def __init__(self, client: ClientConfig, token: str | None = None):
        self.project = client.secrets.project or client.id
        self.config = client.secrets.config
        self._token = token if token is not None else os.environ.get(TOKEN_ENV)
        self._secrets: dict[str, str] | None = None

    def _fetch(self) -> dict[str, str]:
        if not self._token:
            raise SecretError(f"Doppler token not set: export {TOKEN_ENV} (a service token for project '{self.project}')")
        query = urlencode({"project": self.project, "config": self.config, "format": "json"})
        request = Request(f"{DOPPLER_API}?{query}", headers={"Authorization": f"Bearer {self._token}"})
        try:
            with urlopen(request, timeout=15) as response:
                return json.loads(response.read())
        except HTTPError as e:
            try:
                detail = "; ".join(json.loads(e.read()).get("messages", [])) or e.reason
            except ValueError:
                detail = e.reason
            raise SecretError(f"Doppler {self.project}/{self.config}: HTTP {e.code} — {detail}") from None
        except URLError as e:
            raise SecretError(f"Doppler unreachable: {e.reason}") from None

    def get(self, secret: str) -> str:
        if self._secrets is None:
            self._secrets = self._fetch()
        key = env_name(secret)
        if key not in self._secrets:
            raise KeyError(f"secret '{secret}' not found in Doppler {self.project}/{self.config} (expected {key})")
        return self._secrets[key]
