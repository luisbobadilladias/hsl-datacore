# src/hsl_datacore/sources/sql.py
"""
SQL database sources (ERP databases, read-only users): postgres, mysql, mssql, sqlite.

    sources:
      - name: erp
        type: postgres
        secret: erp_dsn               # postgresql://readonly:password@host:5432/erp
        schema: public                # optional; the database's default schema otherwise
        tables: [ventas, clientes]    # optional; every table otherwise
        incremental:                  # optional: table → cursor column (merge on the primary key)
          ventas: updated_at

The secret is a connection URL. A plain scheme (postgresql://, mysql://, mssql://)
gets this connector's default driver; a full SQLAlchemy URL (mysql+mysqldb://…) is
used as is.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlsplit

from pydantic import Field

from hsl_datacore.clients.config import SourceConfig
from hsl_datacore.secrets import SecretsProvider
from hsl_datacore.sources import (
    ConnectorConfig,
    DiscoveredColumn,
    DiscoveredTable,
    SourceError,
    normalize_name,
    quiet_dlt,
    require_secret,
)


class SqlConfig(ConnectorConfig):
    db_schema: str | None = Field(None, alias="schema")
    tables: list[str] | None = None
    incremental: dict[str, str] = {}


# SQLAlchemy generic type name → ODCS logicalType, checked in order (Boolean before Integer, …)
LOGICAL_TYPES = [
    ("Boolean", "boolean"),
    ("Integer", "integer"),
    ("Numeric", "number"),  # includes Float
    ("DateTime", "timestamp"),
    ("Date", "date"),
    ("Time", "time"),
    ("String", "string"),  # includes Text, Unicode, Enum
    ("JSON", "object"),
    ("ARRAY", "array"),
    ("Uuid", "string"),
]


def logical_type(sql_type: Any) -> str | None:
    import sqlalchemy.types as sa_types

    for type_name, logical in LOGICAL_TYPES:
        cls = getattr(sa_types, type_name, None)
        if cls is not None and isinstance(sql_type, cls):
            return logical
    return None


class SqlSource:
    name: ClassVar[str] = "sql"
    Config: ClassVar[type[ConnectorConfig]] = SqlConfig
    requires_secret: ClassVar[bool] = True
    schemes: ClassVar[tuple[str, ...]] = ()  # URL schemes accepted in the secret
    driver: ClassVar[str] = ""               # SQLAlchemy dialect+driver used for a plain scheme

    def __init__(self, source: SourceConfig, client_dir: Path, secrets: SecretsProvider | None):
        self.source = source
        self.config: SqlConfig = SqlConfig.model_validate(source.model_extra or {})
        self._secrets = secrets

    def url(self) -> str:
        """SQLAlchemy URL from the source's secret. Errors never echo it: it holds the password."""
        dsn = require_secret(self.source, self._secrets)
        scheme = urlsplit(dsn).scheme
        dialect = scheme.split("+", 1)[0]
        if dialect not in self.schemes:
            raise SourceError(
                f"secret '{self.source.secret}' must be a {self.name} connection URL "
                f"({' / '.join(f'{s}://' for s in self.schemes)}…)"
            )
        return dsn if "+" in scheme else f"{self.driver}{dsn[len(scheme):]}"

    def _engine(self) -> Any:
        try:
            import sqlalchemy
        except ImportError:
            raise SourceError("SQL sources need the ingest extra: pip install 'hsl-datacore[ingest]'") from None
        try:
            return sqlalchemy.create_engine(self.url())
        except (ImportError, ModuleNotFoundError) as e:
            raise SourceError(f"database driver for {self.name} is not installed ({e.name})") from None

    def discover(self) -> list[DiscoveredTable]:
        import sqlalchemy

        engine = self._engine()
        schema = self.config.db_schema
        try:
            inspector = sqlalchemy.inspect(engine)
            names = self.config.tables or inspector.get_table_names(schema=schema)
            return [self._describe(inspector, name, schema) for name in names]
        except sqlalchemy.exc.NoSuchTableError as e:
            raise SourceError(f"table not found in source '{self.source.name}': {e}") from None
        except sqlalchemy.exc.SQLAlchemyError as e:
            # the driver's own message (host, user, reason) — SQLAlchemy never includes the password
            raise SourceError(f"source '{self.source.name}': {getattr(e, 'orig', None) or e}") from None
        finally:
            engine.dispose()

    def _describe(self, inspector: Any, table: str, schema: str | None) -> DiscoveredTable:
        primary_key = set(inspector.get_pk_constraint(table, schema=schema).get("constrained_columns") or [])
        try:
            comment = inspector.get_table_comment(table, schema=schema).get("text") or ""
        except NotImplementedError:
            comment = ""
        columns = []
        for col in inspector.get_columns(table, schema=schema):
            try:
                physical = str(col["type"])
            except Exception:  # some dialect types can't render without a dialect
                physical = type(col["type"]).__name__
            columns.append(
                DiscoveredColumn(
                    name=normalize_name(col["name"]),
                    logical_type=logical_type(col["type"]),
                    physical_type=physical,
                    nullable=bool(col.get("nullable", True)) and col["name"] not in primary_key,
                    primary_key=col["name"] in primary_key,
                    description=col.get("comment") or "",
                )
            )
        return DiscoveredTable(name=normalize_name(table), columns=columns, description=comment)

    def dlt_source(self) -> Any:
        quiet_dlt()
        import dlt
        from dlt.sources.sql_database import sql_database

        source = sql_database(
            credentials=self._engine(),
            schema=self.config.db_schema,
            table_names=self.config.tables,
            reflection_level="full_with_precision",
        )
        unknown = sorted(set(self.config.incremental) - set(source.resources))
        if unknown:
            raise SourceError(f"source '{self.source.name}': incremental table(s) not found: {', '.join(unknown)}")
        # full refresh by default (dlt would append); incremental tables merge on their primary key
        for table, resource in source.resources.items():
            cursor = self.config.incremental.get(table)
            if cursor:
                resource.apply_hints(incremental=dlt.sources.incremental(cursor), write_disposition="merge")
            else:
                resource.apply_hints(write_disposition="replace")
        return source


class PostgresSource(SqlSource):
    name = "postgres"
    schemes = ("postgres", "postgresql")
    driver = "postgresql+psycopg2"


class MySQLSource(SqlSource):
    name = "mysql"
    schemes = ("mysql", "mariadb")
    driver = "mysql+pymysql"


class MSSQLSource(SqlSource):
    name = "mssql"
    schemes = ("mssql", "sqlserver")
    driver = "mssql+pymssql"


class SQLiteSource(SqlSource):
    """SQLite files (some point-of-sale systems). The secret is sqlite:///path/to/file.db."""

    name = "sqlite"
    schemes = ("sqlite",)
    driver = "sqlite"
