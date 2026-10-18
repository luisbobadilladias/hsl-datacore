# src/hsl_datacore/serving/__init__.py
"""
Serving: BI tools on top of the warehouse's tool-neutral `serving` views.

Dashboards are YAML specs shipped by model packages (`dashboards/*.yml` in the
package) plus the platform's own (`serving/dashboards/`). A BI plugin
(`hsl_datacore.serving` entry-point group, keyed by `bi.type` in client.yml)
creates or updates them idempotently — every card is native SQL, so a spec is
the same for every client and every tool that runs SQL.

    name: Ventas — resumen ejecutivo
    cards:
      - key: revenue_month                 # stable id: renaming a card updates it in place
        name: Ventas del mes
        display: scalar                    # scalar | line | bar | row | pie | table
        sql: select revenue from serving.sales_monthly order by order_month desc limit 1
        position: {row: 0, col: 0, width: 6, height: 3}   # 24-column grid
        visualization: {}                  # tool-specific settings (optional)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import yaml
from pydantic import BaseModel, ConfigDict, Field

from hsl_datacore.clients.config import ClientConfig
from hsl_datacore.registry import SERVING_GROUP, plugin_class
from hsl_datacore.secrets import SecretsProvider

PLATFORM_DASHBOARDS = Path(__file__).parent / "dashboards"
PLATFORM = "platform"  # dashboards shipped with the platform itself: platform.<name>


class ServingError(RuntimeError):
    """The BI tool can't be reached or rejected a request. Messages never contain secret values."""


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CardPosition(_Spec):
    row: int = Field(ge=0)
    col: int = Field(ge=0, lt=24)
    width: int = Field(ge=1, le=24)
    height: int = Field(ge=1)


class CardSpec(_Spec):
    key: str
    name: str
    description: str = ""
    display: Literal["scalar", "line", "bar", "row", "pie", "table", "area", "combo"]
    sql: str
    position: CardPosition
    visualization: dict[str, Any] = {}


class DashboardSpec(_Spec):
    id: str = ""                    # "<package>.<file stem>", set when loaded
    name: str
    description: str = ""
    cards: list[CardSpec]


def load_dashboards(directory: Path, prefix: str) -> dict[str, DashboardSpec]:
    """Dashboard specs in a directory, keyed "<prefix>.<file stem>". ValidationError if a spec is invalid."""
    specs = {}
    for path in sorted(directory.glob("*.yml")) if directory.is_dir() else []:
        dashboard_id = f"{prefix}.{path.stem}"
        specs[dashboard_id] = DashboardSpec.model_validate({**yaml.safe_load(path.read_text()), "id": dashboard_id})
    return specs


def available_dashboards(client: ClientConfig) -> dict[str, DashboardSpec]:
    """The platform's dashboards and those of the client's enabled packages."""
    from hsl_datacore.model_packages import load_package

    dashboards = load_dashboards(PLATFORM_DASHBOARDS, PLATFORM)
    for pc in client.packages:
        dashboards.update(load_package(pc.name).dashboards)
    return dashboards


def client_dashboards(client: ClientConfig) -> list[DashboardSpec]:
    """Dashboards to provision: `bi.dashboards`, or all available. ValueError for unknown ids."""
    available = available_dashboards(client)
    wanted = client.bi.dashboards if client.bi and client.bi.dashboards is not None else list(available)
    unknown = [d for d in wanted if d not in available]
    if unknown:
        raise ValueError(f"unknown dashboard(s): {', '.join(unknown)} (available: {', '.join(available)})")
    return [available[d] for d in wanted]


@runtime_checkable
class Serving(Protocol):
    name: str

    def __init__(self, client: ClientConfig, secrets: SecretsProvider): ...

    def provision(self, dashboards: list[DashboardSpec]) -> dict[str, int]:
        """Create or update the dashboards; returns counts (e.g. cards created / updated)."""
        ...


def serving_for(client: ClientConfig, secrets: SecretsProvider) -> Serving:
    if client.bi is None:
        raise ValueError("client.yml has no `bi` section")
    serving = plugin_class(SERVING_GROUP, client.bi.type)(client, secrets)
    if not isinstance(serving, Serving):
        raise TypeError(f"Serving plugin '{client.bi.type}' does not implement the Serving protocol")
    return serving
