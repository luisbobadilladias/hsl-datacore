# src/hsl_datacore/clients/config.py
"""
Client config (`client.yml`): one per client repo, next to its `contracts/` directory.

    apiVersion: hsl-datacore/v1
    kind: Client
    id: demo-distribuidora
    name: Demo Distribuidora S.A.
    profile: small
    timezone: America/Asuncion
    defaults:
      dbtSchema: analytics
      schedule: "0 5 * * *"
    sources:
      - { name: erp, type: postgres, secret: erp_dsn }

Unknown keys are rejected so typos surface in `hsl-datacore validate`.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic.alias_generators import to_camel

CLIENT_FILE = "client.yml"
CLIENT_API_VERSION = "hsl-datacore/v1"

SLUG = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def _slug(value: str) -> str:
    if not SLUG.match(value):
        raise ValueError("must be lowercase letters, digits and hyphens, 2–40 characters, starting with a letter")
    return value


def _name(value: str | None) -> str | None:
    if value is not None and not NAME.match(value):
        raise ValueError("must be lowercase letters, digits and underscores, starting with a letter")
    return value


# warehouse used by each deployment profile unless the client overrides it
PROFILE_WAREHOUSE = {"small": "postgres", "managed": "bigquery"}


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)


class ClientDefaults(_ConfigModel):
    """Applied to every contract that doesn't set the setting itself."""
    dbt_schema: str | None = None
    schedule: str | None = None


class WarehouseConfig(_ConfigModel):
    type: Literal["postgres", "bigquery"] | None = None  # default: from profile
    secret: str = "warehouse_dsn"  # secret holding the warehouse connection

    @field_validator("secret")
    @classmethod
    def _valid_secret(cls, value: str) -> str:
        return _name(value)


class SecretsConfig(_ConfigModel):
    """Where secret names in this file are resolved. Values never appear in config."""
    provider: str = "env"        # env | doppler (any registered hsl_datacore.secrets plugin)
    project: str | None = None   # doppler: project; default: client id
    config: str = "prd"          # doppler: config (environment)


class SourceConfig(BaseModel):
    """A data source. Connector-specific fields are allowed; they're validated by the connector (step 6)."""
    model_config = ConfigDict(extra="allow")

    name: str
    type: str
    secret: str | None = None  # secret name, resolved by the secrets provider — never a credential
    schedule: str | None = None

    @field_validator("name", "secret")
    @classmethod
    def _valid_name(cls, value: str | None) -> str | None:
        return _name(value)


class ClientConfig(_ConfigModel):
    api_version: Literal["hsl-datacore/v1"]
    kind: Literal["Client"]
    id: str
    name: str
    profile: Literal["small", "managed"]
    timezone: str = "America/Asuncion"
    contracts: str = "contracts"  # directory relative to client.yml
    warehouse: WarehouseConfig = Field(default_factory=WarehouseConfig)
    secrets: SecretsConfig = Field(default_factory=SecretsConfig)
    defaults: ClientDefaults = Field(default_factory=ClientDefaults)
    sources: list[SourceConfig] = []

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _slug(value)

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"unknown timezone '{value}'") from None
        return value

    @property
    def warehouse_type(self) -> str:
        return self.warehouse.type or PROFILE_WAREHOUSE[self.profile]

    @property
    def secret_names(self) -> list[str]:
        """Every secret this config references, in order, without duplicates."""
        names = [self.warehouse.secret] + [s.secret for s in self.sources if s.secret]
        return list(dict.fromkeys(names))


class ClientConfigError(ValueError):
    def __init__(self, source: str, errors: list[str]):
        self.errors = errors
        super().__init__(f"{source}: " + "; ".join(errors))


def parse_client_config(data: Any, source: str = CLIENT_FILE) -> ClientConfig:
    if not isinstance(data, dict):
        raise ClientConfigError(source, ["client config must be a YAML mapping"])
    try:
        return ClientConfig.model_validate(data)
    except ValidationError as e:
        errors = [
            f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg'].removeprefix('Value error, ')}"
            for err in e.errors()
        ]
        raise ClientConfigError(source, errors) from None


def load_client_config(client_dir: str | Path) -> ClientConfig:
    """Load `client.yml` from a client directory. Raises ClientConfigError if invalid."""
    path = Path(client_dir) / CLIENT_FILE
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ClientConfigError(path.name, [f"invalid YAML: {e}"]) from None
    return parse_client_config(data, source=path.name)


def is_client_dir(path: str | Path) -> bool:
    return (Path(path) / CLIENT_FILE).is_file()
