# src/hsl_datacore/warehouses/__init__.py
"""
Warehouse adapters isolate everything warehouse-specific: the dbt profile and
how a client's connection secret becomes runtime environment variables and a
dlt destination for ingestion.
Generated files reference those variables with dbt's env_var() and never
contain credentials.

Adapters are plugins in the `hsl_datacore.warehouses` entry-point group.
"""
from typing import Any, Protocol, runtime_checkable

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.registry import WAREHOUSES_GROUP, plugin_class
from hsl_datacore.secrets import SecretsProvider


@runtime_checkable
class Warehouse(Protocol):
    name: str

    def dbt_profiles_yml(self, profile: str, schema: str) -> str:
        """profiles.yml for one dbt profile; credentials only as env_var() references."""
        ...

    def connection_env(self, client: ClientConfig, secrets: SecretsProvider) -> dict[str, str]:
        """Environment variables the profile's env_var() calls expect, resolved from the client's secrets."""
        ...

    def dlt_destination(self, client: ClientConfig, secrets: SecretsProvider) -> Any:
        """dlt destination that ingestion loads raw tables into."""
        ...


def warehouse_for(client: ClientConfig | None) -> Warehouse:
    """The client's warehouse adapter (Postgres when there is no client)."""
    name = client.warehouse_type if client else "postgres"
    warehouse = plugin_class(WAREHOUSES_GROUP, name)()
    if not isinstance(warehouse, Warehouse):
        raise TypeError(f"Warehouse plugin '{name}' does not implement the Warehouse protocol")
    return warehouse
