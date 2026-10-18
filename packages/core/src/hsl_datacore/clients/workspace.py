# src/hsl_datacore/clients/workspace.py
"""
A workspace is what the CLI operates on: a single contract file, a directory of
contracts, or a client directory (one containing client.yml, whose contracts live
in its `contracts` directory). In a client directory the client's defaults apply
to every contract that doesn't set them itself.
"""
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from hsl_datacore.clients.config import ClientConfig, ClientConfigError, is_client_dir, load_client_config
from hsl_datacore.contracts.loader import ContractError, load_contract
from hsl_datacore.contracts.models import Contract
from hsl_datacore.model_packages import package_errors
from hsl_datacore.notifiers import notification_config_errors
from hsl_datacore.registry import SECRETS_GROUP, SERVING_GROUP, WAREHOUSES_GROUP, discover_plugins, plugin_class
from hsl_datacore.serving import client_dashboards
from hsl_datacore.sources import source_config_errors


class WorkspaceError(ValueError):
    pass


@dataclass
class Workspace:
    root: Path
    contract_files: list[Path]
    client: ClientConfig | None = None


@dataclass
class CheckResult:
    contracts: list[Contract] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _yaml_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.yml")) + sorted(directory.glob("*.yaml"))


def resolve_workspace(path: str | Path) -> Workspace:
    """
    Resolve a path to its contract files (and client config, for a client directory).
    Raises WorkspaceError for a missing path, or ClientConfigError for an invalid client.yml.
    """
    path = Path(path)
    if not path.exists():
        raise WorkspaceError(f"Path not found: {path}")

    if path.is_dir() and is_client_dir(path):
        client = load_client_config(path)
        contracts_dir = path / client.contracts
        if not contracts_dir.is_dir():
            raise WorkspaceError(f"Contracts directory not found: {contracts_dir}")
        return Workspace(root=path, contract_files=_yaml_files(contracts_dir), client=client)

    if path.is_dir():
        return Workspace(root=path, contract_files=_yaml_files(path))
    return Workspace(root=path.parent, contract_files=[path])


def apply_client_defaults(contract: Contract, client: ClientConfig | None) -> Contract:
    """Fill settings the contract doesn't set itself from the client's defaults."""
    if client is None:
        return contract
    explicit = contract.settings.model_fields_set
    updates = {
        name: value
        for name, value in client.defaults.model_dump().items()
        if value is not None and name not in explicit
    }
    if not updates:
        return contract
    return contract.model_copy(update={"settings": contract.settings.model_copy(update=updates)})


def load_workspace_contracts(ws: Workspace) -> list[Contract]:
    """Load every contract with client defaults applied. Raises ContractError on the first invalid one."""
    return [apply_client_defaults(load_contract(f), ws.client) for f in ws.contract_files]


def _duplicates(values: list[str]) -> list[str]:
    return sorted(v for v, n in Counter(values).items() if n > 1)


def check_workspace(path: str | Path) -> CheckResult:
    """
    Validate everything in a workspace and collect every problem instead of stopping at the first:
    client.yml, each contract (ODCS schema + settings), and cross-contract consistency.
    """
    result = CheckResult()
    try:
        ws = resolve_workspace(path)
    except ClientConfigError as e:
        result.errors.extend(f"client.yml: {err}" for err in e.errors)
        return result
    except WorkspaceError as e:
        result.errors.append(str(e))
        return result

    if not ws.contract_files:
        (result.warnings if ws.client else result.errors).append("No contracts found")

    for f in ws.contract_files:
        try:
            contract = apply_client_defaults(load_contract(f), ws.client)
        except ContractError as e:
            result.errors.extend(f"{f.name}: {err}" for err in e.errors)
            continue
        except Exception as e:  # unreadable file, YAML syntax error, …
            result.errors.append(f"{f.name}: {e}")
            continue
        result.contracts.append(contract)

    for dup in _duplicates([c.id for c in result.contracts]):
        result.errors.append(f"Duplicate contract id '{dup}'")
    # dbt model names must be unique across the whole project, regardless of layer
    for dup in _duplicates([c.dataset_name for c in result.contracts]):
        result.errors.append(f"Duplicate dataset name '{dup}' (dbt model names must be unique)")

    if ws.client:
        for dup in _duplicates([s.name for s in ws.client.sources]):
            result.errors.append(f"client.yml: duplicate source name '{dup}'")
        warehouses = discover_plugins(WAREHOUSES_GROUP)
        if ws.client.warehouse_type not in warehouses:
            result.errors.append(
                f"client.yml: warehouse '{ws.client.warehouse_type}' is not available "
                f"(installed: {', '.join(sorted(warehouses))})"
            )
        for source in ws.client.sources:
            result.errors.extend(f"client.yml: source '{source.name}': {err}" for err in source_config_errors(source))
        for i, notification in enumerate(ws.client.notifications):
            result.errors.extend(
                f"client.yml: notifications[{i}] ({notification.type}): {err}"
                for err in notification_config_errors(notification)
            )
        if ws.client.bi:
            try:
                plugin_class(SERVING_GROUP, ws.client.bi.type)
                client_dashboards(ws.client)
            except ValueError as e:
                result.errors.append(f"client.yml: bi: {e}")
        source_names = {s.name for s in ws.client.sources}
        for contract in result.contracts:
            ref = contract.settings.source
            if ref and ref.split(".", 1)[0] not in source_names:
                result.errors.append(f"{contract.dataset_name}: source '{ref}' is not a source in client.yml")
        result.errors.extend(package_errors(ws.client, result.contracts))
        providers = discover_plugins(SECRETS_GROUP)
        if ws.client.secrets.provider not in providers:
            result.errors.append(
                f"client.yml: secrets provider '{ws.client.secrets.provider}' is not available "
                f"(installed: {', '.join(sorted(providers))})"
            )

    return result
