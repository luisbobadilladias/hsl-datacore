# src/hsl_datacore/sources/__init__.py
"""
Source connectors read a client's data sources (ERP databases, spreadsheets, …).

Connectors are plugins in the `hsl_datacore.sources` entry-point group, keyed by
the source `type` in client.yml. Each one can:
  discover()    — describe the source's tables, so `add-source` can draft contracts
  dlt_source()  — the dlt source/resources that `ingest` loads into the warehouse

Every source lands in its own raw schema (`raw_<source name>`); contracts point
their staging models at it with the `source` setting (e.g. `erp.ventas`).

Connector options are the extra keys of a source entry in client.yml, validated by
the connector's `Config` model. Importing a connector must not require dlt or
drivers: they're optional (`pip install 'hsl-datacore[ingest]'`) and imported
only when a source is discovered or ingested.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic.alias_generators import to_camel

from hsl_datacore.clients.config import SourceConfig
from hsl_datacore.registry import SOURCES_GROUP, plugin_class
from hsl_datacore.secrets import SecretsProvider

RAW_SCHEMA_PREFIX = "raw_"


class SourceError(RuntimeError):
    """A source can't be read. Messages never contain secret values or DSNs."""


class ConnectorConfig(BaseModel):
    """Base for connector option models: camelCase keys in client.yml, unknown keys rejected."""
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)


@dataclass
class DiscoveredColumn:
    name: str                       # normalized, as it lands in the warehouse
    logical_type: str | None        # ODCS logicalType; None if unknown
    physical_type: str | None = None
    nullable: bool = True
    primary_key: bool = False
    description: str = ""


@dataclass
class DiscoveredTable:
    name: str                       # normalized raw table name
    columns: list[DiscoveredColumn] = field(default_factory=list)
    description: str = ""


@runtime_checkable
class SourceConnector(Protocol):
    name: str
    Config: ClassVar[type[ConnectorConfig]]
    requires_secret: ClassVar[bool]

    def __init__(self, source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None): ...

    def discover(self) -> list[DiscoveredTable]: ...

    def dlt_source(self) -> Any: ...


def raw_schema(source_name: str) -> str:
    """Warehouse schema a source is ingested into."""
    return f"{RAW_SCHEMA_PREFIX}{source_name}"


def normalize_name(name: str) -> str:
    """Warehouse identifier for a source table or column: 'Código Cliente' → 'codigo_cliente'.

    Same rule dlt applies while loading (see `naming.py`), so drafted contracts
    match the raw tables. Needs dlt.
    """
    from hsl_datacore.sources.naming import NamingConvention

    return NamingConvention().normalize_identifier(name)


def connector_class(source_type: str) -> type[SourceConnector]:
    return plugin_class(SOURCES_GROUP, source_type)


def connector_for(source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None) -> SourceConnector:
    connector = connector_class(source.type)(source, client_dir, secrets)
    if not isinstance(connector, SourceConnector):
        raise TypeError(f"Source plugin '{source.type}' does not implement the SourceConnector protocol")
    return connector


def source_options(source: SourceConfig) -> dict[str, Any]:
    """Connector-specific keys of a client.yml source entry."""
    return dict(source.model_extra or {})


def source_config_errors(source: SourceConfig) -> list[str]:
    """Problems with a source entry, without connecting to it (used by `validate`)."""
    try:
        cls = connector_class(source.type)
    except ValueError as e:
        return [str(e)]
    errors = []
    if cls.requires_secret and not source.secret:
        errors.append("secret: required for this source type")
    try:
        cls.Config.model_validate(source_options(source))
    except ValidationError as e:
        errors.extend(
            f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg'].removeprefix('Value error, ')}"
            for err in e.errors()
        )
    return errors


def require_secret(source: SourceConfig, secrets: SecretsProvider | None) -> str:
    if not source.secret or secrets is None:
        raise SourceError(f"source '{source.name}' needs a secret")
    try:
        return secrets.get(source.secret)
    except KeyError:
        raise SourceError(f"secret '{source.secret}' not found") from None


def quiet_dlt() -> None:
    """Call before importing dlt: no anonymous usage telemetry from client machines."""
    os.environ.setdefault("RUNTIME__DLTHUB_TELEMETRY", "false")
