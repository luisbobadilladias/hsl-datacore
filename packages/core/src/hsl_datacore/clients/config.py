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
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.alias_generators import to_camel

from hsl_datacore.contracts.models import SOURCE_REF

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


DEFAULT_RUN_SCHEDULE = "0 5 * * *"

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
    """A data source. Connector-specific keys are kept as extras and validated by the connector (sources/)."""
    model_config = ConfigDict(extra="allow")

    name: str
    type: str
    secret: str | None = None  # secret name, resolved by the secrets provider — never a credential
    schedule: str | None = None

    @field_validator("name", "secret")
    @classmethod
    def _valid_name(cls, value: str | None) -> str | None:
        return _name(value)


class NotificationConfig(BaseModel):
    """
    Where `hsl-datacore run` reports. Channel-specific keys are extras validated by the
    notifier plugin (notifiers/):

        notifications:
          - type: email
            secret: smtp_url          # smtp://user:password@smtp.example.com:587
            to: [operaciones@cliente.com.py]
            when: failure             # failure (default) | always
    """
    model_config = ConfigDict(extra="allow")

    type: str
    secret: str | None = None
    when: Literal["failure", "always"] = "failure"  # not `on`: YAML reads it as true

    @field_validator("secret")
    @classmethod
    def _valid_secret(cls, value: str | None) -> str | None:
        return _name(value)


class BIConfig(_ConfigModel):
    """
    The client's BI tool. `hsl-datacore bi` (and every `run`) creates its dashboards
    from the enabled packages' dashboard specs.

        bi:
          adminEmail: luis@example.com
          domain: bi.cliente.com.py      # optional: HTTPS via Caddy in the small bundle
    """
    type: str = "metabase"
    url: str = "http://metabase:3000"           # where hsl-datacore reaches the BI tool (the bundle's service)
    admin_email: str
    admin_secret: str = "metabase_admin_password"
    reader_secret: str = "bi_reader_dsn"        # read-only warehouse connection the BI tool queries with
    domain: str | None = None
    dashboards: list[str] | None = None          # "<package>.<dashboard>"; default: all of the enabled packages

    @field_validator("admin_secret", "reader_secret")
    @classmethod
    def _valid_secret(cls, value: str) -> str:
        return _name(value)

    @field_validator("admin_email")
    @classmethod
    def _email(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("must be an e-mail address")
        return value


class PackageInput(_ConfigModel):
    """
    Where a model package input comes from: a raw source table, plus how its columns map
    to the input contract. Unmapped columns are taken by name; a value is a SQL expression
    over the raw table, or null for a column the source doesn't have.

        sales_lines: erp.ventas                    # shorthand: columns already match
        sales_lines:
          from: erp.ventas
          columns: {order_id: id_venta, amount: "cantidad * precio", discount: null}
    """
    from_: str = Field(alias="from")
    columns: dict[str, str | None] = {}

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, value: Any) -> Any:
        return {"from": value} if isinstance(value, str) else value

    @field_validator("from_")
    @classmethod
    def _source_table(cls, value: str) -> str:
        if not SOURCE_REF.match(value):
            raise ValueError("must be '<source name>.<table>', e.g. erp.ventas")
        return value

    @property
    def source(self) -> str:
        return self.from_.split(".", 1)[0]

    @property
    def table(self) -> str:
        return self.from_.split(".", 1)[1]


class PackageConfig(_ConfigModel):
    """A model package enabled for this client (see `hsl-datacore package <name>`)."""
    name: str
    inputs: dict[str, PackageInput] = {}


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
    packages: list[PackageConfig] = []
    notifications: list[NotificationConfig] = []
    bi: BIConfig | None = None
    schedule: str | None = None  # when the scheduler runs `hsl-datacore run` (cron, client timezone)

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
    def run_schedule(self) -> str:
        return self.schedule or self.defaults.schedule or DEFAULT_RUN_SCHEDULE

    @property
    def secret_names(self) -> list[str]:
        """Every secret this config references, in order, without duplicates."""
        names = [self.warehouse.secret] + [s.secret for s in self.sources if s.secret]
        names += [n.secret for n in self.notifications if n.secret]
        if self.bi:
            names += [self.bi.admin_secret, self.bi.reader_secret]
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


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys instead of silently keeping the last one."""


def _unique_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
    for key, (key_node, _) in zip(keys, node.value, strict=True):
        if keys.count(key) > 1:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key '{key}'", key_node.start_mark
            )
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def load_client_yaml(text: str) -> Any:
    """client.yml text → data; a key given twice is a YAML error (usually a mis-indented edit)."""
    return yaml.load(text, Loader=_UniqueKeyLoader)  # a SafeLoader subclass: no arbitrary objects


def load_client_config(client_dir: str | Path) -> ClientConfig:
    """Load `client.yml` from a client directory. Raises ClientConfigError if invalid."""
    path = Path(client_dir) / CLIENT_FILE
    try:
        data = load_client_yaml(path.read_text())
    except yaml.YAMLError as e:
        raise ClientConfigError(path.name, [f"invalid YAML: {e}"]) from None
    return parse_client_config(data, source=path.name)


def is_client_dir(path: str | Path) -> bool:
    return (Path(path) / CLIENT_FILE).is_file()


def add_source_entry(text: str, entry: dict[str, Any]) -> str:
    """
    client.yml text with `entry` appended to its `sources` list, keeping the rest of
    the file (comments included) as is. The caller validates the result.
    """
    item = yaml.safe_dump([entry], sort_keys=False, allow_unicode=True, default_flow_style=False)
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if re.match(r"^sources\s*:\s*\[\s*\]\s*(#.*)?$", line.rstrip("\n")):
            lines[i] = "sources:\n" + _indent(item, "  ")
            return "".join(lines)
        if re.match(r"^sources\s*:\s*(#.*)?$", line.rstrip("\n")):
            end = i + 1
            indent = None
            for j in range(i + 1, len(lines)):
                stripped = lines[j].strip()
                if lines[j][:1] not in (" ", "-", "\t", "\n", "#") and stripped:
                    break  # next top-level key
                if stripped and not stripped.startswith("#"):
                    end = j + 1
                    if indent is None and stripped.startswith("-"):
                        indent = lines[j][: len(lines[j]) - len(lines[j].lstrip())]
            block = _indent(item, indent if indent is not None else "  ")
            if end > 0 and not lines[end - 1].endswith("\n"):
                lines[end - 1] += "\n"
            lines.insert(end, block)
            return "".join(lines)
    sep = "" if not text or text.endswith("\n") else "\n"
    return f"{text}{sep}\nsources:\n{_indent(item, '  ')}"


def _indent(text: str, prefix: str) -> str:
    return "".join(prefix + line for line in text.splitlines(keepends=True))
