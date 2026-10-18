# src/hsl_datacore/model_packages/__init__.py
"""
Model packages: reusable analytics (dbt models + contracts) that any client can enable.

A package is a directory, registered as a module in the `hsl_datacore.model_packages`
entry-point group:

    package.yml        name, version, description, inputs (required or not)
    inputs/<input>.yml ODCS contract of each input: the columns the package expects
    models/*.sql       dbt models; they read inputs as ref('<package>__<input>')
    outputs/*.yml      ODCS contracts of the models (docs, tests, personal data)
    dashboards/*.yml   BI dashboard specs on the package's serving views (see serving/)

A client enables a package in client.yml and maps each input to a raw source table,
renaming columns or computing them with SQL where its ERP differs:

    packages:
      - name: generic_erp_sales
        inputs:
          sales_lines:
            from: erp.ventas
            columns: {order_id: nro_factura, amount: "cantidad * precio"}
          customers: erp.clientes

The dbt generator turns each mapping into a typed input model (`<package>__<input>`)
that the package's models build on, so package SQL never changes per client.
Packages may only use dbt cross-database macros, so they run on every warehouse.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import yaml

from hsl_datacore.clients.config import ClientConfig, PackageInput
from hsl_datacore.contracts.loader import load_contract
from hsl_datacore.contracts.models import Contract, ODCSProperty
from hsl_datacore.registry import MODEL_PACKAGES_GROUP, discover_plugins, plugin_class
from hsl_datacore.serving import DashboardSpec, load_dashboards


@dataclass
class PackageInputSpec:
    name: str
    required: bool
    description: str
    contract: Contract

    @property
    def columns(self) -> list[ODCSProperty]:
        obj = self.contract.primary_object
        return obj.properties if obj else []


@dataclass
class ModelPackage:
    name: str
    version: str
    description: str
    inputs: dict[str, PackageInputSpec]
    models: dict[str, str]                       # model name → SQL
    outputs: list[Contract] = field(default_factory=list)
    dashboards: dict[str, DashboardSpec] = field(default_factory=dict)  # "<package>.<name>" → spec

    def input_model(self, input_name: str) -> str:
        """dbt model name of an input, as the package's SQL refs it."""
        return f"{self.name}__{input_name}"

    @property
    def model_names(self) -> list[str]:
        return [self.input_model(i) for i in self.inputs] + list(self.models)


def available_packages() -> list[str]:
    return sorted(discover_plugins(MODEL_PACKAGES_GROUP))


def package_dir(name: str) -> Path:
    module = plugin_class(MODEL_PACKAGES_GROUP, name)
    return Path(module.__file__).parent


@cache
def load_package(name: str) -> ModelPackage:
    """Load a registered package. ValueError if unknown; ContractError if one of its contracts is invalid."""
    root = package_dir(name)
    meta = yaml.safe_load((root / "package.yml").read_text())
    inputs = {
        input_name: PackageInputSpec(
            name=input_name,
            required=bool(spec.get("required", True)),
            description=spec.get("description", ""),
            contract=load_contract(root / "inputs" / f"{input_name}.yml"),
        )
        for input_name, spec in (meta.get("inputs") or {}).items()
    }
    return ModelPackage(
        name=meta["name"],
        version=str(meta.get("version", "")),
        description=meta.get("description", ""),
        inputs=inputs,
        models={p.stem: p.read_text() for p in sorted((root / "models").glob("*.sql"))},
        outputs=[load_contract(p) for p in sorted((root / "outputs").glob("*.yml"))],
        dashboards=load_dashboards(root / "dashboards", meta["name"]),
    )


def source_contracts(contracts: list[Contract]) -> dict[str, Contract]:
    """Client contracts by the raw table they describe (`source` setting), e.g. 'erp.ventas'."""
    return {c.settings.source: c for c in contracts if c.settings.source}


def resolve_columns(
    spec: PackageInputSpec, mapping: PackageInput, source_contract: Contract | None
) -> tuple[dict[str, str | None], list[str]]:
    """
    SQL expression for each input column (None = the source doesn't have it), plus problems.

    Explicit mappings win. An unmapped column is taken by name — when the client has a
    contract for the raw table, only if that table has it: otherwise an optional column
    becomes null and a required one is an error.
    """
    known = {p.name for p in source_contract.primary_object.properties} if (
        source_contract and source_contract.primary_object
    ) else None
    expected = {c.name: c for c in spec.columns}
    errors = [f"unknown column '{c}' (expected: {', '.join(expected)})" for c in mapping.columns if c not in expected]

    resolved: dict[str, str | None] = {}
    for name, col in expected.items():
        if name in mapping.columns:
            resolved[name] = mapping.columns[name]
        elif known is None or name in known:
            resolved[name] = name
        else:
            resolved[name] = None
        if resolved[name] is None and col.required:
            how = "is mapped to null" if name in mapping.columns else f"is not a column of {mapping.from_}"
            errors.append(f"required column '{name}' {how} — map it under columns: {{{name}: <column or SQL>}}")
    return resolved, errors


def package_errors(client: ClientConfig, contracts: list[Contract]) -> list[str]:
    """Every problem with the client's package config, without touching the warehouse."""
    errors: list[str] = []
    sources = {s.name for s in client.sources}
    by_table = source_contracts(contracts)
    seen_models = {c.dataset_name: f"contract {c.dataset_name}" for c in contracts}

    for pc in client.packages:
        where = f"client.yml: package '{pc.name}'"
        try:
            package = load_package(pc.name)
        except ValueError as e:
            errors.append(f"{where}: {e}")
            continue

        for input_name in pc.inputs:
            if input_name not in package.inputs:
                errors.append(f"{where}: unknown input '{input_name}' (inputs: {', '.join(package.inputs)})")
        for spec in package.inputs.values():
            mapping = pc.inputs.get(spec.name)
            if mapping is None:
                if spec.required:
                    errors.append(f"{where}: required input '{spec.name}' is not mapped")
                continue
            if mapping.source not in sources:
                errors.append(f"{where}: input '{spec.name}': '{mapping.source}' is not a source in client.yml")
            _, column_errors = resolve_columns(spec, mapping, by_table.get(mapping.from_))
            errors.extend(f"{where}: input '{spec.name}': {e}" for e in column_errors)

        for model in package.model_names:
            if model in seen_models:
                errors.append(f"{where}: model '{model}' clashes with {seen_models[model]}")
            seen_models[model] = f"package {pc.name}"
    return errors


def package_output_contracts(client: ClientConfig | None) -> list[Contract]:
    """Output contracts of the client's enabled packages (for docs and the personal-data inventory)."""
    if client is None:
        return []
    return [contract for pc in client.packages for contract in load_package(pc.name).outputs]
